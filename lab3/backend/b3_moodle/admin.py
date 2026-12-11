import secrets
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from b2_lti.session import demo_enabled, public_url, require_principal, utcnow
from b3_moodle.client import MoodleAccessError, MoodleUnavailableError, gateway_for
from b3_moodle.secrets import store_token
from studytask.db import get_db
from studytask.errors import DomainError
from studytask.models import AdminGrant, Connection, Course

router = APIRouter(prefix="/api/v1/connections", tags=["Интеграция Moodle"])


class ConnectionUpdate(BaseModel):
    baseUrl: str = Field(min_length=1, max_length=2000)
    issuer: str = Field(min_length=1, max_length=2000)
    clientId: str = Field(min_length=1, max_length=255)
    deploymentId: str = Field(min_length=1, max_length=255)
    jwksUrl: str = Field(min_length=1, max_length=2000)
    authUrl: str = Field(min_length=1, max_length=2000)
    serviceSecret: SecretStr | None = None


def _admin_connection(connection_id: UUID, request: Request, db: Session, *, write=False) -> Connection:
    actor = require_principal(request, db)
    if actor.user.connection_id != connection_id:
        raise DomainError(404, "NOT_FOUND", "Подключение не найдено")
    if db.get(AdminGrant, (connection_id, actor.user.id)) is None:
        raise DomainError(403, "FORBIDDEN", "Настройки доступны администратору вуза")
    if write and not secrets.compare_digest(request.headers.get("X-CSRF-Token", "").encode(), actor.csrf_token.encode()):
        raise DomainError(403, "CSRF_FAILED", "Обновите страницу и повторите действие")
    statement = select(Connection).where(Connection.id == connection_id)
    if write:
        statement = statement.with_for_update()
    connection = db.scalar(statement)
    if connection is None:
        raise DomainError(404, "NOT_FOUND", "Подключение не найдено")
    return connection


def _public(connection: Connection) -> dict:
    return {
        "id": connection.id, "baseUrl": connection.base_url, "issuer": connection.issuer,
        "clientId": connection.client_id, "deploymentId": connection.deployment_id,
        "jwksUrl": connection.jwks_url, "authUrl": connection.auth_url, "status": connection.status,
    }


def _moodle_url(value: str, *, endpoint: bool = False) -> str:
    value = value.strip()
    try:
        url = urlsplit(value)
        origin = f"{url.scheme}://{url.netloc}"
        insecure_local = demo_enabled() and origin == public_url() and url.path.startswith("/demo/moodle")
        if (
            (url.scheme != "https" and not insecure_local) or not url.hostname or url.username or url.password
            or url.fragment or (url.query and not endpoint) or (url.port and url.port < 1)
            or any(char.isspace() or ord(char) < 32 for char in value)
        ):
            raise ValueError
    except ValueError:
        raise DomainError(422, "VALIDATION_ERROR", "Для Moodle укажите HTTPS-адрес") from None
    return value if endpoint else value.rstrip("/")


@router.get("/{connection_id}")
def get_connection(connection_id: UUID, request: Request, db: Session = Depends(get_db)):
    return _public(_admin_connection(connection_id, request, db))


@router.put("/{connection_id}")
def put_connection(connection_id: UUID, answer: ConnectionUpdate, request: Request, db: Session = Depends(get_db)):
    connection = _admin_connection(connection_id, request, db, write=True)
    base_url = _moodle_url(answer.baseUrl)
    issuer = _moodle_url(answer.issuer)
    jwks_url = _moodle_url(answer.jwksUrl, endpoint=True)
    auth_url = _moodle_url(answer.authUrl, endpoint=True)
    client_id, deployment_id = answer.clientId.strip(), answer.deploymentId.strip()
    if not client_id or not deployment_id:
        raise DomainError(422, "VALIDATION_ERROR", "Укажите Client ID и Deployment ID")
    token = answer.serviceSecret.get_secret_value().strip() if answer.serviceSecret else ""
    if len(token) > 1024 or any(char.isspace() for char in token):
        raise DomainError(422, "VALIDATION_ERROR", "Проверьте формат служебного токена Moodle")
    if urlsplit(base_url).netloc != urlsplit(connection.base_url).netloc and not token:
        raise DomainError(422, "VALIDATION_ERROR", "Для нового адреса Moodle укажите его служебный токен")
    connection.base_url = base_url
    connection.issuer = issuer
    connection.jwks_url = jwks_url
    connection.auth_url = auth_url
    connection.client_id = client_id
    connection.deployment_id = deployment_id
    connection.status = "configured"
    path = None
    try:
        if token:
            connection.ws_token_secret_ref, path = store_token(token)
        db.commit()
    except (IntegrityError, OSError) as error:
        if path is not None:
            path.unlink(missing_ok=True)
        if isinstance(error, IntegrityError):
            raise DomainError(409, "CONNECTION_CONFLICT", "Такая регистрация Moodle уже существует") from None
        raise DomainError(503, "SECRET_STORE_UNAVAILABLE", "Не удалось сохранить служебный токен") from None
    return _public(connection)


@router.post("/{connection_id}/check")
async def check_connection(connection_id: UUID, request: Request, db: Session = Depends(get_db)):
    connection = _admin_connection(connection_id, request, db, write=True)
    course = db.scalar(select(Course.moodle_course_id).where(Course.connection_id == connection_id).limit(1))
    if course is None:
        raise DomainError(422, "VALIDATION_ERROR", "Сначала сопоставьте хотя бы один курс Moodle")
    try:
        await gateway_for(connection).list_assignments(course)
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get(connection.jwks_url)
            response.raise_for_status()
            if not any(isinstance(key, dict) and key.get("kty") == "RSA" for key in response.json()["keys"]):
                raise ValueError
    except (MoodleUnavailableError, MoodleAccessError, httpx.HTTPError, ValueError, TypeError, KeyError):
        connection.status = "unavailable"
        db.commit()
        raise DomainError(503, "MOODLE_UNAVAILABLE", "Moodle не подтвердил подключение") from None
    connection.status = "available"
    db.commit()
    return {"available": True, "checkedAt": utcnow()}
