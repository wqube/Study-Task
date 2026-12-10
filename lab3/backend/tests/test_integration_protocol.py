import asyncio
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from b2_lti import demo, routes
from b2_lti.protocol import validate_launch
from b2_lti.session import require_principal
from b3_moodle import admin
from b3_moodle.client import MoodleAccessError, MoodleGateway, MoodleUnavailableError
from b3_moodle.secrets import DEMO_TOKEN
from studytask.db import Base, get_db, session_factory
from studytask.errors import DomainError


class LaunchFields(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.values = {}
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "input" and fields.get("type") == "hidden":
            self.values[fields["name"]] = fields["value"]


@pytest.fixture
def demo_app(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYTASK_DEMO", "1")
    monkeypatch.setenv("STUDYTASK_PUBLIC_URL", "http://testserver")
    app = FastAPI()
    app.state.db_factory = session_factory(f"sqlite:///{tmp_path / 'test.sqlite3'}")
    Base.metadata.create_all(app.state.db_factory.kw["bind"])
    app.include_router(demo.router)
    app.include_router(routes.router)
    app.include_router(admin.router)

    @app.exception_handler(DomainError)
    def error_handler(request, error):
        return JSONResponse({"code": error.code}, status_code=error.status_code)

    @app.get("/identity")
    def identity(request: Request, db: Session = Depends(get_db)):
        principal = require_principal(request, db)
        return {
            "id": principal.user.id,
            "role": principal.role,
            "csrf": principal.csrf_token,
            "course": principal.course.moodle_course_id,
        }

    async def validate_locally(*args):
        return await validate_launch(*args, transport=httpx.ASGITransport(app=app))

    monkeypatch.setattr(routes, "validate_launch", validate_locally)
    return app


def _launch_form(client, account="coordinator"):
    oidc_form = client.get(f"/demo/moodle/start/{account}")
    assert oidc_form.status_code == 200
    return LaunchFields(oidc_form.text).values


def test_signed_launch_creates_session_and_repeated_login_keeps_identity(demo_app):
    with TestClient(demo_app) as client:
        first = client.post("/lti/launch", data=_launch_form(client), follow_redirects=False)
        assert first.status_code == 303
        assert "HttpOnly" in first.headers["set-cookie"]
        assert first.headers["location"] == "/#/courses"
        identity = client.get("/identity").json()
        assert identity["role"] == "student"
        assert identity["course"] == 101
        first_cookie = client.cookies.get("studytask_session")
        second = client.post("/lti/launch", data=_launch_form(client), follow_redirects=False)
        assert second.status_code == 303
        assert client.cookies.get("studytask_session") != first_cookie
        assert client.get("/identity").json()["id"] == identity["id"]
        with TestClient(demo_app) as old_session:
            old_session.cookies.set("studytask_session", first_cookie)
            assert old_session.get("/identity").status_code == 401



def test_assignment_launch_carries_signed_course_and_assignment(demo_app):
    with TestClient(demo_app) as client:
        for assignment, course in [(1011, 101), (2021, 202)]:
            link = f"/demo/moodle/start/coordinator?assignmentId={assignment}"
            form = LaunchFields(client.get(link).text).values
            response = client.post("/lti/launch", data=form, follow_redirects=False)
            assert response.status_code == 303
            assert response.headers["location"].startswith("/#/course/")
            assert response.headers["location"].endswith(f"/assignment/{assignment}")
            assert client.get("/identity").json()["course"] == course
        assert client.get("/demo/moodle/start/student?assignmentId=2021").status_code == 404


def test_moodle_assignment_with_optional_intro_and_course_warning():
    normal = dict(demo._assignments(101, False)[0])
    hidden = dict(demo._assignments(101, False)[1])
    del hidden["intro"]
    payload = {"courses": [{"id": 101, "assignments": [hidden, normal]}], "warnings": []}
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    gateway = MoodleGateway("https://moodle.example.org", DEMO_TOKEN, transport=transport)
    assignments = asyncio.run(gateway.list_assignments(101))
    assert [(row.id, row.description is None) for row in assignments] == [(1012, True), (1011, False)]
    payload.update(courses=[], warnings=[{"item": "course", "itemid": 101, "warningcode": "1"}])
    with pytest.raises(MoodleAccessError):
        asyncio.run(gateway.list_assignments(101))


def test_launch_requires_initiating_browser_and_consumes_state(demo_app):
    with TestClient(demo_app) as client, TestClient(demo_app) as stranger:
        data = _launch_form(client)
        assert stranger.post("/lti/launch", data=data).status_code == 401
        assert client.post("/lti/launch", data=data, follow_redirects=False).status_code == 303
        cookie_name = routes.cookie_for_state(data["state"])
        client.cookies.set(cookie_name, "A" * 43, path="/lti/launch")
        assert client.post("/lti/launch", data=data).status_code == 401


def test_invalid_launch_signature_does_not_authenticate(demo_app):
    with TestClient(demo_app) as client:
        data = _launch_form(client)
        header, body, signature = data["id_token"].split(".")
        first = "A" if signature[0] != "A" else "B"
        data["id_token"] = f"{header}.{body}.{first}{signature[1:]}"
        response = client.post("/lti/launch", data=data)
        assert response.status_code == 401
        assert client.get("/identity").status_code == 401


def test_login_only_redirects_to_registered_launch_url(demo_app):
    with TestClient(demo_app) as client:
        start = client.get("/demo/moodle/start/coordinator", follow_redirects=False)
        parsed = urlsplit(start.headers["location"])
        params = {key: values[0] for key, values in parse_qs(parsed.query).items()}
        params["target_link_uri"] = "https://example.org/another-application"
        response = client.get(parsed.path, params=params, follow_redirects=False)
        assert response.status_code == 401
        assert "location" not in response.headers


def test_webservices_import_grouping_and_report_offline(demo_app):
    async def read_moodle(should_fail):
        gateway = MoodleGateway(demo.demo_issuer(), DEMO_TOKEN, transport=httpx.ASGITransport(app=demo_app))
        if should_fail:
            with pytest.raises(MoodleUnavailableError):
                await gateway.list_assignments(101)
            return
        assignments = await gateway.list_assignments(101)
        assert [assignment.id for assignment in assignments] == [1011, 1012]
        assert assignments[0].team_submission and assignments[0].cutoff_date > assignments[0].due_date
        assert assignments[1].due_date is None and not assignments[1].team_submission
        groups = await gateway.eligible_memberships(101, assignments[0].grouping_id)
        assert [(group.id, sorted(members)) for group, members in groups] == [(11, [1, 2, 7]), (12, [3, 7])]

    asyncio.run(read_moodle(False))
    with TestClient(demo_app) as client:
        page = client.get("/demo/moodle")
        form = LaunchFields(page.text).values
        assert client.post("/demo/moodle/scenario", data={**form, "action": "fail"}).status_code == 200
    asyncio.run(read_moodle(True))


def test_webservices_rejects_invalid_service_credential(demo_app):
    gateway = MoodleGateway(demo.demo_issuer(), "invalid", transport=httpx.ASGITransport(app=demo_app))
    with pytest.raises(MoodleAccessError):
        asyncio.run(gateway.list_assignments(101))


def test_admin_configuration_requires_grant_and_csrf(demo_app):
    with TestClient(demo_app) as client:
        url = f"/api/v1/connections/{demo.DEMO_CONNECTION_ID}"
        assert client.get(url).status_code == 401
        assert client.post("/lti/launch", data=_launch_form(client), follow_redirects=False).status_code == 303
        assert client.get(url).status_code == 403
        assert client.post("/lti/launch", data=_launch_form(client, "admin"), follow_redirects=False).status_code == 303
        settings = client.get(url).json()
        assert settings["issuer"] == demo.demo_issuer()
        assert "secret" not in str(settings).lower()
        assert client.put(url, json=settings).status_code == 403
        csrf = client.get("/identity").json()["csrf"]
        assert client.put(url, json=settings, headers={"X-CSRF-Token": csrf}).status_code == 200
