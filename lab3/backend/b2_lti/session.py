import os
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlsplit

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from b2_lti.protocol import digest
from studytask.errors import DomainError
from studytask.models import AdminGrant, Course, CourseMember, LoginSession, User

SESSION_COOKIE = "studytask_session"


def demo_enabled() -> bool:
    return os.environ.get("STUDYTASK_DEMO") == "1"


def public_url() -> str:
    configured = os.environ.get("STUDYTASK_PUBLIC_URL")
    if configured:
        url = urlsplit(configured)
        if (
            (url.scheme == "https" or demo_enabled() and url.scheme == "http")
            and url.hostname and not url.username and not url.password
            and url.path in {"", "/"} and not url.query and not url.fragment
        ):
            return configured.rstrip("/")
        raise RuntimeError("STUDYTASK_PUBLIC_URL должен содержать внешний адрес без пути")
    if demo_enabled():
        return "http://127.0.0.1:8000"
    raise RuntimeError("Задайте STUDYTASK_PUBLIC_URL с внешним HTTPS-адресом StudyTask")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Principal:
    user: User
    course: Course
    role: str
    csrf_token: str


def require_principal(request: Request, db: Session) -> Principal:
    cookie = request.cookies.get(SESSION_COOKIE, "")
    row = None
    if 1 <= len(cookie) <= 128:
        row = db.execute(
            select(LoginSession, User, Course, CourseMember.role)
            .join(User, User.id == LoginSession.user_id)
            .join(Course, Course.id == LoginSession.course_id)
            .outerjoin(
                CourseMember,
                (CourseMember.user_id == User.id) & (CourseMember.course_id == Course.id),
            )
            .where(
                LoginSession.id == digest(cookie),
                LoginSession.expires_at > utcnow(),
                User.connection_id == Course.connection_id,
            )
        ).one_or_none()
    if row is None:
        raise DomainError(401, "NOT_AUTHENTICATED", "Откройте StudyTask через Moodle")
    login, user, course, role = row
    if role is None and db.get(AdminGrant, (user.connection_id, user.id)) is None:
        raise DomainError(403, "FORBIDDEN", "Доступ к курсу отозван")
    return Principal(user=user, course=course, role=role or "admin", csrf_token=login.csrf_token)
