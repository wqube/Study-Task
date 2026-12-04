import hmac
from dataclasses import dataclass, replace
from datetime import timedelta
from html import escape
from threading import Lock
from urllib.parse import urlencode
from uuid import UUID

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from b2_lti.protocol import LTI, MEMBERSHIP, secret
from b2_lti.session import demo_enabled, public_url, utcnow
from b3_moodle.secrets import DEMO_TOKEN
from studytask.db import get_db
from studytask.errors import DomainError
from studytask.models import AdminGrant, Connection, Course, User

router = APIRouter(prefix="/demo/moodle", include_in_schema=False)
DEMO_CONNECTION_ID = UUID("10000000-0000-4000-8000-000000000001")
DEMO_CLIENT_ID = "studytask-demo"
DEMO_DEPLOYMENT_ID = "study-course"
ACCOUNTS = {
    "coordinator": (1, "Михаил Баранов", 101, "Learner"),
    "student": (2, "Никита Малышонков", 101, "Learner"),
    "other-team": (3, "Анна Петрова", 101, "Learner"),
    "teacher": (4, "Ирина Волкова", 101, "Instructor"),
    "admin": (5, "Администратор демостенда", 101, "Administrator"),
    "no-group": (6, "Студент без группы", 101, "Learner"),
    "multi-group": (7, "Студент в двух группах", 101, "Learner"),
    "other-course": (8, "Преподаватель другого курса", 202, "Instructor"),
}
ACCOUNT_LABELS = {
    "coordinator": "Михаил · координатор группы 11",
    "student": "Никита · участник группы 11",
    "other-team": "Анна · координатор группы 12",
    "teacher": "Ирина · преподаватель курса",
    "admin": "Администратор интеграции",
    "no-group": "Студент без группы",
    "multi-group": "Студент в двух группах",
    "other-course": "Преподаватель другого курса",
}
COURSES = {
    101: "Конструирование и проектирование ПО",
    202: "Другой учебный курс",
}
BASE_INTRO = (
    "<p>Спроектируйте учебное веб-приложение для командной работы.</p>"
    "<p>Подготовьте ER-диаграмму и опишите программные интерфейсы.</p>"
)
SCENARIOS = {
    "revise": "Изменить описание и срок",
    "fail": "Отключить веб-сервисы",
    "restore": "Восстановить веб-сервисы",
    "remove": "Исключить Никиту из группы 11",
    "reset": "Вернуть исходное задание и группы",
}
DEMO_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
DEMO_HINT_KEY = secret()
SEED_LOCK = Lock()


@dataclass(frozen=True)
class Scenario:
    revised: bool = False
    offline: bool = False
    removed: bool = False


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

    for number, title in COURSES.items():
        course = db.scalar(select(Course).where(
            Course.connection_id == connection.id, Course.moodle_course_id == number
        ))
        if course is None:
            db.add(Course(
                connection_id=connection.id, moodle_course_id=number, lti_context_id=str(number), title=title
            ))
    user = db.scalar(select(User).where(User.connection_id == connection.id, User.subject == "5"))
    if user is None:
        user = User(
            connection_id=connection.id, subject="5", moodle_user_id=5,
            full_name=ACCOUNTS["admin"][1],
        )
        db.add(user)
        db.flush()
    if db.get(AdminGrant, (connection.id, user.id)) is None:
        db.add(AdminGrant(connection_id=connection.id, user_id=user.id))
    db.commit()
    return connection


def _scenario(request: Request) -> Scenario:
    return getattr(request.app.state, "moodle_scenario", Scenario())


@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse)
def school(request: Request, db: Session = Depends(get_db)):
    seed_demo(db)
    state = _scenario(request)
    csrf = request.cookies.get("studytask_demo_csrf") or secret()
    account_links = "".join(
        f'<a class="account" href="/demo/moodle/start/{key}">{escape(label)}</a>'
        for key, label in ACCOUNT_LABELS.items()
    )
    commands = "".join(
        f'<button name="action" value="{key}">{escape(value)}</button>'
        for key, value in SCENARIOS.items()
    )
    response = HTMLResponse(f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Учебный Moodle · StudyTask</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#f5f7fa;color:#172b41;font:16px system-ui,sans-serif}}
main{{width:min(850px,100% - 32px);margin:58px auto}}.panel{{background:white;border:1px solid #d9e2ec;border-radius:12px;padding:25px;margin:16px 0}}
h1{{margin:0;font-size:36px;letter-spacing:-.03em}}h2{{font-size:20px;margin:0 0 14px}}
p{{line-height:1.5}}.accounts{{display:grid;grid-template-columns:repeat(auto-fit,minmax(245px,1fr));gap:8px}}
.account,button{{padding:10px 13px;border-radius:6px;border:1px solid #b9cbdc;background:#f6faff;color:#143f68;font:inherit;text-decoration:none;cursor:pointer}}
.account:first-child{{background:#1c4e85;color:#fff;border-color:#1c4e85}}
.actions{{display:flex;gap:8px;flex-wrap:wrap}}.status{{color:#334e68}}a:hover,button:hover{{outline:2px solid #5c9bd3}}
</style></head><body><main><h1>Учебный Moodle</h1>
<p>Демостенд StudyTask. Запуск выполняет обмен LTI 1.3 с подписанным токеном.</p>
<section class="panel"><h2>Открыть StudyTask</h2><div class="accounts">{account_links}</div></section>
<section class="panel"><h2>Состояние Moodle</h2>
<p class="status">Веб-сервисы: {'отключены' if state.offline else 'доступны'}.
Редакция задания: {'обновлённая' if state.revised else 'исходная'}.
Никита: {'исключён из группы 11' if state.removed else 'в группе 11'}.</p>
<form class="actions" method="post" action="/demo/moodle/scenario">
<input type="hidden" name="csrf" value="{escape(csrf)}">{commands}</form></section>
</main></body></html>""", headers={"Cache-Control": "no-store"})
    response.set_cookie("studytask_demo_csrf", csrf, httponly=True, samesite="strict", path="/demo/moodle")
    return response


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
        "remove": replace(current, removed=True),
        "reset": Scenario(),
    }
    action = form.get("action")
    if not isinstance(action, str) or action not in states:
        raise DomainError(422, "VALIDATION_ERROR", "Неизвестное состояние учебного Moodle")
    request.app.state.moodle_scenario = states[action]
    return RedirectResponse("/demo/moodle", status_code=303)


@router.get("/start/{account}")
def start(account: str, db: Session = Depends(get_db)):
    if account not in ACCOUNTS:
        raise DomainError(404, "NOT_FOUND", "Учебная учётная запись не найдена")
    seed_demo(db)
    hint = jwt.encode(
        {"sub": account, "exp": utcnow() + timedelta(minutes=3)}, DEMO_HINT_KEY, algorithm="HS256"
    )
    query = urlencode({
        "iss": demo_issuer(), "client_id": DEMO_CLIENT_ID,
        "target_link_uri": public_url() + "/lti/launch",
        "login_hint": hint, "lti_message_hint": "studytask-lab",
    })
    return RedirectResponse(f"/lti/login?{query}", status_code=303)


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
        user_id, name, course, role = ACCOUNTS[hint["sub"]]
    except (jwt.PyJWTError, KeyError):
        raise DomainError(401, "INVALID_LTI_LAUNCH", "Выберите учётную запись на странице Moodle") from None
    issued = utcnow()
    token = jwt.encode({
        "iss": demo_issuer(), "aud": DEMO_CLIENT_ID, "sub": str(user_id), "name": name,
        "iat": issued, "exp": issued + timedelta(minutes=3), "nonce": params["nonce"],
        LTI + "message_type": "LtiResourceLinkRequest", LTI + "version": "1.3.0",
        LTI + "deployment_id": DEMO_DEPLOYMENT_ID, LTI + "target_link_uri": target,
        LTI + "resource_link": {"id": "lab3"}, LTI + "context": {"id": str(course), "title": COURSES[course]},
        LTI + "roles": [MEMBERSHIP + role],
    }, DEMO_PRIVATE_KEY, algorithm="RS256", headers={"kid": "demo-moodle"})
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
    return [
        {
            "id": course_id * 10 + 1, "cmid": course_id * 10 + 1, "name": "Учебный IT-проект",
            "intro": BASE_INTRO + ("<p>Добавьте описание формата обмена данными.</p>" if revised else ""),
            "introformat": 1, "duedate": 1797181140 if revised else 1797008340,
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
    if state.offline:
        return HTMLResponse("Учебный Moodle недоступен", status_code=503)
    data = await request.form()
    if data.get("wstoken") != DEMO_TOKEN or data.get("moodlewsrestformat") != "json":
        return {"exception": "moodle_exception", "errorcode": "invalidtoken"}
    function = data.get("wsfunction")
    if function == "mod_assign_get_assignments":
        course_id = int(data.get("courseids[0]", "0"))
        return {"courses": [{"id": course_id, "assignments": _assignments(course_id, state.revised)}], "warnings": []}
    if function == "core_group_get_groupings" and data.get("groupingids[0]") == "33":
        return [{"id": 33, "courseid": 101, "groups": _group_rows(101)}]
    if function == "core_group_get_course_groups":
        return _group_rows(int(data.get("courseid", "0")))
    if function == "core_group_get_group_members":
        members = {11: [1, 7] if state.removed else [1, 2, 7], 12: [3, 7], 21: []}
        group_ids = [int(value) for name, value in data.multi_items() if name.startswith("groupids[")]
        return [{"groupid": group, "userids": members[group]} for group in group_ids if group in members]
    return {"exception": "moodle_exception", "errorcode": "accessexception"}


@router.get("/mod/assign/view.php", response_class=HTMLResponse)
def assignment_source(id: int, request: Request):
    _require_demo()
    assignment = next(
        (row for row in _assignments(id // 10, _scenario(request).revised) if row["cmid"] == id), None
    )
    if assignment is None:
        raise DomainError(404, "NOT_FOUND", "Задание учебного Moodle не найдено")
    return HTMLResponse(f"""<!DOCTYPE html><html lang="ru"><meta charset="utf-8">
<title>{escape(assignment['name'])} · Учебный Moodle</title>
<a href="/demo/moodle">Учебный Moodle</a>
<h1>{escape(assignment['name'])}</h1>{assignment['intro']}</html>""")
