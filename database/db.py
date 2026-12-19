"""
database/db.py
--------------
Dual PostgreSQL (psycopg2) and SQLite (sqlite3) connection helper and
parameterized query utilities for project & auth persistence.
Uses PostgreSQL on Render when DATABASE_URL is set, falling back to SQLite locally.
"""

import os
import re
import sqlite3
from contextlib import contextmanager
from flask import current_app, has_app_context
from config import Config

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = Config._abs_db_path
SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


def _active_db_path() -> str:
    if has_app_context() and current_app.config.get("TEST_DB_PATH"):
        return current_app.config["TEST_DB_PATH"]
    return DB_PATH


def _get_postgres_url() -> str:
    """Return normalized PostgreSQL URL if DATABASE_URL is configured and not in TEST_DB_PATH mode."""
    if has_app_context() and current_app.config.get("TEST_DB_PATH"):
        return ""
    raw = os.environ.get("DATABASE_URL", "").strip()
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://"):]
    return raw


def _translate_placeholders(sql: str) -> str:
    """Replace SQLite `?` placeholders with PostgreSQL `%s` outside single-quoted literals."""
    out = []
    in_quote = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_quote and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == "?" and not in_quote:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class _PgCursorWrapper:
    """Cursor wrapper providing sqlite3-compatible lastrowid, fetchone, and fetchall."""

    def __init__(self, cur):
        self._cur = cur
        self.lastrowid = None

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    @property
    def rowcount(self):
        return self._cur.rowcount


class _PgConnWrapper:
    """Connection wrapper providing sqlite3-compatible .execute() and .executescript()."""

    def __init__(self, pg_conn):
        self._conn = pg_conn

    def execute(self, sql: str, params=None):
        import psycopg2.extras

        cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        pg_sql = _translate_placeholders(sql).strip()
        is_insert = pg_sql.upper().startswith("INSERT") and "RETURNING" not in pg_sql.upper()
        if is_insert:
            pg_sql = pg_sql.rstrip(";") + " RETURNING id"

        cur.execute(pg_sql, params or ())
        wrapper = _PgCursorWrapper(cur)
        if is_insert:
            row = cur.fetchone()
            wrapper.lastrowid = row["id"] if row and "id" in row else None
        return wrapper

    def executescript(self, script_sql: str):
        cur = self._conn.cursor()
        for stmt in script_sql.split(";"):
            cleaned = stmt.strip()
            if cleaned:
                cur.execute(cleaned)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


@contextmanager
def get_db_connection():
    """Context manager for PostgreSQL (when DATABASE_URL is set) or SQLite (local/test)."""
    pg_url = _get_postgres_url()
    if pg_url:
        import psycopg2

        conn = _PgConnWrapper(psycopg2.connect(pg_url))
    else:
        target_path = _active_db_path()
        os.makedirs(os.path.dirname(target_path), exist_ok=True)
        raw_conn = sqlite3.connect(target_path)
        raw_conn.row_factory = sqlite3.Row
        raw_conn.execute("PRAGMA foreign_keys = ON;")
        conn = raw_conn

    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_project_tables():
    """Initialize all auth, profile, building, and project tables from schema.sql."""
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        schema_sql = f.read()

    pg_url = _get_postgres_url()
    if pg_url:
        pg_schema = re.sub(
            r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT",
            "SERIAL PRIMARY KEY",
            schema_sql,
            flags=re.IGNORECASE,
        )
        with get_db_connection() as conn:
            conn.executescript(pg_schema)
            for tbl in ("projects", "rainfall_datasets"):
                cols = [
                    r["column_name"]
                    for r in conn.execute(
                        "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
                        (tbl,),
                    ).fetchall()
                ]
                if "user_id" not in cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;")
            el_cols = [
                r["column_name"]
                for r in conn.execute(
                    "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
                    ("email_logs",),
                ).fetchall()
            ]
            if "delivery_status" not in el_cols:
                conn.execute("ALTER TABLE email_logs ADD COLUMN delivery_status TEXT NOT NULL DEFAULT 'pending';")
    else:
        with get_db_connection() as conn:
            conn.executescript(schema_sql)
            for tbl in ("projects", "rainfall_datasets"):
                cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
                if "user_id" not in cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;")
            el_cols = [r["name"] for r in conn.execute("PRAGMA table_info(email_logs)").fetchall()]
            if "delivery_status" not in el_cols:
                conn.execute("ALTER TABLE email_logs ADD COLUMN delivery_status TEXT NOT NULL DEFAULT 'pending';")


if __name__ == "__main__":
    init_project_tables()
    print(f"Auth & project tables initialized ({'PostgreSQL' if _get_postgres_url() else DB_PATH})")
