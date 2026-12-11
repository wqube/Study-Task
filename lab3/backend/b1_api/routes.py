from datetime import datetime, timezone
from hmac import compare_digest
from secrets import token_urlsafe
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from b2_lti.protocol import digest
from b2_lti.session import demo_enabled, require_principal
from b3_moodle.client import gateway_for
from b4_projects.services import (
    MOODLE_FAILURES, AccessService, AssignmentService, lock_course, lock_project, moodle_error, store_teams, utc,
)
from b5_requirements.services import create_requirement, set_task_link
from b6_tasks.services import TaskService
from b7_readiness.services import ReadinessService
from studytask.db import get_db
from studytask.errors import DomainError, forbidden, not_found
from studytask.models import AdminGrant, Assignment, Comment, Invitation, Project, Requirement, Task, TaskResultLink, Team, TeamMember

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


def object_in_project(access, model, object_id, *, write=False):
    row = access.db.get(model, object_id)
    if row is None:
        raise not_found()
    if write:
        lock_course(access.db, access.principal.course.id)
        lock_project(access.db, row.project_id)
        access.db.refresh(row)
    project = access.require_project(row.project_id, "write" if write else "read")
    return row, project


@router.get("/ui-config", include_in_schema=False)
def ui_config():
    return {"demo": demo_enabled()}


@router.get("/me")
def me(access: Access):
    user = access.principal.user
    course = access.principal.course
    role = access.principal.role
    grants = access.db.scalars(select(AdminGrant.connection_id).where(
        AdminGrant.user_id == user.id, AdminGrant.connection_id == user.connection_id,
    ))
    roles = [{"courseId": course.id, "role": role}] if role in {"student", "teacher"} else []
    return {
        "user": dto.user_dto(user), "courseRoles": roles, "adminConnectionIds": list(grants),
        "csrfToken": access.principal.csrf_token,
    }


@router.get("/courses")
def courses(access: Access, limit: Limit = 50, cursor: Cursor = 0):
    course = access.principal.course
    rows = [course] if access.principal.role in {"student", "teacher"} else []
    return page(rows, cursor, limit, lambda row: {"id": row.id, "title": row.title})


@router.get("/courses/{course_id}/assignments")
async def course_assignments(course_id: UUID, access: Access, limit: Limit = 50, cursor: Cursor = 0):
    course = access.course(course_id)
    try:
        assignments = await gateway_for(course.connection).list_assignments(course.moodle_course_id)
    except MOODLE_FAILURES as exc:
        raise moodle_error(exc) from exc
    return page(sorted(assignments, key=lambda row: row.id), cursor, limit, lambda row: {
        "moodleAssignmentId": row.id, "title": row.name, "dueAt": row.due_date,
        "cutoffAt": row.cutoff_date, "teamSubmission": row.team_submission,
    })


@router.get("/courses/{course_id}/teams")
async def course_teams(course_id: UUID, access: Access, limit: Limit = 50, cursor: Cursor = 0):
    course = access.course(course_id)
    db = access.db
    if not db.scalar(select(Team.id).where(Team.course_id == course_id).limit(1)):
        try:
            memberships = await gateway_for(course.connection).eligible_memberships(course.moodle_course_id, None)
        except MOODLE_FAILURES as exc:
            raise moodle_error(exc) from exc
        lock_course(db, course_id)
        store_teams(db, course_id, memberships)
        db.commit()
    teams = select(Team).where(Team.course_id == course_id).order_by(Team.name, Team.id)
    if access.principal.role == "student":
        teams = teams.join(TeamMember).where(TeamMember.moodle_user_id == access.principal.user.moodle_user_id)
    return page(db.scalars(teams).all(), cursor, limit, dto.team_dto)


@router.get("/courses/{course_id}/projects")
def course_projects(course_id: UUID, access: Access, limit: Limit = 50, cursor: Cursor = 0):
    access.course(course_id)
    query = select(Project).join(Assignment).where(Assignment.course_id == course_id).order_by(Project.id)
    projects = []
    for project in access.db.scalars(query):
        try:
            access.require_project(project.id)
        except DomainError as exc:
            if exc.status_code != 404:
                raise
        else:
            projects.append(project)

    def render(project):
        summary = ReadinessService(access.db).get(project)
        return {
            "project": dto.project_dto(access.db, project, access.principal.user),
            "teamName": project.team.name, "assignmentTitle": project.assignment.title,
            "counts": summary["counts"], "needsReview": summary["needsReview"],
        }

    return page(projects, cursor, limit, render)


@router.post("/projects", status_code=201)
async def create_project(body: s.ProjectIn, response: Response, access: Access):
    principal = access.principal
    if principal.role != "student":
        raise forbidden("Проект создаёт координатор команды.")
    team = access.team(body.teamId) if body.teamId else None
    existing_assignment = access.db.scalar(select(Assignment).where(
        Assignment.course_id == principal.course.id, Assignment.moodle_assignment_id == body.moodleAssignmentId,
    ))
    if existing_assignment:
        matching = access.group_ids(existing_assignment.id, principal.user.moodle_user_id)
        if len(matching) == 1 and (team is None or matching == [team.id]):
            existing = access.db.scalar(select(Project).where(
                Project.assignment_id == existing_assignment.id, Project.team_id == matching[0],
            ))
            if existing:
                response.status_code = 200
                return dto.project_dto(access.db, existing, principal.user)
    gateway = gateway_for(principal.course.connection)
    try:
        assignment = await gateway.fetch_assignment(principal.course.moodle_course_id, body.moodleAssignmentId)
        if not assignment.team_submission:
            raise DomainError(422, "NOT_TEAM_SUBMISSION", "В Moodle отключена групповая сдача для этого задания.")
        memberships = await gateway.eligible_memberships(principal.course.moodle_course_id, assignment.grouping_id)
    except MOODLE_FAILURES as exc:
        raise moodle_error(exc) from exc
    project, created = AssignmentService(access.db).create_project(
        principal.course, principal.user, assignment, memberships, body.teamId,
    )
    response.status_code = 201 if created else 200
    return dto.project_dto(access.db, project, principal.user)


@router.get("/projects/{project_id}")
def get_project(project_id: UUID, access: Access):
    return dto.project_dto(access.db, access.require_project(project_id), access.principal.user)


@router.post("/assignments/{assignment_id}/sync")
async def sync_assignment(assignment_id: UUID, access: Access):
    principal = access.principal
    assignment = access.db.get(Assignment, assignment_id)
    if assignment is None or assignment.course_id != principal.course.id:
        raise not_found()
    if principal.role != "teacher":
        groups = access.group_ids(assignment_id, principal.user.moodle_user_id)
        project = access.db.scalar(select(Project).where(
            Project.assignment_id == assignment_id, Project.team_id.in_(groups),
        ).limit(1))
        if project is None:
            raise not_found()
        access.require_project(project.id, "coordinate")
    gateway = gateway_for(principal.course.connection)
    try:
        source = await gateway.fetch_assignment(principal.course.moodle_course_id, assignment.moodle_assignment_id)
        memberships = await gateway.eligible_memberships(
            principal.course.moodle_course_id, source.grouping_id,
        ) if source.team_submission else []
    except MOODLE_FAILURES as exc:
        raise moodle_error(exc, assignment.last_synced_at) from exc
    assignment, changed = AssignmentService(access.db).sync(assignment, source, memberships)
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
    return page(access.db.scalars(query).all(), cursor, limit, lambda row: dto.requirement_dto(access.db, row))


@router.post("/projects/{project_id}/requirements", status_code=201)
def add_requirement(project_id: UUID, body: s.RequirementIn, access: Access):
    lock_course(access.db, access.principal.course.id)
    lock_project(access.db, project_id)
    project = access.require_project(project_id, "write")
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
    return page(access.db.scalars(query).all(), cursor, limit, lambda row: dto.task_dto(access.db, row))


TASK_KEYS = {"assigneeId": "assignee_id", "dueAt": "due_at", "parentId": "parent_id"}


def task_fields(body, **kwargs):
    return {TASK_KEYS.get(key, key): value for key, value in body.model_dump(**kwargs).items()}


@router.post("/projects/{project_id}/tasks", status_code=201)
def add_task(project_id: UUID, body: s.TaskIn, access: Access):
    lock_course(access.db, access.principal.course.id)
    lock_project(access.db, project_id)
    project = access.require_project(project_id, "write")
    task = TaskService(access.db).create(project, access.principal.user, task_fields(body))
    return dto.task_dto(access.db, task)


@router.get("/tasks/{task_id}")
def get_task(task_id: UUID, access: Access):
    task, _ = object_in_project(access, Task, task_id)
    return dto.task_dto(access.db, task)


@router.patch("/tasks/{task_id}")
def update_task(task_id: UUID, body: s.TaskUpdate, access: Access):
    task, project = object_in_project(access, Task, task_id, write=True)
    fields = task_fields(body, exclude={"version"}, exclude_unset=True)
    task = TaskService(access.db).update(project, access.principal.user, task, body.version, fields)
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
def create_invitation(team_id: UUID, body: s.InvitationIn, access: Access):
    team = access.team(team_id)
    access.require_coordinator(team)
    if body.expiresAt <= datetime.now(timezone.utc):
        raise DomainError(422, "VALIDATION_ERROR", "Срок действия должен быть в будущем.")
    token = token_urlsafe(32)
    invitation = Invitation(team_id=team.id, token_hash=digest(token), expires_at=body.expiresAt)
    access.db.add(invitation)
    access.db.commit()
    return {"id": invitation.id, "token": token, "expiresAt": utc(invitation.expires_at)}


@router.post("/invitations/accept")
def accept_invitation(body: s.TokenIn, access: Access):
    principal = access.principal
    if principal.role != "student":
        raise forbidden()
    lock_course(access.db, principal.course.id)
    invitation = access.db.scalar(select(Invitation).where(Invitation.token_hash == digest(body.token)))
    if invitation is None:
        raise not_found()
    team = access.team(invitation.team_id)
    if principal.user.moodle_user_id is None or access.db.get(TeamMember, (team.id, principal.user.moodle_user_id)) is None:
        raise not_found()
    if invitation.used_by_id not in {None, principal.user.id}:
        raise DomainError(409, "INVITATION_USED", "Приглашение уже использовано.")
    if invitation.used_by_id is None:
        if utc(invitation.expires_at) <= datetime.now(timezone.utc):
            raise DomainError(409, "INVITATION_EXPIRED", "Срок действия приглашения истёк.")
        invitation.used_by_id = principal.user.id
        access.db.commit()
    return {"teamId": team.id, "userId": principal.user.id, "role": "coordinator" if team.coordinator_id == principal.user.id else "member"}
