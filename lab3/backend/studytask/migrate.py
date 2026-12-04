import hashlib
from pathlib import Path

import psycopg

from studytask.db import default_db_url

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION_LOCK = 96127844


def apply_migrations(database_url: str) -> None:
    dsn = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    if not dsn.startswith(("postgresql://", "postgres://")):
        raise ValueError("SQL-миграции предназначены для PostgreSQL")
    with psycopg.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS schema_migration (
                version TEXT PRIMARY KEY,
                sha256 CHAR(64) NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        cursor.execute("SELECT version, sha256 FROM schema_migration")
        applied = dict(cursor.fetchall())
        for migration in sorted(MIGRATIONS.glob("[0-9]*.sql")):
            version = migration.name
            raw = migration.read_bytes()
            checksum = hashlib.sha256(raw).hexdigest()
            if version in applied:
                if applied[version] != checksum:
                    raise RuntimeError(f"Применённая миграция изменена: {version}")
                continue
            cursor.execute(raw.decode())
            cursor.execute(
                "INSERT INTO schema_migration (version, sha256) VALUES (%s, %s)",
                (version, checksum),
            )
            print(f"Применена миграция {version}")


if __name__ == "__main__":
    apply_migrations(default_db_url())
