import argparse
from urllib.parse import urlsplit

from sqlalchemy import select

from studytask.db import default_db_url, session_factory
from studytask.models import AdminGrant, Connection, Course, User


def https_url(value: str) -> str:
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.fragment:
        raise argparse.ArgumentTypeError("Ожидается HTTPS-адрес без учётных данных и фрагмента")
    return value


def main():
    parser = argparse.ArgumentParser(description="Зарегистрировать платформу Moodle и сопоставить учебный курс.")
    for argument in ("base-url", "issuer", "auth-url", "jwks-url"):
        parser.add_argument(f"--{argument}", required=True, type=https_url)
    parser.add_argument("--client-id", required=True)
    parser.add_argument("--deployment-id", required=True)
    parser.add_argument("--moodle-course-id", required=True, type=int)
    parser.add_argument("--lti-context-id", required=True)
    parser.add_argument("--course-title", required=True)
    parser.add_argument("--token-env", default="STUDYTASK_MOODLE_TOKEN")
    parser.add_argument("--admin-sub", help="Подтверждённый Moodle subject администратора вуза")
    args = parser.parse_args()
    if args.moodle_course_id < 1:
        parser.error("ID курса Moodle должен быть положительным")

    factory = session_factory(default_db_url())
    with factory.begin() as db:
        connection = db.scalar(select(Connection).where(
            Connection.issuer == args.issuer,
            Connection.client_id == args.client_id,
            Connection.deployment_id == args.deployment_id,
        ))
        if connection is None:
            connection = Connection(
                issuer=args.issuer, client_id=args.client_id, deployment_id=args.deployment_id,
                base_url=args.base_url.rstrip("/"), auth_url=args.auth_url, jwks_url=args.jwks_url,
                ws_token_secret_ref=args.token_env,
            )
            db.add(connection)
            db.flush()
        course = db.scalar(select(Course).where(
            Course.connection_id == connection.id, Course.moodle_course_id == args.moodle_course_id,
        ))
        if course is None:
            db.add(Course(
                connection_id=connection.id, moodle_course_id=args.moodle_course_id,
                lti_context_id=args.lti_context_id, title=args.course_title,
            ))
        elif course.lti_context_id != args.lti_context_id:
            parser.error("Курс уже сопоставлен с другим контекстом LTI")

        if args.admin_sub:
            admin = db.scalar(select(User).where(User.connection_id == connection.id, User.subject == args.admin_sub))
            if admin is None:
                admin = User(connection_id=connection.id, subject=args.admin_sub, full_name="Администратор Moodle")
                db.add(admin)
                db.flush()
            if db.get(AdminGrant, (connection.id, admin.id)) is None:
                db.add(AdminGrant(connection_id=connection.id, user_id=admin.id))
    print(f"Moodle {connection.id}, курс {args.moodle_course_id} сопоставлен")


if __name__ == "__main__":
    main()
