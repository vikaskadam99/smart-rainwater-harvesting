"""
database/db.py
--------------
SQLite connection helper and parameterized query utilities for project & auth persistence.
"""

import os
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


@contextmanager
def get_db_connection():
    """Context manager for safe SQLite connections with row_factory and foreign keys."""
    target_path = _active_db_path()
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    conn = sqlite3.connect(target_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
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
    with get_db_connection() as conn:
        conn.executescript(schema_sql)
        # Safe non-destructive migration for existing projects/rainfall_datasets/email_logs tables
        for tbl in ("projects", "rainfall_datasets"):
            cols = [r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
            if "user_id" not in cols:
                conn.execute(f"ALTER TABLE {tbl} ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;")
        el_cols = [r["name"] for r in conn.execute("PRAGMA table_info(email_logs)").fetchall()]
        if "delivery_status" not in el_cols:
            conn.execute("ALTER TABLE email_logs ADD COLUMN delivery_status TEXT NOT NULL DEFAULT 'pending';")


if __name__ == "__main__":
    init_project_tables()
    print(f"SQLite auth & project tables initialized at: {DB_PATH}")
