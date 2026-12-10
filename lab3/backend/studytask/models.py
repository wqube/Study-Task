from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

utc_timestamp = DateTime(timezone=True)


class Connection(Base):
    __tablename__ = "moodle_connection"
    __table_args__ = (UniqueConstraint("issuer", "client_id", "deployment_id"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    base_url: Mapped[str] = mapped_column(String(2000))
    issuer: Mapped[str] = mapped_column(String(2000))
    client_id: Mapped[str] = mapped_column(String(255))
    deployment_id: Mapped[str] = mapped_column(String(255))
    jwks_url: Mapped[str] = mapped_column(String(2000))
    auth_url: Mapped[str] = mapped_column(String(2000))
    ws_token_secret_ref: Mapped[str] = mapped_column(String(255), default="STUDYTASK_MOODLE_TOKEN")
    status: Mapped[str] = mapped_column(String(20), default="configured")


class Course(Base):
    __tablename__ = "course"
    __table_args__ = (
        UniqueConstraint("connection_id", "moodle_course_id"),
        UniqueConstraint("connection_id", "lti_context_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    connection_id: Mapped[UUID] = mapped_column(ForeignKey("moodle_connection.id"), index=True)
    moodle_course_id: Mapped[int] = mapped_column(BigInteger)
    lti_context_id: Mapped[str] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(String(255))
    connection: Mapped[Connection] = relationship()


class User(Base):
    __tablename__ = "app_user"
    __table_args__ = (
        UniqueConstraint("connection_id", "subject"),
        UniqueConstraint("connection_id", "moodle_user_id"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    connection_id: Mapped[UUID] = mapped_column(ForeignKey("moodle_connection.id"), index=True)
    subject: Mapped[str] = mapped_column(String(255))
    moodle_user_id: Mapped[int | None] = mapped_column(BigInteger)
    full_name: Mapped[str] = mapped_column(String(255))


class CourseMember(Base):
    __tablename__ = "course_member"
    __table_args__ = (CheckConstraint("role IN ('student', 'teacher')"),)

    course_id: Mapped[UUID] = mapped_column(ForeignKey("course.id"), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20))


class AdminGrant(Base):
    __tablename__ = "admin_grant"

    connection_id: Mapped[UUID] = mapped_column(ForeignKey("moodle_connection.id"), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), primary_key=True)


class Assignment(Base):
    __tablename__ = "assignment"
    __table_args__ = (UniqueConstraint("course_id", "moodle_assignment_id"), CheckConstraint("revision >= 1"))

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    course_id: Mapped[UUID] = mapped_column(ForeignKey("course.id"), index=True)
    moodle_assignment_id: Mapped[int] = mapped_column(BigInteger)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text)
    due_at: Mapped[datetime | None] = mapped_column(utc_timestamp)
    cutoff_at: Mapped[datetime | None] = mapped_column(utc_timestamp)
    team_submission: Mapped[bool] = mapped_column(Boolean)
    grouping_id: Mapped[int | None] = mapped_column(BigInteger)
    source_url: Mapped[str] = mapped_column(String(2000))
    revision: Mapped[int] = mapped_column(Integer, default=1)
    last_synced_at: Mapped[datetime] = mapped_column(utc_timestamp)


class Team(Base):
    __tablename__ = "team"
    __table_args__ = (UniqueConstraint("course_id", "moodle_group_id"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    course_id: Mapped[UUID] = mapped_column(ForeignKey("course.id"), index=True)
    moodle_group_id: Mapped[int | None] = mapped_column(BigInteger)
    name: Mapped[str] = mapped_column(String(255))
    coordinator_id: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class Invitation(Base):
    __tablename__ = "invitation"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    team_id: Mapped[UUID] = mapped_column(ForeignKey("team.id"))
    project_id: Mapped[UUID | None] = mapped_column(ForeignKey("project.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(utc_timestamp)
    used_by_id: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))


class Project(Base):
    __tablename__ = "project"
    __table_args__ = (
        UniqueConstraint("assignment_id", "team_id"),
        UniqueConstraint("assignment_id", "id"),
        CheckConstraint("reviewed_revision >= 0"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    assignment_id: Mapped[UUID] = mapped_column(ForeignKey("assignment.id"), index=True)
    team_id: Mapped[UUID] = mapped_column(ForeignKey("team.id"), index=True)
    reviewed_revision: Mapped[int] = mapped_column(Integer)
    version: Mapped[int] = mapped_column(Integer, default=1)
    assignment: Mapped[Assignment] = relationship()
    team: Mapped[Team] = relationship()


class ProjectMember(Base):
    __tablename__ = "project_member"
    __table_args__ = (ForeignKeyConstraint(
        ["assignment_id", "project_id"], ["project.assignment_id", "project.id"], ondelete="CASCADE",
    ),)

    assignment_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"), primary_key=True, index=True)
    project_id: Mapped[UUID] = mapped_column(index=True)


class Requirement(Base):
    __tablename__ = "requirement"
    __table_args__ = (UniqueConstraint("project_id", "code"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), index=True)
    code: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)


class Task(Base):
    __tablename__ = "task"
    __table_args__ = (
        CheckConstraint("status IN ('todo', 'doing', 'done')"),
        UniqueConstraint("project_id", "number"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    assignee_id: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))
    due_at: Mapped[datetime | None] = mapped_column(utc_timestamp)
    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("task.id"))
    status: Mapped[str] = mapped_column(String(10), default="todo")
    version: Mapped[int] = mapped_column(Integer, default=1)
    __mapper_args__ = {"version_id_col": version}


class RequirementTask(Base):
    __tablename__ = "requirement_task"

    requirement_id: Mapped[UUID] = mapped_column(ForeignKey("requirement.id", ondelete="CASCADE"), primary_key=True)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), primary_key=True, index=True)


class TaskResultLink(Base):
    __tablename__ = "task_result_link"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    url: Mapped[str] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(utc_timestamp)


class Comment(Base):
    __tablename__ = "task_comment"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), index=True)
    author_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(utc_timestamp)


class LoginSession(Base):
    __tablename__ = "login_session"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    course_id: Mapped[UUID] = mapped_column(ForeignKey("course.id"))
    csrf_token: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(utc_timestamp)


class OidcAttempt(Base):
    __tablename__ = "oidc_attempt"

    state: Mapped[str] = mapped_column(String(64), primary_key=True)
    connection_id: Mapped[UUID] = mapped_column(ForeignKey("moodle_connection.id"))
    nonce: Mapped[str] = mapped_column(String(64))
    browser: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(utc_timestamp)
