from collections import defaultdict

from sqlalchemy import select

from b4_projects.services import utc
from studytask.models import ProjectMember, RequirementTask, TaskResultLink, User


def user_dto(user):
    return {"id": user.id, "fullName": user.full_name}


def assignment_dto(assignment):
    return {
        "id": assignment.id, "courseId": assignment.course_id,
        "moodleAssignmentId": assignment.moodle_assignment_id, "title": assignment.title,
        "description": assignment.description, "dueAt": utc(assignment.due_at), "cutoffAt": utc(assignment.cutoff_at),
        "sourceUrl": assignment.source_url, "revision": assignment.revision,
        "lastSyncedAt": utc(assignment.last_synced_at), "teamSubmission": assignment.team_submission,
    }


def team_dto(team):
    return {"id": team.id, "courseId": team.course_id, "name": team.name}


def project_dto(db, project, user):
    members = db.scalars(
        select(User).join(ProjectMember, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project.id)
        .order_by(User.full_name),
    )
    return {
        "id": project.id, "assignmentId": project.assignment_id, "teamId": project.team_id,
        "reviewedRevision": project.reviewed_revision, "version": project.version,
        "assignment": assignment_dto(project.assignment), "team": team_dto(project.team),
        "members": [user_dto(member) for member in members], "canCoordinate": project.team.coordinator_id == user.id,
    }


def requirement_dto(db, requirement):
    return requirement_dtos(db, [requirement])[0]


def requirement_dtos(db, requirements):
    if not requirements:
        return []
    task_ids = defaultdict(list)
    ids = [row.id for row in requirements]
    links = select(RequirementTask.requirement_id, RequirementTask.task_id).where(
        RequirementTask.requirement_id.in_(ids)
    )
    for requirement_id, task_id in db.execute(links):
        task_ids[requirement_id].append(task_id)
    return [{
        "id": requirement.id, "projectId": requirement.project_id, "code": requirement.code,
        "text": requirement.text, "taskIds": task_ids[requirement.id],
    } for requirement in requirements]


def result_link_dto(link):
    return {
        "id": link.id, "taskId": link.task_id, "authorId": link.author_id,
        "url": link.url, "createdAt": utc(link.created_at),
    }


def task_dto(db, task):
    return task_dtos(db, [task])[0]


def task_dtos(db, tasks):
    if not tasks:
        return []
    ids = [row.id for row in tasks]
    requirement_ids = defaultdict(list)
    requirement_links = select(RequirementTask.task_id, RequirementTask.requirement_id).where(
        RequirementTask.task_id.in_(ids)
    )
    for task_id, requirement_id in db.execute(requirement_links):
        requirement_ids[task_id].append(requirement_id)
    result_links = defaultdict(list)
    links = select(TaskResultLink).where(TaskResultLink.task_id.in_(ids)).order_by(TaskResultLink.created_at)
    for link in db.scalars(links):
        result_links[link.task_id].append(result_link_dto(link))
    return [{
        "id": task.id, "projectId": task.project_id, "code": f"T-{task.number}", "title": task.title,
        "description": task.description, "assigneeId": task.assignee_id, "dueAt": utc(task.due_at),
        "parentId": task.parent_id, "status": task.status, "version": task.version,
        "requirementIds": requirement_ids[task.id], "resultLinks": result_links[task.id],
    } for task in tasks]


def comment_dto(comment):
    return {
        "id": comment.id, "taskId": comment.task_id, "authorId": comment.author_id,
        "body": comment.body, "createdAt": utc(comment.created_at),
    }
