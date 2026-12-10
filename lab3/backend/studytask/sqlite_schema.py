from pathlib import Path

from studytask.db import Base

SCHEMA_VERSION = 2


def prepare_sqlite(engine):
    """Update an unversioned Lab 3 database or initialize a fresh SQLite database."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys = OFF")
        try:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            version = conn.exec_driver_sql("PRAGMA user_version").scalar_one()
            if version > SCHEMA_VERSION:
                raise RuntimeError("Эта база создана более новой версией StudyTask")
            legacy = version < SCHEMA_VERSION and conn.exec_driver_sql(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'team'"
            ).scalar()
            if legacy:
                conn.exec_driver_sql("""
                    CREATE TABLE team_new (
                        id CHAR(32) PRIMARY KEY NOT NULL,
                        course_id CHAR(32) NOT NULL REFERENCES course (id),
                        moodle_group_id BIGINT,
                        name VARCHAR(255) NOT NULL,
                        coordinator_id CHAR(32) REFERENCES app_user (id),
                        UNIQUE (course_id, moodle_group_id)
                    )
                """)
                conn.exec_driver_sql("""
                    INSERT INTO team_new (id, course_id, moodle_group_id, name, coordinator_id)
                    SELECT id, course_id, moodle_group_id, name, coordinator_id FROM team
                """)
                conn.exec_driver_sql("DROP TABLE team")
                conn.exec_driver_sql("ALTER TABLE team_new RENAME TO team")
                conn.exec_driver_sql("CREATE INDEX ix_team_course_id ON team (course_id)")
                conn.exec_driver_sql("ALTER TABLE invitation ADD COLUMN project_id CHAR(32) REFERENCES project (id)")
                conn.exec_driver_sql("CREATE UNIQUE INDEX uq_project_assignment_key ON project (assignment_id, id)")
            Base.metadata.create_all(conn)
            if legacy:
                migration = Path(__file__).resolve().parents[1] / "migrations" / "002_project_membership.sql"
                backfill = migration.read_text().split("-- Backfill confirmed access", 1)[1]
                for statement in backfill.split("\n", 1)[1].split(";"):
                    if statement.strip():
                        conn.exec_driver_sql(statement)
                if conn.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
                    raise RuntimeError("После миграции нарушены связи базы StudyTask")
            conn.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.exec_driver_sql("COMMIT")
        except Exception:
            conn.exec_driver_sql("ROLLBACK")
            raise
        finally:
            conn.exec_driver_sql("PRAGMA foreign_keys = ON")
