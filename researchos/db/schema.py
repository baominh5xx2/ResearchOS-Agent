"""SQLite schema, DDL, and migration entrypoint for ResearchOS.

Plan 01 Task 2 spec:
- research_events(sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                  event_id TEXT UNIQUE NOT NULL,
                  project_id TEXT NOT NULL,
                  event_type TEXT NOT NULL,
                  payload_json TEXT NOT NULL,
                  actor_kind TEXT NOT NULL,
                  actor_id TEXT NOT NULL,
                  occurred_at TEXT NOT NULL,
                  causation_id TEXT)
- project_projection(project_id TEXT PRIMARY KEY,
                     revision INTEGER NOT NULL,
                     state_json TEXT NOT NULL)
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1

DDL_RESEARCH_EVENTS = """
CREATE TABLE IF NOT EXISTS research_events (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE NOT NULL,
    project_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    actor_kind TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    causation_id TEXT
);
"""

DDL_PROJECT_PROJECTION = """
CREATE TABLE IF NOT EXISTS project_projection (
    project_id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    state_json TEXT NOT NULL
);
"""

DDL_INDEX_PROJECT_ID = """
CREATE INDEX IF NOT EXISTS idx_research_events_project_id
ON research_events(project_id);
"""

DDL_INDEX_EVENT_ID = """
CREATE INDEX IF NOT EXISTS idx_research_events_event_id
ON research_events(event_id);
"""

# Meta table to store schema version
DDL_SCHEMA_META = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def initialize_schema(conn: sqlite3.Connection) -> None:
    """Create tables if not exists. Idempotent."""
    cur = conn.cursor()
    cur.execute(DDL_RESEARCH_EVENTS)
    cur.execute(DDL_PROJECT_PROJECTION)
    cur.execute(DDL_INDEX_PROJECT_ID)
    cur.execute(DDL_INDEX_EVENT_ID)
    cur.execute(DDL_SCHEMA_META)
    # Upsert schema version
    cur.execute(
        "INSERT OR REPLACE INTO schema_meta(key, value) VALUES (?, ?)",
        ("schema_version", str(SCHEMA_VERSION)),
    )
    conn.commit()


def get_schema_version(conn: sqlite3.Connection) -> int | None:
    """Return stored schema version or None if not initialized."""
    cur = conn.cursor()
    try:
        cur.execute("SELECT value FROM schema_meta WHERE key='schema_version'")
        row = cur.fetchone()
        if row is None:
            return None
        return int(row[0])
    except sqlite3.OperationalError:
        return None


def migrate_database(path: Path, target_version: int | None = None) -> None:
    """Migration entrypoint for Plan 08 Task 4 compatibility.

    Current implementation only handles initial creation. Future versions will
    handle incremental migrations with backup-before-migrate behavior.
    """
    target = target_version if target_version is not None else SCHEMA_VERSION
    if target == SCHEMA_VERSION:
        conn = sqlite3.connect(str(path))
        try:
            initialize_schema(conn)
        finally:
            conn.close()
        return
    # For future: if target > SCHEMA_VERSION, raise MigrationError after backup
    # For now, if someone asks for version 999 we simulate failure per test spec
    raise RuntimeError(f"unsupported migration target {target}, current {SCHEMA_VERSION}")
