from datetime import datetime
from uuid import UUID

from b3_moodle.client import MoodleAssignment, gateway_for
from b4_projects.services import MOODLE_FAILURES, AccessService, AssignmentService, lock_course, moodle_error
from studytask.errors import forbidden, not_found
from studytask.models import Assignment, Course, Project, ProjectMember


class ProjectFacade:
    """Coordinates access checks, Moodle reads, and writes to StudyTask."""

    def __init__(self, access: AccessService):
        self.access = access
        self.db = access.db
        self.assignments = AssignmentService(self.db)

    async def create_project(
        self,
        moodle_assignment_id: int,
        *,
        course_id: UUID | None,
        team_id: UUID | None,
        team_name: str | None,
    ) -> tuple[Project, bool]:
        principal = self.access.principal
        course, role = self.access.course(course_id or principal.course.id)
        if role != "student":
            raise forbidden("Проект создаёт студент этого курса.")
        saved = self.assignments.find(course.id, moodle_assignment_id)
        if saved is not None:
            membership = self.db.get(ProjectMember, (saved.id, principal.user.id))
            if membership is not None:
                project = self.access.require_project(membership.project_id)
                if team_id is not None and team_id != project.team_id:
                    raise not_found()
                return project, False
        if team_id is not None:
            raise not_found()
        source = await self._read_assignment(course, moodle_assignment_id)
        lock_course(self.db, course.id)
        if self.access.course(course.id).role != "student":
            raise forbidden("Проект создаёт студент этого курса.")
        name = team_name or f"Команда {principal.user.full_name}"[:200]
        project, created = self.assignments.create_project(course, principal.user, source, name)
        self.db.commit()
        return project, created

    async def refresh_assignment(self, assignment_id: UUID) -> tuple[Assignment, bool]:
        assignment = self.db.get(Assignment, assignment_id)
        if assignment is None:
            raise not_found()
        course, role = self.access.course(assignment.course_id)
        self._require_sync_permission(assignment, role)
        source = await self._read_assignment(
            course, assignment.moodle_assignment_id, last_synced_at=assignment.last_synced_at,
        )
        lock_course(self.db, course.id)
        self._require_sync_permission(assignment, self.access.course(course.id).role)
        return self.assignments.sync(assignment, source)

    def _require_sync_permission(self, assignment: Assignment, role: str):
        if role == "teacher":
            return
        membership = self.db.get(ProjectMember, (assignment.id, self.access.principal.user.id))
        if membership is None:
            raise not_found()
        self.access.require_project(membership.project_id, "coordinate")

    @staticmethod
    async def _read_assignment(
        course: Course, assignment_id: int, *, last_synced_at: datetime | None = None,
    ) -> MoodleAssignment:
        try:
            return await gateway_for(course.connection).fetch_assignment(course.moodle_course_id, assignment_id)
        except MOODLE_FAILURES as exc:
            raise moodle_error(exc, last_synced_at) from exc
