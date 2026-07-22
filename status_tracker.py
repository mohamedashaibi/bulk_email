"""
Thread-safe SQLite status store.
Multiple consumer processes can write concurrently — WAL mode + per-write
transactions keep lock contention near zero.
"""

import sqlite3
import threading
from contextlib import contextmanager
from config import Config

cfg = Config()

_local = threading.local()


@contextmanager
def _conn():
    """Return a thread-local SQLite connection."""
    if not getattr(_local, "db", None):
        _local.db = sqlite3.connect(cfg.STATUS_DB, timeout=30, check_same_thread=False)
        _local.db.execute("PRAGMA journal_mode=WAL")
        _local.db.execute("PRAGMA synchronous=NORMAL")
    yield _local.db


def init_db() -> None:
    with _conn() as db:
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS email_status (
                row_index   INTEGER PRIMARY KEY,
                email       TEXT    NOT NULL,
                name        TEXT    NOT NULL,
                status      TEXT    NOT NULL DEFAULT 'PENDING',
                attempts    INTEGER NOT NULL DEFAULT 0,
                error       TEXT
            )
            """
        )
        db.commit()


def upsert_pending(row_index: int, email: str, name: str) -> None:
    """Insert a PENDING row; ignore if already present (resume support)."""
    with _conn() as db:
        db.execute(
            """
            INSERT OR IGNORE INTO email_status (row_index, email, name, status)
            VALUES (?, ?, ?, 'PENDING')
            """,
            (row_index, email, name),
        )
        db.commit()


def mark_success(row_index: int, attempts: int) -> None:
    with _conn() as db:
        db.execute(
            "UPDATE email_status SET status='SUCCESS', attempts=?, error=NULL WHERE row_index=?",
            (attempts, row_index),
        )
        db.commit()


def mark_failed(row_index: int, attempts: int, error: str) -> None:
    with _conn() as db:
        db.execute(
            "UPDATE email_status SET status='FAILED', attempts=?, error=? WHERE row_index=?",
            (attempts, error[:512], row_index),
        )
        db.commit()


def get_all_statuses() -> list[dict]:
    with _conn() as db:
        cur = db.execute(
            "SELECT row_index, email, name, status, attempts, error FROM email_status ORDER BY row_index"
        )
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def count_by_status() -> dict[str, int]:
    with _conn() as db:
        cur = db.execute(
            "SELECT status, COUNT(*) FROM email_status GROUP BY status"
        )
        return dict(cur.fetchall())
