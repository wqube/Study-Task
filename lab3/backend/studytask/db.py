import os
from pathlib import Path

from fastapi import Request
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


def session_factory(url):
    options = {}
    if url.startswith("sqlite"):
        options["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **options)
    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, record):
            connection.execute("PRAGMA foreign_keys = ON")
    return sessionmaker(engine, expire_on_commit=False)


def default_db_url():
    default_path = Path(__file__).resolve().parents[1] / "studytask.sqlite3"
    return os.environ.get("STUDYTASK_DATABASE_URL", f"sqlite:///{default_path}")


def get_db(request: Request):
    with request.app.state.db_factory() as session:
        yield session
