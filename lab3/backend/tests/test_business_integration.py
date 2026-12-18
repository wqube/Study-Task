from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from b1_api import routes
from b2_lti.protocol import digest
from b3_moodle.client import MoodleAssignment, MoodleUnavailableError
from b4_projects import facade
from studytask.main import create_app
from studytask.models import Connection, Course, CourseMember, LoginSession, User


class MoodleFixture:
    def __init__(self):
        self.down = False
        self.description = "Подготовьте дизайн и автоматические тесты."
        self.now = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)

    async def list_assignments(self, course_id):
        return [await self.fetch_assignment(course_id, 1011), await self.fetch_assignment(course_id, 1012)]

    async def fetch_assignment(self, course_id, assignment_id):
        if self.down:
            raise MoodleUnavailableError("Учебный отказ")
        return MoodleAssignment(
            assignment_id, "Учебное задание", self.description,
            "https://moodle.example.org/mod/assign/view.php?id=41",
            self.now if assignment_id == 1011 else None,
            self.now + timedelta(days=7) if assignment_id == 1011 else None,
            assignment_id == 1011, 901 if assignment_id == 1011 else None,
        )

@pytest.fixture
def system(tmp_path, monkeypatch):
    monkeypatch.delenv("STUDYTASK_DEMO", raising=False)
    app = create_app(f"sqlite:///{tmp_path / 'business.sqlite3'}")
    moodle = MoodleFixture()
    monkeypatch.setattr(routes, "gateway_for", lambda _: moodle)
    monkeypatch.setattr(facade, "gateway_for", lambda _: moodle)
    with TestClient(app) as client:
        with app.state.db_factory() as db:
            connection = Connection(
                base_url="https://moodle.example.org", issuer="https://moodle.example.org",
                client_id="example", deployment_id="test", jwks_url="https://moodle.example.org/keys",
                auth_url="https://moodle.example.org/auth",
            )
            db.add(connection)
            db.flush()
            course = Course(connection_id=connection.id, lti_context_id="context-101", moodle_course_id=101, title="Курс 101")
            other = Course(connection_id=connection.id, lti_context_id="context-202", moodle_course_id=202, title="Курс 202")
            db.add_all([course, other])
            db.flush()
            ids = {}
            for uid, assigned_course, role in (
                (1, course, "student"), (2, course, "student"), (3, course, "student"), (4, course, "teacher"),
                (5, course, "student"), (6, course, "student"), (7, other, "student"),
            ):
                user = User(connection_id=connection.id, subject=f"moodle-{uid}", moodle_user_id=uid, full_name=f"Пользователь {uid}")
                db.add(user)
                db.flush()
                ids[uid] = str(user.id)
                db.add(CourseMember(course_id=assigned_course.id, user_id=user.id, role=role))
                db.add(LoginSession(
                    id=digest(f"mock-{uid}"), user_id=user.id, course_id=assigned_course.id,
                    csrf_token=f"token-{uid}", expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
                ))
            db.add(CourseMember(course_id=other.id, user_id=UUID(ids[1]), role="student"))
            db.commit()
        yield client, moodle, str(course.id), ids, str(other.id)


def call(system, method, path, uid=1, **params):
    client = system[0]
    client.cookies.clear()
    headers = {}
    if uid:
        client.cookies.set("studytask_session", f"mock-{uid}")
        headers["X-CSRF-Token"] = f"token-{uid}"
    return client.request(method, "/api/v1" + path, headers=headers, **params)


def import_project(system, uid=1, assignment=1011, **fields):
    return call(system, "POST", "/projects", uid, json={
        "moodleAssignmentId": assignment, "teamName": f"Команда {uid}", **fields,
    })


def make_invitation(system, project_id, uid=1):
    response = call(system, "POST", f"/projects/{project_id}/invitations", uid, json={
        "expiresAt": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
    })
    assert response.status_code == 201
    return response.json()["token"]


def accept(system, token, uid=2):
    return call(system, "POST", "/invitations/accept", uid, json={"token": token})


def create_requirement(system, project):
    return call(system, "POST", f"/projects/{project}/requirements", json={"text": "Тесты", "code": "R-01"})


def create_task(system, project, **fields):
    return call(system, "POST", f"/projects/{project}/tasks", json={"title": "Проверить API", **fields})


def test_project_creation_is_idempotent_and_assignment_can_be_individual(system):
    selections = call(system, "GET", f"/courses/{system[2]}/assignments").json()["items"]
    assert selections[0]["teamSubmission"]
    assert selections[0]["cutoffAt"] > selections[0]["dueAt"]
    assert not selections[1]["teamSubmission"] and selections[1]["dueAt"] is None
    individual = import_project(system, assignment=1012)
    assert individual.status_code == 201 and individual.json()["canCoordinate"]
    first = import_project(system)
    repeat = import_project(system)
    other = import_project(system, uid=3)
    assert (first.status_code, repeat.status_code, other.status_code) == (201, 200, 201)
    assert first.json()["id"] == repeat.json()["id"] != other.json()["id"]
    assert first.json()["team"]["name"] == "Команда 1"
    assert import_project(system, uid=4).status_code == 403


def test_project_invitation_grants_access_to_student_of_course_only(system):
    first = import_project(system).json()["id"]
    second = import_project(system, uid=3).json()["id"]
    first_token = make_invitation(system, first)
    assert call(system, "GET", f"/projects/{first}", 2).status_code == 404
    assert accept(system, first_token, 7).status_code == 404
    assert accept(system, first_token, 4).status_code == 403
    assert accept(system, "недействительный токен").status_code == 404
    invited = accept(system, first_token)
    assert invited.status_code == 200 and invited.json()["projectId"] == first
    assert accept(system, first_token).json() == invited.json()
    assert accept(system, first_token, 5).json()["error"]["code"] == "INVITATION_USED"
    assert accept(system, make_invitation(system, second, uid=3)).json()["error"]["code"] == "TEAM_ALREADY_JOINED"
    assert import_project(system, uid=2).json()["id"] == first
    assert call(system, "GET", f"/projects/{first}", 2).status_code == 200


def test_courses_only_list_student_projects_across_verified_courses(system):
    first_course, second_course = system[2], system[4]

    def courses():
        return {row["id"] for row in call(system, "GET", "/courses").json()["items"]}

    assert courses() == set()
    assert call(system, "GET", f"/courses/{second_course}/assignments/2021").status_code == 200
    assert courses() == set()
    first = import_project(system, courseId=first_course).json()["id"]
    assert courses() == {first_course}
    second = import_project(system, assignment=2021, courseId=second_course).json()["id"]
    assert courses() == {first_course, second_course}
    assert call(system, "GET", f"/projects/{second}").status_code == 200
    assert call(system, "GET", f"/projects/{second}", 2).status_code == 404
    assert call(system, "GET", f"/projects/{first}", 7).status_code == 404


def test_board_links_and_readiness_flow(system):
    project = import_project(system).json()["id"]
    assert accept(system, make_invitation(system, project)).status_code == 200
    task = create_task(system, project, assigneeId=system[3][2]).json()
    req = create_requirement(system, project).json()
    task_path = f"/tasks/{task['id']}"
    req_path = f"/requirements/{req['id']}/tasks/{task['id']}"
    readiness_path = f"/projects/{project}/readiness"
    assert call(system, "GET", readiness_path).json()["counts"]["noTasks"] == 1
    assert call(system, "PUT", req_path).status_code == 204
    assert call(system, "PUT", req_path).status_code == 204
    assert call(system, "GET", readiness_path).json()["counts"]["inProgress"] == 1
    edited = call(system, "PATCH", task_path, 2, json={"version": task["version"], "status": "done"})
    assert edited.status_code == 200, edited.text
    assert call(system, "PATCH", task_path, json={"version": task["version"], "status": "todo"}).status_code == 409
    assert call(system, "GET", readiness_path).json()["counts"]["missingResultLinks"] == 1
    assert call(system, "POST", task_path + "/result-links", json={"url": "file:///tmp/test"}).status_code == 422
    saved = call(system, "PATCH", task_path, json={"version": edited.json()["version"], "resultUrl": "https://example.org/commit"})
    assert saved.status_code == 200
    link = saved.json()["resultLinks"][0]
    assert call(system, "GET", readiness_path).json()["counts"]["ready"] == 1
    assert "https://example.org/commit" in call(system, "GET", f"/projects/{project}/export.csv").text
    other = create_task(system, project, title="Вторая задача").json()
    task_list = f"/projects/{project}/tasks?limit=1"
    first_page = call(system, "GET", task_list).json()
    assert first_page == {"items": [saved.json()], "next_cursor": "1"}
    assert call(system, "GET", task_list + "&cursor=1").json() == {"items": [other], "next_cursor": None}
    assert call(system, "GET", task_list + "&cursor=9223372036854775808").json() == {
        "items": [], "next_cursor": None,
    }
    assert call(system, "GET", f"/projects/{project}/requirements?limit=1").json()["items"][0]["taskIds"] == [
        task["id"],
    ]
    assert call(system, "DELETE", f"/result-links/{link['id']}").status_code == 204
    assert call(system, "DELETE", req_path).status_code == 204
    assert call(system, "GET", readiness_path).json()["counts"]["noTasks"] == 1
    assert call(system, "GET", task_path).status_code == 200


def test_sync_preserves_membership_and_previous_snapshot_on_moodle_failure(system):
    project = import_project(system).json()
    pid = project["id"]
    path = f"/assignments/{project['assignmentId']}/sync"
    req = create_requirement(system, pid).json()
    assert accept(system, make_invitation(system, pid)).status_code == 200
    task = create_task(system, pid, assigneeId=system[3][2]).json()
    assert call(system, "GET", f"/projects/{pid}", 2).status_code == 200
    system[1].down = True
    failed = call(system, "POST", path)
    assert failed.status_code == 503 and failed.json()["error"]["details"]["lastSyncedAt"]
    assert call(system, "GET", f"/tasks/{task['id']}", 2).status_code == 200
    system[1].down = False
    system[1].description = "Новая редакция задания"
    synced = call(system, "POST", path).json()
    assert synced["changed"] and synced["assignment"]["revision"] == 2
    assert call(system, "GET", f"/projects/{pid}", 2).status_code == 200
    assert call(system, "GET", f"/tasks/{task['id']}").json()["assigneeId"] == system[3][2]
    assert call(system, "GET", f"/projects/{pid}/requirements").json()["items"][0]["id"] == req["id"]
    assert call(system, "POST", f"/projects/{pid}/review", json={"revision": 1}).status_code == 409
    assert call(system, "POST", f"/projects/{pid}/review", json={"revision": 2}).json()["reviewedRevision"] == 2
    system[1].description = None
    last = call(system, "POST", path).json()
    assert last["assignment"]["description"] == "Новая редакция задания" and not last["changed"]


def test_teacher_reads_only_own_course(system):
    project = import_project(system).json()["id"]
    assert call(system, "GET", f"/projects/{project}", 4).status_code == 200
    assert call(system, "POST", f"/projects/{project}/tasks", 4, json={"title": "X"}).status_code == 403
    assert call(system, "GET", f"/projects/{project}", 7).status_code == 404


@pytest.mark.parametrize("uid", [None, 3, 7])
@pytest.mark.parametrize("kind", ["project", "requirement", "task", "result"])
def test_nfr_access_matrix(system, uid, kind):
    first = import_project(system)
    assert first.status_code == 201
    project = first.json()
    pid = project["id"]

    if uid == 3:
        # Проверяем участника другой команды, а не просто однокурсника.
        other_coordinator = 5
        second = import_project(system, uid=other_coordinator)
        assert second.status_code == 201
        other = second.json()
        assert other["assignmentId"] == project["assignmentId"]
        assert other["id"] != pid
        assert other["teamId"] != project["teamId"]

        token = make_invitation(system, other["id"], uid=other_coordinator)
        joined = accept(system, token, uid=uid)
        assert joined.status_code == 200
        membership = joined.json()
        assert membership["projectId"] == other["id"]
        assert membership["userId"] == system[3][uid]
        assert membership["role"] == "member"

    req = create_requirement(system, pid).json()["id"]
    tid = create_task(system, pid).json()["id"]
    result = call(system, "POST", f"/tasks/{tid}/result-links", json={"url": "https://example.org"}).json()["id"]
    cases = {
        "project": ("GET", f"/projects/{pid}", "POST", f"/projects/{pid}/review", {"revision": 1}),
        "requirement": ("GET", f"/requirements/{req}", "PATCH", f"/requirements/{req}", {"text": "Чужое"}),
        "task": ("GET", f"/tasks/{tid}", "PATCH", f"/tasks/{tid}", {"version": 1, "status": "done"}),
        "result": ("GET", f"/result-links/{result}", "DELETE", f"/result-links/{result}", None),
    }
    read_method, read, write_method, write, body = cases[kind]
    status = 401 if uid is None else 404
    assert call(system, read_method, read, uid).status_code == status
    assert call(system, write_method, write, uid, json=body).status_code == status
