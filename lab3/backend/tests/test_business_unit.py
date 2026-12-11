from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from b1_api.schemas import RequirementIn, TaskIn, TaskUpdate
from b6_tasks.services import COMPLETED_TASK, OPEN_TASK, task_state, validate_url
from b7_readiness.services import RULES, Signals
from studytask.errors import DomainError


@pytest.mark.parametrize(
    ("statuses", "links", "expected"),
    [
        ([], [], "noTasks"),
        (["todo"], [False], "inProgress"),
        (["doing", "done"], [True, False], "inProgress"),
        (["done"], [False], "missingResultLinks"),
        (["done", "done"], [True, False], "missingResultLinks"),
        (["done", "done"], [True, True], "ready"),
    ],
)
def test_readiness_priority(statuses, links, expected):
    tasks = tuple((SimpleNamespace(status=status), ["link"] if linked else []) for status, linked in zip(statuses, links))
    assert RULES.classify(Signals(tasks)) == expected


@pytest.mark.parametrize("invalid", ["javascript:alert(1)", "ftp://example.org/a", "https://", "https://exa mple.org", "https://user:pwd@example.org"])
def test_invalid_result_links(invalid):
    with pytest.raises(DomainError) as error:
        validate_url(invalid)
    assert error.value.status_code == 422


@pytest.mark.parametrize("valid", ["http://example.org", "https://git.example.org/team/repo/issues/81"])
def test_valid_result_links(valid):
    validate_url(valid)


def test_empty_task_and_requirement_are_invalid():
    with pytest.raises(ValidationError):
        TaskIn(title=" ")
    with pytest.raises(ValidationError):
        RequirementIn(code="R-01", text="\n  ")


def test_task_versions_and_nullable_assignment():
    assert TaskUpdate(version=3, assigneeId=None).model_fields_set == {"version", "assigneeId"}
    with pytest.raises(ValidationError):
        TaskUpdate(status="todo")
    with pytest.raises(ValidationError):
        TaskUpdate(version=3, status=None)


def test_state_prefers_open_behaviour_for_in_progress():
    assert task_state(SimpleNamespace(status="doing")) is OPEN_TASK
    assert task_state(SimpleNamespace(status="todo")) is OPEN_TASK
    assert task_state(SimpleNamespace(status="done")) is COMPLETED_TASK


def test_completed_parent_rejects_incomplete_child():
    with pytest.raises(DomainError) as error:
        COMPLETED_TASK.allow_incomplete_child()
    assert error.value.code == "PARENT_DONE"
