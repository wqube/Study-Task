from sqlalchemy import select

from b4_projects.services import utc
from studytask.models import RequirementTask, TaskResultLink, TeamMember, User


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
        select(User).join(TeamMember, User.moodle_user_id == TeamMember.moodle_user_id)
        .where(TeamMember.team_id == project.team_id, User.connection_id == user.connection_id)
        .order_by(User.full_name),
    )
    return {
        "id": project.id, "assignmentId": project.assignment_id, "teamId": project.team_id,
        "reviewedRevision": project.reviewed_revision, "version": project.version,
        "assignment": assignment_dto(project.assignment), "team": team_dto(project.team),
        "members": [user_dto(member) for member in members], "canCoordinate": project.team.coordinator_id == user.id,
    }


def requirement_dto(db, requirement):
    task_ids = db.scalars(select(RequirementTask.task_id).where(RequirementTask.requirement_id == requirement.id))
    return {
        "id": requirement.id, "projectId": requirement.project_id, "code": requirement.code,
        "text": requirement.text, "taskIds": list(task_ids),
    }


def result_link_dto(link):
    return {
        "id": link.id, "taskId": link.task_id, "authorId": link.author_id,
        "url": link.url, "createdAt": utc(link.created_at),
    }


def task_dto(db, task):
    requirement_ids = db.scalars(select(RequirementTask.requirement_id).where(RequirementTask.task_id == task.id))
    links = db.scalars(select(TaskResultLink).where(TaskResultLink.task_id == task.id).order_by(TaskResultLink.created_at))
    return {
        "id": task.id, "projectId": task.project_id, "code": f"T-{task.number}", "title": task.title,
        "description": task.description, "assigneeId": task.assignee_id, "dueAt": utc(task.due_at),
        "parentId": task.parent_id, "status": task.status, "version": task.version,
        "requirementIds": list(requirement_ids), "resultLinks": [result_link_dto(link) for link in links],
    }


def comment_dto(comment):
    return {
        "id": comment.id, "taskId": comment.task_id, "authorId": comment.author_id,
        "body": comment.body, "createdAt": utc(comment.created_at),
    }
