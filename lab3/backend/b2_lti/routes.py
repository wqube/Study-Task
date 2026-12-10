import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from b2_lti.protocol import (
    STATE_TTL_SECONDS,
    InvalidLaunch,
    PlatformUnavailable,
    Registration,
    digest,
    launch_redirect,
    secret,
    validate_launch,
)
from b2_lti.session import SESSION_COOKIE, public_url, utcnow
from studytask.db import get_db
from studytask.errors import DomainError
from studytask.models import AdminGrant, Connection, Course, CourseMember, LoginSession, OidcAttempt, User

router = APIRouter(prefix="/lti", tags=["LTI 1.3"])
TOKEN_PATTERN = re.compile(r"[\w-]{43}", flags=re.ASCII)
SESSION_TTL = timedelta(hours=8)


def registration(connection: Connection) -> Registration:
    return Registration(
        connection.issuer, connection.client_id, connection.deployment_id,
        connection.auth_url, connection.jwks_url,
    )


def cookie_for_state(state: str) -> str:
    return f"studytask_oidc_{state[:16]}"


def reject_launch(message: str = "Запустите StudyTask через зарегистрированный курс Moodle") -> DomainError:
    return DomainError(401, "INVALID_LTI_LAUNCH", message)


@router.get("/login")
@router.post("/login")
async def login(request: Request, db: Session = Depends(get_db)):
    parameters = request.query_params if request.method == "GET" else await request.form()
    issuer = parameters.get("iss")
    hint = parameters.get("login_hint")
    target = public_url() + "/lti/launch"
    if (
        not isinstance(issuer, str) or not isinstance(hint, str) or not hint.strip()
        or parameters.get("target_link_uri") != target
    ):
        raise reject_launch()
    lookup = select(Connection).where(Connection.issuer == issuer)
    client_id = parameters.get("client_id")
    deployment_id = parameters.get("lti_deployment_id")
    if isinstance(client_id, str):
        lookup = lookup.where(Connection.client_id == client_id)
    if isinstance(deployment_id, str):
        lookup = lookup.where(Connection.deployment_id == deployment_id)
    connections = list(db.scalars(lookup.limit(2)))
    if len(connections) != 1:
        raise reject_launch()
    connection = connections[0]

    state, nonce, browser = secret(), secret(), secret()
    now = utcnow()
    db.execute(delete(OidcAttempt).where(OidcAttempt.expires_at <= now))
    db.add(OidcAttempt(
        state=digest(state), connection_id=connection.id, nonce=digest(nonce),
        browser=digest(browser), expires_at=now + timedelta(seconds=STATE_TTL_SECONDS),
    ))
    db.commit()
    message_hint = parameters.get("lti_message_hint")
    redirect = RedirectResponse(
        launch_redirect(
            registration(connection), target, state, nonce, hint,
            message_hint if isinstance(message_hint, str) else None,
        ),
        status_code=303,
        headers={"Cache-Control": "no-store"},
    )
    secure = target.startswith("https://")
    redirect.set_cookie(
        cookie_for_state(state), browser, max_age=STATE_TTL_SECONDS,
        httponly=True, secure=secure, samesite="none" if secure else "lax", path="/lti/launch",
    )
    return redirect


@router.post("/launch")
async def launch(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    state, token = form.get("state"), form.get("id_token")
    if not isinstance(state, str) or not TOKEN_PATTERN.fullmatch(state) or not isinstance(token, str):
        raise reject_launch()
    browser = request.cookies.get(cookie_for_state(state), "")
    if not TOKEN_PATTERN.fullmatch(browser):
        raise reject_launch()
    attempt = db.scalar(select(OidcAttempt).where(
        OidcAttempt.state == digest(state), OidcAttempt.expires_at > utcnow()
    ))
    if attempt is None or not secrets.compare_digest(attempt.browser, digest(browser)):
        raise reject_launch()
    connection = db.get(Connection, attempt.connection_id)
    if connection is None:
        raise reject_launch()
    registered = registration(connection)
    nonce_digest = attempt.nonce
    connection_id = connection.id
    db.rollback()

    target = public_url() + "/lti/launch"
    try:
        identity = await validate_launch(token, registered, nonce_digest, target)
    except InvalidLaunch:
        raise reject_launch() from None
    except PlatformUnavailable:
        raise DomainError(503, "MOODLE_UNAVAILABLE", "Не удалось получить ключи Moodle. Повторите запуск.") from None
    current = db.get(Connection, connection_id)
    if current is None or registration(current) != registered:
        raise reject_launch()
    consumed = db.execute(delete(OidcAttempt).where(
        OidcAttempt.state == digest(state),
        OidcAttempt.expires_at > utcnow(),
    ))
    if consumed.rowcount != 1:
        raise reject_launch()

    course = db.scalar(select(Course).where(
        Course.connection_id == connection_id, Course.lti_context_id == identity.context_id,
    ).with_for_update())
    if course is None or (
        identity.moodle_course_id is not None and identity.moodle_course_id != course.moodle_course_id
    ):
        raise DomainError(403, "UNKNOWN_LTI_CONTEXT", "Курс Moodle не подключён к StudyTask")

    user = db.scalar(select(User).where(User.connection_id == connection_id, User.subject == identity.subject))
    if user is None:
        user = User(
            connection_id=connection_id, subject=identity.subject,
            moodle_user_id=identity.moodle_user_id, full_name=identity.name,
        )
        db.add(user)
        try:
            db.flush()
        except IntegrityError:
            raise reject_launch("Не удалось сопоставить учётную запись Moodle") from None
    elif user.moodle_user_id is None:
        user.moodle_user_id = identity.moodle_user_id
    elif identity.moodle_user_id is not None and user.moodle_user_id != identity.moodle_user_id:
        raise reject_launch("Изменился идентификатор учётной записи Moodle")
    user.full_name = identity.name

    member = db.get(CourseMember, (course.id, user.id))
    if identity.role == "admin":
        if db.get(AdminGrant, (connection_id, user.id)) is None:
            raise DomainError(403, "FORBIDDEN", "Для учётной записи не настроены права администратора")
        if member is not None:
            db.delete(member)
    elif member is None:
        db.add(CourseMember(course_id=course.id, user_id=user.id, role=identity.role))
    else:
        member.role = identity.role

    previous = request.cookies.get(SESSION_COOKIE)
    if previous and TOKEN_PATTERN.fullmatch(previous):
        db.execute(delete(LoginSession).where(LoginSession.id == digest(previous)))
    now = utcnow()
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
    session = secret()
    db.add(LoginSession(
        id=digest(session), user_id=user.id, course_id=course.id,
        csrf_token=secret(), expires_at=now + SESSION_TTL,
    ))
    db.commit()

    destination = "/#/courses"
    if identity.role != "admin" and identity.moodle_assignment_id is not None:
        destination = f"/#/course/{course.id}/assignment/{identity.moodle_assignment_id}"
    response = RedirectResponse(destination, status_code=303, headers={"Cache-Control": "no-store"})
    response.delete_cookie(cookie_for_state(state), path="/lti/launch")
    response.set_cookie(
        SESSION_COOKIE, session, max_age=int(SESSION_TTL.total_seconds()),
        httponly=True, secure=target.startswith("https://"), samesite="lax",
    )
    return response


@router.get("/jwks.json")
def tool_keys():
    # JWTs are signed by Moodle, and the tool uses no outbound LTI Advantage OAuth grants.
    return JSONResponse({"keys": []})
