from datetime import datetime, timezone

from sqlalchemy import select, update

from b3_moodle.client import MoodleAccessError, MoodleUnavailableError
from studytask.errors import DomainError, forbidden, not_found
from studytask.models import Assignment, Course, CourseMember, Project, ProjectMember, Team


def utc(value):
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def moodle_error(exc, last_synced_at=None):
    code = "MOODLE_ACCESS_DENIED" if isinstance(exc, MoodleAccessError) else "MOODLE_UNAVAILABLE"
    return DomainError(503, code, "Не удалось получить данные из Moodle.", {"lastSyncedAt": utc(last_synced_at)})


MOODLE_FAILURES = (MoodleAccessError, MoodleUnavailableError)


class AccessService:
    def __init__(self, db, principal):
        self.db = db
        self.principal = principal

    def courses(self):
        return self.db.execute(
            select(Course, CourseMember.role).join(CourseMember, CourseMember.course_id == Course.id)
            .where(Course.connection_id == self.principal.user.connection_id,
                   CourseMember.user_id == self.principal.user.id)
            .order_by(Course.title, Course.id)
        ).all()

    def course(self, course_id):
        entry = self.db.execute(
            select(Course, CourseMember.role).join(CourseMember, CourseMember.course_id == Course.id)
            .where(Course.id == course_id, Course.connection_id == self.principal.user.connection_id,
                   CourseMember.user_id == self.principal.user.id)
        ).one_or_none()
        if entry is None:
            raise not_found()
        return entry

    def projects(self, course_id, role):
        query = select(Project).join(Assignment).where(Assignment.course_id == course_id)
        if role == "student":
            query = query.join(ProjectMember, ProjectMember.project_id == Project.id).where(
                ProjectMember.user_id == self.principal.user.id
            )
        return query

    def require_project(self, project_id, action="read"):
        project = self.db.get(Project, project_id)
        if project is None:
            raise not_found()
        _, role = self.course(project.assignment.course_id)
        if role == "teacher":
            if action != "read":
                raise forbidden("Преподаватель может просматривать проект.")
            return project
        user = self.principal.user
        membership = self.db.get(ProjectMember, (project.assignment_id, user.id))
        if membership is None or membership.project_id != project.id:
            raise not_found()
        if action == "coordinate" and project.team.coordinator_id != user.id:
            raise forbidden("Действие доступно координатору команды.")
        return project

    def lock_for_write(self, project_id):
        project = self.require_project(project_id, "write")
        lock_course(self.db, project.assignment.course_id)
        self.db.execute(update(Project).where(Project.id == project_id).values(id=Project.id))
        return self.require_project(project_id, "write")


def snapshot_fields(source):
    return dict(
        title=source.name, description=source.description or "", due_at=utc(source.due_date),
        cutoff_at=utc(source.cutoff_date), source_url=source.url, team_submission=source.team_submission,
        grouping_id=source.grouping_id or None,
    )


def lock_course(db, course_id):
    # Serialize first imports, project creation, and invitation acceptance in this course.
    db.execute(update(Course).where(Course.id == course_id).values(id=Course.id))


class AssignmentService:
    def __init__(self, db):
        self.db = db

    def find(self, course_id, moodle_assignment_id):
        return self.db.scalar(select(Assignment).where(
            Assignment.course_id == course_id, Assignment.moodle_assignment_id == moodle_assignment_id,
        ))

    def create_project(self, course, user, source, team_name):
        db = self.db
        assignment = self.find(course.id, source.id)
        if assignment is None:
            assignment = Assignment(
                course_id=course.id, moodle_assignment_id=source.id,
                last_synced_at=datetime.now(timezone.utc), **snapshot_fields(source),
            )
            db.add(assignment)
            db.flush()
        membership = db.get(ProjectMember, (assignment.id, user.id))
        if membership is not None:
            return db.get(Project, membership.project_id), False
        team = Team(course_id=course.id, name=team_name, coordinator_id=user.id)
        project = Project(assignment=assignment, team=team, reviewed_revision=assignment.revision)
        db.add(project)
        db.flush()
        db.add(ProjectMember(assignment_id=assignment.id, project_id=project.id, user_id=user.id))
        return project, True

    def sync(self, assignment, source):
        db = self.db
        db.refresh(assignment)
        fields = snapshot_fields(source)
        if source.description is None:
            fields["description"] = assignment.description
        changed = (
            assignment.description != fields["description"]
            or utc(assignment.due_at) != fields["due_at"]
            or utc(assignment.cutoff_at) != fields["cutoff_at"]
        )
        for field, value in fields.items():
            setattr(assignment, field, value)
        if changed:
            assignment.revision += 1
        assignment.last_synced_at = datetime.now(timezone.utc)
        db.commit()
        return assignment, changed
