from datetime import datetime, timezone

from sqlalchemy import delete, select

from b3_moodle.client import MoodleAccessError, MoodleUnavailableError
from studytask.errors import DomainError, forbidden, not_found
from studytask.models import Assignment, AssignmentTeam, Course, Project, Team, TeamMember, User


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

    def course(self, course_id):
        if self.principal.course.id != course_id:
            raise not_found()
        if self.principal.role not in {"student", "teacher"}:
            raise forbidden()
        return self.principal.course

    def team(self, team_id):
        team = self.db.get(Team, team_id)
        if team is None or team.course_id != self.principal.course.id:
            raise not_found()
        return team

    def group_ids(self, assignment_id, moodle_user_id):
        return self.db.scalars(
            select(AssignmentTeam.team_id).join(TeamMember, TeamMember.team_id == AssignmentTeam.team_id)
            .where(AssignmentTeam.assignment_id == assignment_id, TeamMember.moodle_user_id == moodle_user_id)
        ).all()

    def require_project(self, project_id, action="read"):
        project = self.db.get(Project, project_id)
        if project is None or project.assignment.course_id != self.principal.course.id:
            raise not_found()
        if self.principal.role == "teacher":
            if action != "read":
                raise forbidden("Преподаватель может просматривать проект.")
            return project
        user = self.principal.user
        if self.principal.role != "student" or self.group_ids(project.assignment_id, user.moodle_user_id) != [project.team_id]:
            raise not_found()
        if action == "coordinate" and project.team.coordinator_id != user.id:
            raise forbidden("Действие доступно координатору команды.")
        return project

    def require_coordinator(self, team):
        user = self.principal.user
        if self.principal.role != "student" or not self.db.get(TeamMember, (team.id, user.moodle_user_id)):
            raise not_found()
        if team.coordinator_id != user.id:
            raise forbidden("Действие доступно координатору команды.")


def snapshot_fields(source):
    return dict(
        title=source.name, description=source.description, due_at=utc(source.due_date),
        cutoff_at=utc(source.cutoff_date), source_url=source.url, team_submission=source.team_submission,
        grouping_id=source.grouping_id or None,
    )


def replace_members(db, team, member_ids):
    existing = set(db.scalars(select(TeamMember.moodle_user_id).where(TeamMember.team_id == team.id)))
    removed = existing - member_ids
    if removed:
        db.execute(delete(TeamMember).where(
            TeamMember.team_id == team.id, TeamMember.moodle_user_id.in_(removed),
        ))
    db.add_all(TeamMember(team_id=team.id, moodle_user_id=uid) for uid in member_ids - existing)
    if team.coordinator_id:
        coordinator = db.get(User, team.coordinator_id)
        if coordinator.moodle_user_id not in member_ids:
            team.coordinator_id = None


def store_teams(db, course_id, memberships):
    teams = {row.moodle_group_id: row for row in db.scalars(select(Team).where(Team.course_id == course_id))}
    by_external = {}
    for group, members in memberships:
        team = teams.get(group.id)
        if team is None:
            team = Team(course_id=course_id, moodle_group_id=group.id, name=group.name)
            db.add(team)
            db.flush()
        else:
            team.name = group.name
        replace_members(db, team, set(members))
        by_external[group.id] = team
    db.flush()
    return by_external


def refresh_assignment_teams(db, assignment, memberships):
    teams = store_teams(db, assignment.course_id, memberships)
    eligible = {team.id for team in teams.values()}
    existing = set(db.scalars(
        select(AssignmentTeam.team_id).where(AssignmentTeam.assignment_id == assignment.id),
    ))
    if existing - eligible:
        db.execute(delete(AssignmentTeam).where(
            AssignmentTeam.assignment_id == assignment.id,
            AssignmentTeam.team_id.in_(existing - eligible),
        ))
    db.add_all(AssignmentTeam(assignment_id=assignment.id, team_id=tid) for tid in eligible - existing)
    return teams


def lock_course(db, course_id):
    # Serialize changes to one course on PostgreSQL and SQLite, including concurrent first imports.
    from sqlalchemy import update
    db.execute(update(Course).where(Course.id == course_id).values(id=Course.id))


def lock_project(db, project_id):
    from sqlalchemy import update
    db.execute(update(Project).where(Project.id == project_id).values(id=Project.id))


class AssignmentService:
    def __init__(self, db):
        self.db = db

    def create_project(self, course, user, source, memberships, team_id=None):
        groups = [group.id for group, members in memberships if user.moodle_user_id in members]
        if len(groups) != 1:
            code = "MULTIPLE_GROUPS" if groups else "NO_GROUP"
            raise DomainError(403, code, "Для задания нужна одна группа Moodle. Обратитесь к преподавателю.")
        db = self.db
        lock_course(db, course.id)
        assignment = db.scalar(select(Assignment).where(
            Assignment.course_id == course.id, Assignment.moodle_assignment_id == source.id,
        ))
        if assignment is None:
            assignment = Assignment(
                course_id=course.id, moodle_assignment_id=source.id,
                last_synced_at=datetime.now(timezone.utc), **snapshot_fields(source),
            )
            db.add(assignment)
            db.flush()
        teams = refresh_assignment_teams(db, assignment, memberships)
        team = teams[groups[0]]
        if team_id and team.id != team_id:
            raise not_found()
        existing = db.scalar(select(Project).where(
            Project.assignment_id == assignment.id, Project.team_id == team.id,
        ))
        if existing:
            db.commit()
            return existing, False
        if team.coordinator_id is None:
            team.coordinator_id = user.id
        if team.coordinator_id != user.id:
            raise forbidden("Проект создаёт координатор команды.")
        project = Project(assignment=assignment, team=team, reviewed_revision=assignment.revision)
        db.add(project)
        db.commit()
        return project, True

    def sync(self, assignment, source, memberships):
        db = self.db
        lock_course(db, assignment.course_id)
        db.refresh(assignment)
        fields = snapshot_fields(source)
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
        refresh_assignment_teams(db, assignment, memberships)
        db.commit()
        return assignment, changed
