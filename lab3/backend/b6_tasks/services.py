from datetime import datetime, timezone
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm.exc import StaleDataError

from studytask.errors import DomainError, forbidden, not_found, validation
from studytask.models import Task, TaskResultLink, TeamMember, User


class OpenTaskState:
    def allow_incomplete_child(self):
        pass

    def leave(self, db, task, new_status):
        if new_status == "done" and db.scalar(
            select(Task.id).filter_by(parent_id=task.id).where(Task.status != "done").limit(1)
        ):
            raise DomainError(409, "CHILDREN_NOT_DONE", "Сначала завершите дочерние задачи.")


class CompletedTaskState:
    def allow_incomplete_child(self):
        raise DomainError(409, "PARENT_DONE", "Сначала верните родительскую задачу в работу.")

    def leave(self, db, task, new_status):
        if new_status != "done" and task.parent_id:
            task_state(db.get(Task, task.parent_id)).allow_incomplete_child()


OPEN_TASK = OpenTaskState()
COMPLETED_TASK = CompletedTaskState()


def task_state(task):
    return COMPLETED_TASK if task.status == "done" else OPEN_TASK


def validate_url(url):
    try:
        parsed = urlsplit(url)
        parsed.port
        if (
            parsed.scheme in {"http", "https"} and parsed.hostname
            and not parsed.username and not parsed.password
            and not any(char.isspace() or ord(char) < 32 for char in url)
            and "\\" not in url
        ):
            return
    except ValueError:
        pass
    raise validation("Укажите корректную ссылку HTTP или HTTPS.")


class TaskService:
    def __init__(self, db):
        self.db = db

    def assign(self, project, actor, task, assignee_id):
        if task.assignee_id == assignee_id:
            return
        if project.team.coordinator_id != actor.id:
            raise forbidden("Ответственного назначает координатор команды.")
        if assignee_id is not None:
            candidate = self.db.get(User, assignee_id)
            if (
                candidate is None or candidate.connection_id != actor.connection_id
                or candidate.moodle_user_id is None
                or self.db.get(TeamMember, (project.team_id, candidate.moodle_user_id)) is None
            ):
                raise validation("Ответственный должен быть участником группы.")
        task.assignee_id = assignee_id

    def create(self, project, actor, fields):
        db = self.db
        parent_id = fields.get("parent_id")
        if parent_id:
            parent = db.get(Task, parent_id)
            if parent is None or parent.project_id != project.id:
                raise not_found()
            task_state(parent).allow_incomplete_child()
        number = db.scalar(select(func.coalesce(func.max(Task.number), 0)).where(Task.project_id == project.id)) + 1
        data = dict(fields)
        assignee_id = data.pop("assignee_id", None)
        task = Task(project_id=project.id, number=number, **data)
        if assignee_id:
            self.assign(project, actor, task, assignee_id)
        db.add(task)
        db.commit()
        return task

    def update(self, project, actor, task, version, fields):
        if version != task.version:
            raise DomainError(409, "VERSION_CONFLICT", "Задача уже обновлена. Откройте её снова.")
        data = dict(fields)
        if "assignee_id" in data:
            self.assign(project, actor, task, data.pop("assignee_id"))
        if "status" in data:
            task_state(task).leave(self.db, task, data["status"])
        for key, value in data.items():
            setattr(task, key, value)
        try:
            self.db.commit()
        except StaleDataError as exc:
            raise DomainError(409, "VERSION_CONFLICT", "Задача уже обновлена. Откройте её снова.") from exc
        return task

    def add_result_link(self, task, actor, url):
        validate_url(url)
        result = TaskResultLink(task_id=task.id, author_id=actor.id, url=url, created_at=datetime.now(timezone.utc))
        self.db.add(result)
        self.db.commit()
        return result
