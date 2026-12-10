from datetime import datetime, timezone
from hmac import compare_digest
from secrets import token_urlsafe
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from b2_lti.protocol import digest
from b2_lti.session import demo_enabled, require_principal
from b3_moodle.client import gateway_for
from b4_projects.services import (
    MOODLE_FAILURES, AccessService, AssignmentService, lock_course, moodle_error, utc,
)
from b5_requirements.services import create_requirement, set_task_link
from b6_tasks.services import TaskService
from b7_readiness.services import ReadinessService
from studytask.db import get_db
from studytask.errors import DomainError, forbidden, not_found
from studytask.models import AdminGrant, Assignment, Comment, Invitation, Project, ProjectMember, Requirement, Task, TaskResultLink, Team

from . import dto, schemas as s

router = APIRouter(prefix="/api/v1")
Db = Annotated[Session, Depends(get_db)]


def access_for(request: Request, db: Db):
    principal = require_principal(request, db)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        sent_token = request.headers.get("X-CSRF-Token", "")
        if not compare_digest(sent_token.encode(), principal.csrf_token.encode()):
            raise forbidden("Истекла сессия формы. Обновите страницу.")
    return AccessService(db, principal)


Access = Annotated[AccessService, Depends(access_for)]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[int, Query(ge=0)]


def page(rows, cursor, limit, render):
    items = [render(item) for item in rows[cursor:cursor + limit]]
    return {"items": items, "next_cursor": str(cursor + limit) if len(rows) > cursor + limit else None}


def query_page(db, query, cursor, limit, render):
    if cursor >= 2**63:
        return {"items": [], "next_cursor": None}
    rows = db.scalars(query.offset(cursor).limit(limit + 1)).all()
    return {
        "items": render(db, rows[:limit]),
        "next_cursor": str(cursor + limit) if len(rows) > limit else None,
    }


def object_in_project(access, model, object_id, *, write=False):
    row = access.db.get(model, object_id)
    if row is None:
        raise not_found()
    if write:
        project = access.lock_for_write(row.project_id)
        access.db.refresh(row)
    else:
        project = access.require_project(row.project_id)
    return row, project


@router.get("/ui-config", include_in_schema=False)
def ui_config():
    return {"demo": demo_enabled()}


@router.get("/me")
def me(access: Access):
    user = access.principal.user
    grants = access.db.scalars(select(AdminGrant.connection_id).where(
        AdminGrant.user_id == user.id, AdminGrant.connection_id == user.connection_id,
    ))
    roles = [{"courseId": course.id, "title": course.title, "role": role} for course, role in access.courses()]
    return {
        "user": dto.user_dto(user), "courseRoles": roles, "adminConnectionIds": list(grants),
        "csrfToken": access.principal.csrf_token,
    }


@router.get("/courses")
def courses(access: Access, limit: Limit = 50, cursor: Cursor = 0):
    rows = []
    for course, role in access.courses():
        projects = access.projects(course.id, role)
        count = access.db.scalar(select(func.count()).select_from(projects.subquery()))
        if count or role == "teacher":
            assignment_title = access.db.scalar(
                projects.with_only_columns(Assignment.title).order_by(Assignment.title).limit(1)
            )
            row = {"id": course.id, "title": course.title, "teamCount": count, "assignmentTitle": assignment_title}
            if demo_enabled() and course.moodle_course_id == 101 and course.connection.ws_token_secret_ref == "local-demo":
                row["studyYear"] = 3
            rows.append(row)
    return page(rows, cursor, limit, lambda row: row)


@router.get("/courses/{course_id}/assignments")
async def course_assignments(course_id: UUID, access: Access, limit: Limit = 50, cursor: Cursor = 0):
    course, _ = access.course(course_id)
    try:
        assignments = await gateway_for(course.connection).list_assignments(course.moodle_course_id)
    except MOODLE_FAILURES as exc:
        raise moodle_error(exc) from exc
    return page(sorted(assignments, key=lambda row: row.id), cursor, limit, lambda row: {
        "moodleAssignmentId": row.id, "title": row.name, "dueAt": row.due_date,
        "cutoffAt": row.cutoff_date, "teamSubmission": row.team_submission,
    })


@router.get("/courses/{course_id}/assignments/{moodle_assignment_id}")
async def course_assignment(course_id: UUID, moodle_assignment_id: int, access: Access):
    course, _ = access.course(course_id)
    saved = AssignmentService(access.db).find(course_id, moodle_assignment_id)
    if saved is not None:
        return dto.assignment_dto(saved)
    try:
        source = await gateway_for(course.connection).fetch_assignment(course.moodle_course_id, moodle_assignment_id)
    except MOODLE_FAILURES as exc:
        raise moodle_error(exc) from exc
    return {
        "courseId": course_id, "moodleAssignmentId": source.id, "title": source.name,
        "description": source.description or "", "dueAt": source.due_date, "cutoffAt": source.cutoff_date,
        "sourceUrl": source.url, "teamSubmission": source.team_submission, "revision": 1,
    }


@router.get("/courses/{course_id}/teams")
def course_teams(course_id: UUID, access: Access, limit: Limit = 50, cursor: Cursor = 0):
    _, role = access.course(course_id)
    projects = access.projects(course_id, role).with_only_columns(Project.team_id)
    query = select(Team).where(Team.id.in_(projects)).order_by(Team.name, Team.id)
    return page(access.db.scalars(query).all(), cursor, limit, dto.team_dto)


@router.get("/courses/{course_id}/projects")
def course_projects(course_id: UUID, access: Access, limit: Limit = 50, cursor: Cursor = 0,
                    moodleAssignmentId: int | None = None):
    _, role = access.course(course_id)
    query = access.projects(course_id, role).join(Team).order_by(Team.name, Project.id)
    if moodleAssignmentId is not None:
        query = query.where(Assignment.moodle_assignment_id == moodleAssignmentId)

    def render(project):
        summary = ReadinessService(access.db).get(project)
        details = dto.project_dto(access.db, project, access.principal.user)
        return {
            "project": details, "teamName": project.team.name, "assignmentTitle": project.assignment.title,
            "memberCount": len(details["members"]),
            "counts": summary["counts"], "needsReview": summary["needsReview"],
        }

    return page(access.db.scalars(query).all(), cursor, limit, render)


@router.post("/projects", status_code=201)
async def create_project(body: s.ProjectIn, response: Response, access: Access):
    principal = access.principal
    course, role = access.course(body.courseId or principal.course.id)
    if role != "student":
        raise forbidden("Проект создаёт студент этого курса.")
    service = AssignmentService(access.db)
    saved = service.find(course.id, body.moodleAssignmentId)
    if saved is not None:
        membership = access.db.get(ProjectMember, (saved.id, principal.user.id))
        if membership is not None:
            project = access.require_project(membership.project_id)
            if body.teamId is not None and body.teamId != project.team_id:
                raise not_found()
            response.status_code = 200
            return dto.project_dto(access.db, project, principal.user)
    if body.teamId is not None:
        raise not_found()
    try:
        assignment = await gateway_for(course.connection).fetch_assignment(course.moodle_course_id, body.moodleAssignmentId)
    except MOODLE_FAILURES as exc:
        raise moodle_error(exc) from exc
    lock_course(access.db, course.id)
    if access.course(course.id).role != "student":
        raise forbidden("Проект создаёт студент этого курса.")
    team_name = body.teamName or f"Команда {principal.user.full_name}"[:200]
    project, created = service.create_project(course, principal.user, assignment, team_name)
    access.db.commit()
    response.status_code = 201 if created else 200
    return dto.project_dto(access.db, project, principal.user)


@router.get("/projects/{project_id}")
def get_project(project_id: UUID, access: Access):
    return dto.project_dto(access.db, access.require_project(project_id), access.principal.user)


def require_sync_permission(access, assignment, role):
    if role == "teacher":
        return
    membership = access.db.get(ProjectMember, (assignment.id, access.principal.user.id))
    if membership is None:
        raise not_found()
    access.require_project(membership.project_id, "coordinate")


@router.post("/assignments/{assignment_id}/sync")
async def sync_assignment(assignment_id: UUID, access: Access):
    assignment = access.db.get(Assignment, assignment_id)
    if assignment is None:
        raise not_found()
    course, role = access.course(assignment.course_id)
    require_sync_permission(access, assignment, role)
    try:
        source = await gateway_for(course.connection).fetch_assignment(course.moodle_course_id, assignment.moodle_assignment_id)
    except MOODLE_FAILURES as exc:
        raise moodle_error(exc, assignment.last_synced_at) from exc
    lock_course(access.db, course.id)
    require_sync_permission(access, assignment, access.course(course.id).role)
    assignment, changed = AssignmentService(access.db).sync(assignment, source)
    return {"assignment": dto.assignment_dto(assignment), "changed": changed}


@router.post("/projects/{project_id}/review")
def review_project(project_id: UUID, body: s.ReviewIn, access: Access):
    initial = access.require_project(project_id, "coordinate")
    lock_course(access.db, initial.assignment.course_id)
    access.db.refresh(initial.assignment)
    project = access.require_project(project_id, "coordinate")
    if body.revision != project.assignment.revision:
        raise DomainError(409, "REVISION_CHANGED", "В Moodle появилась более свежая редакция.")
    if body.revision != project.reviewed_revision:
        project.reviewed_revision, project.version = body.revision, project.version + 1
    access.db.commit()
    return dto.project_dto(access.db, project, access.principal.user)


@router.get("/projects/{project_id}/requirements")
def requirements(project_id: UUID, access: Access, limit: Limit = 50, cursor: Cursor = 0):
    project = access.require_project(project_id)
    query = select(Requirement).where(Requirement.project_id == project.id).order_by(Requirement.code, Requirement.id)
    return query_page(access.db, query, cursor, limit, dto.requirement_dtos)


@router.post("/projects/{project_id}/requirements", status_code=201)
def add_requirement(project_id: UUID, body: s.RequirementIn, access: Access):
    project = access.lock_for_write(project_id)
    return dto.requirement_dto(access.db, create_requirement(access.db, project, body.code, body.text))


@router.get("/requirements/{requirement_id}")
def get_requirement(requirement_id: UUID, access: Access):
    requirement, _ = object_in_project(access, Requirement, requirement_id)
    return dto.requirement_dto(access.db, requirement)


@router.patch("/requirements/{requirement_id}")
def update_requirement(requirement_id: UUID, body: s.TextIn, access: Access):
    requirement, _ = object_in_project(access, Requirement, requirement_id, write=True)
    requirement.text = body.text
    access.db.commit()
    return dto.requirement_dto(access.db, requirement)


@router.get("/projects/{project_id}/tasks")
def tasks(project_id: UUID, access: Access, assignee: str | None = None, limit: Limit = 50, cursor: Cursor = 0):
    project = access.require_project(project_id)
    query = select(Task).where(Task.project_id == project.id).order_by(Task.number)
    if assignee == "me":
        query = query.where(Task.assignee_id == access.principal.user.id)
    return query_page(access.db, query, cursor, limit, dto.task_dtos)


TASK_KEYS = {"assigneeId": "assignee_id", "dueAt": "due_at", "parentId": "parent_id"}


def task_fields(body, **kwargs):
    return {TASK_KEYS.get(key, key): value for key, value in body.model_dump(**kwargs).items()}


@router.post("/projects/{project_id}/tasks", status_code=201)
def add_task(project_id: UUID, body: s.TaskIn, access: Access):
    project = access.lock_for_write(project_id)
    task = TaskService(access.db).create(project, access.principal.user, task_fields(body))
    return dto.task_dto(access.db, task)


@router.get("/tasks/{task_id}")
def get_task(task_id: UUID, access: Access):
    task, _ = object_in_project(access, Task, task_id)
    return dto.task_dto(access.db, task)


@router.patch("/tasks/{task_id}")
def update_task(task_id: UUID, body: s.TaskUpdate, access: Access):
    task, project = object_in_project(access, Task, task_id, write=True)
    fields = task_fields(body, exclude={"version", "resultUrl"}, exclude_unset=True)
    task = TaskService(access.db).update(
        project, access.principal.user, task, body.version, fields, result_url=body.resultUrl,
    )
    return dto.task_dto(access.db, task)


@router.put("/requirements/{requirement_id}/tasks/{task_id}", status_code=204)
def add_task_link(requirement_id: UUID, task_id: UUID, access: Access):
    requirement, _ = object_in_project(access, Requirement, requirement_id, write=True)
    set_task_link(access.db, requirement, task_id, linked=True)


@router.delete("/requirements/{requirement_id}/tasks/{task_id}", status_code=204)
def remove_task_link(requirement_id: UUID, task_id: UUID, access: Access):
    requirement, _ = object_in_project(access, Requirement, requirement_id, write=True)
    set_task_link(access.db, requirement, task_id, linked=False)


@router.post("/tasks/{task_id}/result-links", status_code=201)
def add_result(task_id: UUID, body: s.LinkIn, access: Access):
    task, _ = object_in_project(access, Task, task_id, write=True)
    result = TaskService(access.db).add_result_link(task, access.principal.user, body.url)
    return dto.result_link_dto(result)


@router.get("/result-links/{result_id}")
def get_result(result_id: UUID, access: Access):
    result = access.db.get(TaskResultLink, result_id)
    if result is None:
        raise not_found()
    object_in_project(access, Task, result.task_id)
    return dto.result_link_dto(result)


@router.delete("/result-links/{result_id}", status_code=204)
def remove_result(result_id: UUID, access: Access):
    result = access.db.get(TaskResultLink, result_id)
    if result is None:
        raise not_found()
    object_in_project(access, Task, result.task_id, write=True)
    access.db.delete(result)
    access.db.commit()


@router.get("/tasks/{task_id}/comments")
def task_comments(task_id: UUID, access: Access):
    object_in_project(access, Task, task_id)
    comments = access.db.scalars(select(Comment).where(Comment.task_id == task_id).order_by(Comment.created_at))
    return {"items": [dto.comment_dto(comment) for comment in comments]}


@router.post("/tasks/{task_id}/comments", status_code=201)
def add_comment(task_id: UUID, body: s.CommentIn, access: Access):
    object_in_project(access, Task, task_id, write=True)
    comment = Comment(task_id=task_id, author_id=access.principal.user.id, body=body.body, created_at=datetime.now(timezone.utc))
    access.db.add(comment)
    access.db.commit()
    return dto.comment_dto(comment)


@router.get("/projects/{project_id}/readiness")
def readiness(project_id: UUID, access: Access):
    return ReadinessService(access.db).get(access.require_project(project_id))


@router.get("/projects/{project_id}/export.csv")
def export_csv(project_id: UUID, access: Access):
    result = ReadinessService(access.db).export_csv(access.require_project(project_id))
    return Response(result, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": 'attachment; filename="studytask_readiness.csv"',
    })


@router.post("/teams/{team_id}/invitations", status_code=201)
def create_team_invitation(team_id: UUID, body: s.InvitationIn, access: Access):
    team = access.db.get(Team, team_id)
    if team is None:
        raise not_found()
    _, role = access.course(team.course_id)
    if role != "student" or team.coordinator_id != access.principal.user.id:
        raise forbidden("Приглашение создаёт координатор.")
    projects = access.db.scalars(access.projects(team.course_id, role).where(Project.team_id == team_id)).all()
    if len(projects) != 1:
        raise DomainError(409, "PROJECT_REQUIRED", "Откройте нужный проект, чтобы создать приглашение.")
    return create_invitation(projects[0].id, body, access)


@router.post("/projects/{project_id}/invitations", status_code=201)
def create_invitation(project_id: UUID, body: s.InvitationIn, access: Access):
    project = access.require_project(project_id, "coordinate")
    if body.expiresAt <= datetime.now(timezone.utc):
        raise DomainError(422, "VALIDATION_ERROR", "Срок действия должен быть в будущем.")
    token = token_urlsafe(32)
    invitation = Invitation(team_id=project.team_id, project_id=project.id,
                            token_hash=digest(token), expires_at=body.expiresAt)
    access.db.add(invitation)
    access.db.commit()
    return {"id": invitation.id, "token": token, "expiresAt": utc(invitation.expires_at)}


@router.post("/invitations/accept")
def accept_invitation(body: s.TokenIn, access: Access):
    principal = access.principal
    invitation = access.db.scalar(select(Invitation).where(Invitation.token_hash == digest(body.token)))
    if invitation is None or invitation.project_id is None:
        raise not_found()
    project = access.db.get(Project, invitation.project_id)
    course_id = project.assignment.course_id
    _, role = access.course(course_id)
    if role != "student":
        raise forbidden("Приглашение предназначено для студента этого курса.")
    lock_course(access.db, course_id)
    if access.course(course_id).role != "student":
        raise forbidden("Приглашение предназначено для студента этого курса.")
    access.db.refresh(invitation)
    if invitation.used_by_id not in {None, principal.user.id}:
        raise DomainError(409, "INVITATION_USED", "Приглашение уже использовано.")
    if invitation.used_by_id is None and utc(invitation.expires_at) <= datetime.now(timezone.utc):
        raise DomainError(409, "INVITATION_EXPIRED", "Срок действия приглашения истёк.")
    membership = access.db.get(ProjectMember, (project.assignment_id, principal.user.id))
    if membership is not None and membership.project_id != project.id:
        raise DomainError(409, "TEAM_ALREADY_JOINED", "У вас уже есть команда по этому заданию.")
    if membership is None:
        access.db.add(ProjectMember(assignment_id=project.assignment_id, project_id=project.id,
                                    user_id=principal.user.id))
    invitation.used_by_id = principal.user.id
    access.db.commit()
    return {
        "teamId": project.team_id, "projectId": project.id, "userId": principal.user.id,
        "role": "coordinator" if project.team.coordinator_id == principal.user.id else "member",
    }
