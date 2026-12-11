import hmac
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from html import escape
from threading import Lock
from urllib.parse import urlencode
from uuid import UUID
from zoneinfo import ZoneInfo

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from b2_lti.protocol import LTI, MEMBERSHIP, secret
from b2_lti.session import demo_enabled, public_url, require_principal, utcnow
from b3_moodle.client import MoodleAssignment, parse_date
from b3_moodle.secrets import DEMO_TOKEN
from b4_projects.services import AssignmentService
from studytask.db import get_db
from studytask.errors import DomainError, forbidden, not_found
from studytask.models import (
    AdminGrant, Connection, Course, CourseMember, ProjectMember, Requirement, RequirementTask, Task, User,
)

router = APIRouter(prefix="/demo/moodle", include_in_schema=False)
DEMO_CONNECTION_ID = UUID("10000000-0000-4000-8000-000000000001")
DEMO_CLIENT_ID = "studytask-demo"
DEMO_DEPLOYMENT_ID = "study-course"
ACCOUNTS = {
    "coordinator": (1, "Михаил Баранов", 101, "Learner"),
    "student": (2, "Никита Малышонков", 101, "Learner"),
    "other-team": (3, "Анна Петрова", 101, "Learner"),
    "teacher": (4, "Анна Смирнова", 101, "Instructor"),
    "admin": (5, "Администратор вуза", 101, "Administrator"),
    "no-group": (6, "Студент без группы", 101, "Learner"),
    "multi-group": (7, "Студент в двух группах", 101, "Learner"),
    "other-course": (8, "Преподаватель другого курса", 202, "Instructor"),
}
@dataclass(frozen=True)
class ExampleProject:
    course_title: str
    assignment_title: str
    description: str
    team_name: str
    task_title: str


EXAMPLE_PROJECTS = {
    303: ExampleProject(
        "Базы данных", "Модель базы данных",
        "Спроектируйте схему базы данных учебного расписания и укажите связи между таблицами.",
        "Индекс", "Собрать ER-диаграмму",
    ),
    404: ExampleProject(
        "Веб-разработка", "Веб-приложение для расписания",
        "Сделайте страницу расписания с фильтром по дню недели и поиском по названию занятия.",
        "Спектр", "Сделать фильтр по дню недели",
    ),
}
EXAMPLE_ROLES = {"coordinator": "student", "student": "student", "teacher": "teacher"}
COURSES = {101: "Проектирование ПО", 202: "Другой учебный курс"} | {
    number: project.course_title for number, project in EXAMPLE_PROJECTS.items()
}
BASE_INTRO = "<p>Спроектировать систему и подготовить интерактивный прототип.</p>"
SCENARIOS = {
    "revise": "Изменить описание и срок",
    "fail": "Отключить веб-сервисы",
    "restore": "Восстановить веб-сервисы",
    "reset": "Вернуть исходное задание",
}
DEMO_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
DEMO_HINT_KEY = secret()
SEED_LOCK = Lock()


@dataclass(frozen=True)
class Scenario:
    revised: bool = False
    offline: bool = False
    next_failure: bool = False


def demo_issuer() -> str:
    return public_url() + "/demo/moodle"


def _require_demo() -> None:
    if not demo_enabled():
        raise DomainError(404, "NOT_FOUND", "Страница не найдена")


def seed_demo(db: Session) -> Connection:
    _require_demo()
    with SEED_LOCK:
        return _seed_demo(db)


def _seed_demo(db: Session) -> Connection:
    issuer = demo_issuer()
    connection = db.get(Connection, DEMO_CONNECTION_ID)
    if connection is None:
        connection = Connection(
            id=DEMO_CONNECTION_ID, issuer=issuer, base_url=issuer,
            client_id=DEMO_CLIENT_ID, deployment_id=DEMO_DEPLOYMENT_ID,
            auth_url=issuer + "/oidc", jwks_url=issuer + "/jwks.json",
            ws_token_secret_ref="local-demo",
        )
        db.add(connection)
        db.flush()
    elif connection.issuer != issuer:
        connection.issuer = issuer
        connection.base_url = issuer
        connection.auth_url = issuer + "/oidc"
        connection.jwks_url = issuer + "/jwks.json"

    courses = {}
    for number, title in COURSES.items():
        course = db.scalar(select(Course).where(
            Course.connection_id == connection.id, Course.moodle_course_id == number
        ))
        if course is None:
            course = Course(
                connection_id=connection.id, moodle_course_id=number, lti_context_id=str(number), title=title
            )
            db.add(course)
        else:
            course.title = title
        courses[number] = course
    user = _demo_user(db, connection, "admin")
    if db.get(AdminGrant, (connection.id, user.id)) is None:
        db.add(AdminGrant(connection_id=connection.id, user_id=user.id))
    _seed_example_projects(db, connection, courses)
    db.commit()
    return connection


def _demo_user(db: Session, connection: Connection, account: str) -> User:
    number, name, _, _ = ACCOUNTS[account]
    subject = str(number)
    user = db.scalar(select(User).where(User.connection_id == connection.id, User.subject == subject))
    if user is None:
        user = User(connection_id=connection.id, subject=subject, moodle_user_id=number, full_name=name)
        db.add(user)
        db.flush()
    return user


def _seed_example_projects(db: Session, connection: Connection, courses: dict[int, Course]) -> None:
    people = {account: _demo_user(db, connection, account) for account in EXAMPLE_ROLES}
    coordinator, student = people["coordinator"], people["student"]
    service = AssignmentService(db)
    for number, example in EXAMPLE_PROJECTS.items():
        course = courses[number]
        for account, role in EXAMPLE_ROLES.items():
            user = people[account]
            if db.get(CourseMember, (course.id, user.id)) is None:
                db.add(CourseMember(course_id=course.id, user_id=user.id, role=role))

        assignment = _assignments(number, False)[0]
        source = MoodleAssignment(
            id=assignment["id"], name=example.assignment_title,
            description=example.description, url=public_url() + _source_path(assignment["cmid"]),
            due_date=parse_date(assignment["duedate"]), cutoff_date=parse_date(assignment["cutoffdate"]),
            team_submission=True, grouping_id=None,
        )
        project, created = service.create_project(course, coordinator, source, example.team_name)
        assignment_id = project.assignment_id
        if db.get(ProjectMember, (assignment_id, student.id)) is None:
            db.add(ProjectMember(assignment_id=assignment_id, project_id=project.id, user_id=student.id))
        if created:
            requirement = Requirement(project_id=project.id, code="R-01", text=example.description)
            task = Task(project_id=project.id, number=1, title=example.task_title, assignee_id=coordinator.id)
            db.add_all([requirement, task])
            db.flush()
            db.add(RequirementTask(requirement_id=requirement.id, task_id=task.id))


def _scenario(request: Request) -> Scenario:
    return getattr(request.app.state, "moodle_scenario", Scenario())


def _source_path(assignment_id: int) -> str:
    return f"/demo/moodle/mod/assign/view.php?id={assignment_id}"


@router.get("")
@router.get("/")
def school():
    _require_demo()
    return RedirectResponse(_source_path(1011), status_code=303)


@router.post("/scenario")
async def set_scenario(request: Request):
    _require_demo()
    form = await request.form()
    expected = request.cookies.get("studytask_demo_csrf", "")
    csrf = form.get("csrf")
    if not expected or not isinstance(csrf, str) or not hmac.compare_digest(expected.encode(), csrf.encode()):
        raise DomainError(403, "FORBIDDEN", "Обновите страницу учебного Moodle")
    current = _scenario(request)
    states = {
        "revise": replace(current, revised=True),
        "fail": replace(current, offline=True),
        "restore": replace(current, offline=False),
        "reset": Scenario(),
    }
    action = form.get("action")
    if not isinstance(action, str) or action not in states:
        raise DomainError(422, "VALIDATION_ERROR", "Неизвестное состояние учебного Moodle")
    request.app.state.moodle_scenario = states[action]
    source = form.get("assignment", "1011")
    return RedirectResponse(_source_path(int(source) if isinstance(source, str) and source.isdecimal() else 1011),
                            status_code=303)


@router.post("/next-sync-fails", status_code=204)
def next_sync_fails(request: Request, db: Session = Depends(get_db)):
    _require_demo()
    principal = require_principal(request, db)
    sent = request.headers.get("X-CSRF-Token", "")
    if principal.user.connection_id != DEMO_CONNECTION_ID or not hmac.compare_digest(
        sent.encode(), principal.csrf_token.encode()
    ):
        raise forbidden()
    request.app.state.moodle_scenario = replace(_scenario(request), next_failure=True)
    return Response(status_code=204)


def _account_has_course(account: str, course_id: int) -> bool:
    return account in ACCOUNTS and (
        ACCOUNTS[account][2] == course_id or (account == "coordinator" and course_id == 202)
        or (course_id in EXAMPLE_PROJECTS and account in EXAMPLE_ROLES)
    )


@router.get("/start/{account}")
def start(account: str, assignmentId: int | None = None, db: Session = Depends(get_db)):
    if account not in ACCOUNTS:
        raise not_found()
    course = assignmentId // 10 if assignmentId is not None else ACCOUNTS[account][2]
    if assignmentId is not None and (
        not _account_has_course(account, course)
        or not any(row["id"] == assignmentId for row in _assignments(course, False))
    ):
        raise not_found()
    seed_demo(db)
    hint = jwt.encode(
        {"sub": account, "course": course, "assignment": assignmentId,
         "exp": utcnow() + timedelta(minutes=3)}, DEMO_HINT_KEY, algorithm="HS256"
    )
    query = urlencode({
        "iss": demo_issuer(), "client_id": DEMO_CLIENT_ID,
        "target_link_uri": public_url() + "/lti/launch",
        "login_hint": hint, "lti_message_hint": "studytask-lab",
    })
    response = RedirectResponse(f"/lti/login?{query}", status_code=303)
    response.set_cookie("studytask_demo_account", account, httponly=True, samesite="lax", path="/demo/moodle")
    return response


@router.get("/oidc", response_class=HTMLResponse)
def oidc(request: Request):
    _require_demo()
    params = request.query_params
    target = public_url() + "/lti/launch"
    if (
        params.get("client_id") != DEMO_CLIENT_ID or params.get("redirect_uri") != target
        or params.get("response_type") != "id_token" or params.get("response_mode") != "form_post"
        or not params.get("state") or not params.get("nonce")
    ):
        raise DomainError(401, "INVALID_LTI_LAUNCH", "Учебный Moodle отклонил параметры запуска")
    try:
        hint = jwt.decode(params.get("login_hint", ""), DEMO_HINT_KEY, algorithms=["HS256"],
                          options={"require": ["sub", "exp"]})
        user_id, name, _, role = ACCOUNTS[hint["sub"]]
        course = hint["course"]
        assignment = hint.get("assignment")
    except (jwt.PyJWTError, KeyError):
        raise DomainError(401, "INVALID_LTI_LAUNCH", "Выберите учётную запись на странице Moodle") from None
    issued = utcnow()
    claims = {
        "iss": demo_issuer(), "aud": DEMO_CLIENT_ID, "sub": str(user_id), "name": name,
        "iat": issued, "exp": issued + timedelta(minutes=3), "nonce": params["nonce"],
        LTI + "message_type": "LtiResourceLinkRequest", LTI + "version": "1.3.0",
        LTI + "deployment_id": DEMO_DEPLOYMENT_ID, LTI + "target_link_uri": target,
        LTI + "resource_link": {"id": "lab3"}, LTI + "context": {"id": str(course), "title": COURSES[course]},
        LTI + "roles": [MEMBERSHIP + role],
    }
    if assignment is not None:
        claims[LTI + "custom"] = {"studytask_assignment_id": str(assignment)}
    token = jwt.encode(claims, DEMO_PRIVATE_KEY, algorithm="RS256", headers={"kid": "demo-moodle"})
    return HTMLResponse(f"""<!DOCTYPE html><html lang="ru"><meta charset="utf-8"><title>Открытие StudyTask</title>
<form id="launch" method="post" action="{escape(target)}">
<input type="hidden" name="state" value="{escape(params['state'])}">
<input type="hidden" name="id_token" value="{escape(token)}">
<button>Открыть StudyTask</button></form>
<script>document.getElementById("launch").submit()</script></html>""",
                        headers={"Cache-Control": "no-store"})


@router.get("/jwks.json")
def keys():
    _require_demo()
    return {"keys": [jwt.algorithms.RSAAlgorithm.to_jwk(DEMO_PRIVATE_KEY.public_key(), as_dict=True) | {
        "kid": "demo-moodle", "use": "sig", "alg": "RS256",
    }]}


def _assignments(course_id: int, revised: bool) -> list[dict]:
    if course_id not in COURSES:
        return []
    example = EXAMPLE_PROJECTS.get(course_id)
    title = example.assignment_title if example else (
        "Семестровый проект" if course_id == 101 else "Учебный IT-проект"
    )
    intro = f"<p>{escape(example.description)}</p>" if example else BASE_INTRO
    return [
        {
            "id": course_id * 10 + 1, "cmid": course_id * 10 + 1, "name": title,
            "intro": intro + ("<p>Добавьте описание формата обмена данными.</p>" if revised else ""),
            "introformat": 1, "duedate": 1794574800 if revised else 1793379600,
            "cutoffdate": 1797267540, "teamsubmission": 1, "teamsubmissiongroupingid": 33 if course_id == 101 else 0,
        },
        {
            "id": course_id * 10 + 2, "cmid": course_id * 10 + 2, "name": "Индивидуальный отчёт",
            "intro": "<p>Индивидуальная сдача отчёта.</p>", "introformat": 1, "duedate": 0,
            "cutoffdate": 0, "teamsubmission": 0, "teamsubmissiongroupingid": 0,
        },
    ]


def _group_rows(course_id: int) -> list[dict]:
    if course_id == 101:
        return [{"id": group_id, "name": f"Группа {group_id}", "courseid": 101} for group_id in (11, 12)]
    if course_id == 202:
        return [{"id": 21, "name": "Группа 21", "courseid": 202}]
    return []


@router.post("/webservice/rest/server.php")
async def webservices(request: Request):
    _require_demo()
    state = _scenario(request)
    data = await request.form()
    if data.get("wstoken") != DEMO_TOKEN or data.get("moodlewsrestformat") != "json":
        return {"exception": "moodle_exception", "errorcode": "invalidtoken"}
    function = data.get("wsfunction")
    if state.offline or (state.next_failure and function == "mod_assign_get_assignments"):
        if state.next_failure:
            request.app.state.moodle_scenario = replace(state, next_failure=False)
        return HTMLResponse("Учебный Moodle недоступен", status_code=503)
    if function == "mod_assign_get_assignments":
        course_id = int(data.get("courseids[0]", "0"))
        return {"courses": [{"id": course_id, "assignments": _assignments(course_id, state.revised)}], "warnings": []}
    if function == "core_group_get_groupings" and data.get("groupingids[0]") == "33":
        return [{"id": 33, "courseid": 101, "groups": _group_rows(101)}]
    if function == "core_group_get_course_groups":
        return _group_rows(int(data.get("courseid", "0")))
    if function == "core_group_get_group_members":
        members = {11: [1, 2, 7], 12: [3, 7], 21: []}
        group_ids = [int(value) for name, value in data.multi_items() if name.startswith("groupids[")]
        return [{"groupid": group, "userids": members[group]} for group in group_ids if group in members]
    return {"exception": "moodle_exception", "errorcode": "accessexception"}


@router.get("/mod/assign/view.php", response_class=HTMLResponse)
def assignment_source(id: int, request: Request):
    _require_demo()
    state = _scenario(request)
    course_id = id // 10
    assignment = next((row for row in _assignments(course_id, state.revised) if row["cmid"] == id), None)
    if assignment is None:
        raise not_found()
    account = request.cookies.get("studytask_demo_account", "coordinator")
    if not _account_has_course(account, course_id):
        account = "coordinator"
    csrf = request.cookies.get("studytask_demo_csrf") or secret()
    deadline = "Не задан"
    if assignment["duedate"]:
        deadline = datetime.fromtimestamp(assignment["duedate"], timezone.utc).astimezone(
            ZoneInfo("Europe/Samara")
        ).strftime("%d.%m.%Y, %H:%M")
    commands = " ".join(
        f'<button name="action" value="{key}">{escape(label)}</button>'
        for key, label in SCENARIOS.items()
    )
    response = HTMLResponse(f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(assignment['name'])} · Учебный Moodle</title>
<style>
body{{margin:0;color:#242424;font:16px/1.5 system-ui,sans-serif;background:#f5f5f5}}
main{{margin:3rem auto;max-width:680px;padding:2rem;background:#fff;border:1px solid #ccc}}
nav{{color:#444}} a.launch{{display:inline-block;padding:.55rem 1rem;background:#222;color:#fff;text-decoration:none}}
details{{margin-top:2rem}} button{{margin:.4rem .3rem .1rem 0}}
</style></head>
<body><main><nav>Учебный Moodle / {escape(COURSES[course_id])}</nav>
<h1>{escape(assignment['name'])}</h1>
{assignment['intro']}
<p><strong>Срок сдачи</strong> {escape(deadline)}</p>
<p>Учебная учётная запись: {escape(ACCOUNTS[account][1])}</p>
<a class="launch" href="/demo/moodle/start/{account}?assignmentId={id}">Открыть в StudyTask</a>
<details><summary>Управление демостендом</summary>
<p>Веб-сервисы {'недоступны' if state.offline else 'доступны'}. Редакция {'обновлена' if state.revised else 'исходная'}.</p>
<form method="post" action="/demo/moodle/scenario">
<input type="hidden" name="csrf" value="{escape(csrf)}"><input type="hidden" name="assignment" value="{id}">
{commands}</form></details>
</main></body></html>""", headers={"Cache-Control": "no-store"})
    response.set_cookie("studytask_demo_csrf", csrf, httponly=True, samesite="strict", path="/demo/moodle")
    return response
