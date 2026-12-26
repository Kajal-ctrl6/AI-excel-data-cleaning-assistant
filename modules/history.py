"""Cleaning history and saved templates in a local SQLite database.

Privacy: only metadata is stored (file name, sheet, row counts, scores,
number of steps). Uploaded data is never written to the database. Templates
are stored as JSON and can contain category values used in mappings (for
example department names), which is what makes them reusable.

SQLite needs no server and works out of the box. To move to PostgreSQL later,
keep these function signatures and swap the connection (for example with
SQLAlchemy); nothing else in the app talks to the database directly.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pandas as pd

from config import settings
from modules.templates import CleaningTemplate, from_json, to_json

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    file_name TEXT NOT NULL,
    sheet_name TEXT,
    mode TEXT NOT NULL,              -- 'interactive' or 'batch'
    template_name TEXT,
    rows_before INTEGER, rows_after INTEGER,
    issues_detected INTEGER, issues_remaining INTEGER,
    steps_applied INTEGER,
    score_before REAL, score_after REAL
);
CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    body TEXT NOT NULL
);
"""


def _connect(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or settings.HISTORY_DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(_SCHEMA)
    return conn


def record_run(*, file_name: str, sheet_name: str | None, mode: str, rows_before: int, rows_after: int,
               issues_detected: int, issues_remaining: int, steps_applied: int, score_before: float,
               score_after: float, template_name: str | None = None, path: Path | None = None) -> int | None:
    if not settings.HISTORY_ENABLED:
        return None
    with closing(_connect(path)) as conn, conn:
        cur = conn.execute(
            "INSERT INTO runs (created_at, file_name, sheet_name, mode, template_name, rows_before, rows_after, "
            "issues_detected, issues_remaining, steps_applied, score_before, score_after) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (datetime.now().isoformat(timespec="seconds"), file_name, sheet_name, mode, template_name, rows_before,
             rows_after, issues_detected, issues_remaining, steps_applied, score_before, score_after),
        )
        return cur.lastrowid


def list_runs(limit: int = 20, path: Path | None = None) -> pd.DataFrame:
    with closing(_connect(path)) as conn:
        return pd.read_sql_query(
            "SELECT created_at AS 'When', file_name AS 'File', sheet_name AS 'Sheet', mode AS 'Mode', "
            "template_name AS 'Template', rows_before AS 'Rows before', rows_after AS 'Rows after', "
            "steps_applied AS 'Steps', issues_detected AS 'Issues found', issues_remaining AS 'Issues left', "
            "score_before AS 'Score before', score_after AS 'Score after' FROM runs ORDER BY id DESC LIMIT ?",
            conn, params=(limit,))


def clear_runs(path: Path | None = None) -> None:
    with closing(_connect(path)) as conn, conn:
        conn.execute("DELETE FROM runs")


def save_template(template: CleaningTemplate, overwrite: bool = False, path: Path | None = None) -> None:
    with closing(_connect(path)) as conn, conn:
        if overwrite:
            conn.execute("DELETE FROM templates WHERE name = ?", (template.name,))
        try:
            conn.execute("INSERT INTO templates (name, created_at, body) VALUES (?, ?, ?)",
                         (template.name, template.created_at, to_json(template)))
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"A template called '{template.name}' already exists.") from exc


def list_templates(path: Path | None = None) -> list[CleaningTemplate]:
    with closing(_connect(path)) as conn:
        rows = conn.execute("SELECT body FROM templates ORDER BY created_at DESC").fetchall()
    return [from_json(body) for (body,) in rows]


def delete_template(name: str, path: Path | None = None) -> None:
    with closing(_connect(path)) as conn, conn:
        conn.execute("DELETE FROM templates WHERE name = ?", (name,))
