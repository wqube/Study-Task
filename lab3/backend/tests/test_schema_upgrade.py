import sqlite3
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from studytask.main import create_app


def test_sqlite_upgrade_preserves_work_and_unambiguous_members(tmp_path):
    file = tmp_path / "legacy.sqlite3"
    initial = Path(__file__).resolve().parents[1] / "migrations" / "001_schema.sql"
    schema = initial.read_text().replace("UUID", "CHAR(32)").replace("TIMESTAMP WITH TIME ZONE", "DATETIME")
    connection, course, student, ambiguous, assignment, first_team, second_team, project, task, link, invite = (
        uuid4().hex for _ in range(11)
    )
    now = "2026-12-01 10:00:00"
    with sqlite3.connect(file) as old:
        old.executescript(schema)
        old.execute(
            "INSERT INTO moodle_connection VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (connection, "https://moodle.example.org", "https://moodle.example.org", "client", "deployment",
             "https://moodle.example.org/keys", "https://moodle.example.org/auth", "env", "configured"),
        )
        old.execute("INSERT INTO course VALUES (?, ?, 101, '101', 'Курс')", (course, connection))
        for uid, moodle_id in ((student, 1), (ambiguous, 2)):
            old.execute("INSERT INTO app_user VALUES (?, ?, ?, ?, 'Студент')", (uid, connection, str(moodle_id), moodle_id))
            old.execute("INSERT INTO course_member VALUES (?, ?, 'student')", (course, uid))
        old.execute(
            "INSERT INTO assignment VALUES (?, ?, 1011, 'Задание', 'Описание', NULL, NULL, 1, 33, ?, 1, ?)",
            (assignment, course, "https://moodle.example.org/assign", now),
        )
        old.execute("INSERT INTO team VALUES (?, ?, 11, 'Альфа', ?)", (first_team, course, student))
        old.execute("INSERT INTO team VALUES (?, ?, 12, 'Бета', NULL)", (second_team, course))
        old.executemany("INSERT INTO assignment_team VALUES (?, ?)", [(assignment, first_team), (assignment, second_team)])
        old.executemany("INSERT INTO team_member VALUES (?, ?)", [(first_team, 1), (first_team, 2), (second_team, 2)])
        old.execute("INSERT INTO project VALUES (?, ?, ?, 1, 1)", (project, assignment, first_team))
        old.execute(
            "INSERT INTO task (id, project_id, number, title, description, status, version) VALUES (?, ?, 1, 'Тесты', '', 'todo', 1)",
            (task, project),
        )
        old.execute(
            "INSERT INTO task_result_link (id, task_id, author_id, url, created_at) VALUES (?, ?, ?, ?, ?)",
            (link, task, student, "https://example.org/result", now),
        )
        old.execute("INSERT INTO invitation VALUES (?, ?, 'hash', ?, NULL)", (invite, first_team, now))

    app = create_app(f"sqlite:///{file}")
    for _ in range(2):
        with TestClient(app):
            with sqlite3.connect(file) as migrated:
                assert migrated.execute("PRAGMA user_version").fetchone() == (2,)
                assert migrated.execute("PRAGMA foreign_key_check").fetchall() == []
                assert migrated.execute("SELECT id, project_id FROM task").fetchall() == [(task, project)]
                assert migrated.execute("SELECT id, task_id FROM task_result_link").fetchall() == [(link, task)]
                assert migrated.execute("SELECT assignment_id, user_id, project_id FROM project_member").fetchall() == [
                    (assignment, student, project),
                ]
                assert migrated.execute("SELECT project_id FROM invitation WHERE id = ?", (invite,)).fetchone() == (project,)
