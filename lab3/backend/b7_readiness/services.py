import csv
import io
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select

from studytask.models import Requirement, RequirementTask, Task, TaskResultLink


@dataclass(frozen=True)
class Signals:
    tasks: tuple


class Rule:
    def __init__(self, successor=None):
        self.successor = successor

    def classify(self, signals):
        if self.matches(signals):
            return self.state
        return self.successor.classify(signals)


class NoTasks(Rule):
    state = "noTasks"

    def matches(self, signals):
        return not signals.tasks


class InProgress(Rule):
    state = "inProgress"

    def matches(self, signals):
        return any(task.status != "done" for task, _ in signals.tasks)


class MissingResultLinks(Rule):
    state = "missingResultLinks"

    def matches(self, signals):
        return any(not links for _, links in signals.tasks)


class Ready(Rule):
    state = "ready"

    def matches(self, signals):
        return True


RULES = NoTasks(InProgress(MissingResultLinks(Ready())))
LABELS = {
    "noTasks": "Без задач", "inProgress": "В работе",
    "missingResultLinks": "Нет подтверждений", "ready": "Готово к проверке",
}


class ReadinessService:
    def __init__(self, db):
        self.db = db

    def rows(self, project):
        query = (
            select(Requirement, Task, TaskResultLink.url)
            .outerjoin(RequirementTask, RequirementTask.requirement_id == Requirement.id)
            .outerjoin(Task, (Task.id == RequirementTask.task_id) & (Task.project_id == Requirement.project_id))
            .outerjoin(TaskResultLink, TaskResultLink.task_id == Task.id)
            .where(Requirement.project_id == project.id)
            .order_by(Requirement.code, Requirement.id, Task.number, TaskResultLink.id)
        )
        rows = {}
        for requirement, task, url in self.db.execute(query):
            _, tasks = rows.setdefault(requirement.id, (requirement, {}))
            if task is not None:
                _, urls = tasks.setdefault(task.id, (task, []))
                if url is not None:
                    urls.append(url)
        return [
            (requirement, RULES.classify(Signals(tuple(tasks.values()))), tasks)
            for requirement, tasks in rows.values()
        ]

    def get(self, project):
        items = [{
            "requirementId": requirement.id, "state": state, "taskIds": list(tasks),
            "code": requirement.code, "text": requirement.text,
        } for requirement, state, tasks in self.rows(project)]
        counts = Counter(item["state"] for item in items)
        return {
            "counts": {state: counts[state] for state in LABELS}, "items": items,
            "needsReview": project.reviewed_revision != project.assignment.revision,
        }

    def export_csv(self, project):
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["Код", "Требование", "Состояние", "Задачи", "Подтверждения"])
        for requirement, state, tasks in self.rows(project):
            writer.writerow([
                csv_text(requirement.code), csv_text(requirement.text), LABELS[state],
                ", ".join(f"T-{task.number}" for task, _ in tasks.values()),
                " ".join(url for _, urls in tasks.values() for url in urls),
            ])
        return output.getvalue()


def csv_text(value):
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
