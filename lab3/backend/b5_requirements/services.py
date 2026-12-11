from sqlalchemy import select

from studytask.errors import DomainError, not_found
from studytask.models import Requirement, RequirementTask, Task


def create_requirement(db, project, code, text):
    if db.scalar(select(Requirement.id).where(Requirement.project_id == project.id, Requirement.code == code)):
        raise DomainError(409, "DUPLICATE_CODE", "Требование с таким кодом уже существует.")
    requirement = Requirement(project_id=project.id, code=code, text=text)
    db.add(requirement)
    db.commit()
    return requirement


def set_task_link(db, requirement, task_id, *, linked):
    task = db.get(Task, task_id)
    if task is None or task.project_id != requirement.project_id:
        raise not_found()
    current = db.get(RequirementTask, (requirement.id, task_id))
    if linked and current is None:
        db.add(RequirementTask(requirement_id=requirement.id, task_id=task_id))
    if not linked and current is not None:
        db.delete(current)
    db.commit()
