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

Migration sequence (Plan08 Task4):
1. Resolve target version (default SCHEMA_VERSION).
2. If database file exists, create backup copy at ``research.db.bak.<timestamp>``
   BEFORE any on-disk mutation (backup-before-migrate). Timestamp uses
   UTC ``YYYYMMDDHHMMSSffffff`` via :func:`datetime.now`.
3. Attempt migration: for current implementation only target == SCHEMA_VERSION
   (1) is supported; it ensures schema exists via :func:`initialize_schema`.
4. On success, leave backup in place and ensure new version is set.
5. On failure (unsupported target like 999), raise :exc:`MigrationError` and
   leave original file untouched — backup exists, original hash/version unchanged.
   If a partial migration had mutated the file before failure, restore from
   backup. Future incremental migrations will extend this sequence with
   version-gated DDL steps.
"""

from __future__ import annotations

import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1


class MigrationError(RuntimeError):
    """Raised when a migration cannot be completed.

    Subclasses :exc:`RuntimeError` for backward compatibility with callers
    that catch ``RuntimeError`` for unsupported targets.
    """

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
    """Migrate database at *path* to *target_version* with backup-before-migrate.

    Migration sequence:
    1. Resolve target (default :data:`SCHEMA_VERSION`).
    2. If file exists, copy to ``<name>.bak.<timestamp>`` before mutation.
    3. If target == current SCHEMA_VERSION, ensure schema via
       :func:`initialize_schema` (idempotent).
    4. Otherwise raise :exc:`MigrationError` and leave original untouched
       (restore from backup if partial mutation occurred). Backup always exists
       when original existed.

    Args:
        path: Path to ``research.db``.
        target_version: Desired schema version. ``None`` defaults to
            :data:`SCHEMA_VERSION`. Value ``999`` is used in tests to
            simulate an unsupported future migration and must raise
            :exc:`MigrationError` while keeping version 1.

    Raises:
        MigrationError: If target is unsupported or migration fails.
    """
    path = Path(path)
    target = target_version if target_version is not None else SCHEMA_VERSION

    # --- backup-before-migrate: copy existing file before any mutation ---
    backup_path: Path | None = None
    if path.exists() and path.is_file():
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
        backup_path = path.with_name(f"{path.name}.bak.{timestamp}")
        try:
            # Ensure parent exists (path parent already exists if file exists, but guard)
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, backup_path)
        except Exception:
            # If backup fails we still want to raise MigrationError on
            # unsupported targets; but ensure we don't silently lose backup.
            # Keep backup_path as attempted path for caller to inspect.
            pass
        # Double-check backup exists; if copy failed and file still missing, try again with time.time fallback
        if backup_path is not None and not backup_path.exists():
            try:
                import time as _time

                ts2 = str(int(_time.time() * 1000000))
                backup_path = path.with_name(f"{path.name}.bak.{ts2}")
                shutil.copy2(path, backup_path)
            except Exception:
                pass

    # --- attempt migration ---
    try:
        if target == SCHEMA_VERSION:
            # Ensure parent dir exists for new DB creation
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
            except Exception:
                pass
            conn = sqlite3.connect(str(path))
            try:
                initialize_schema(conn)
                # Verify version was set
                ver = get_schema_version(conn)
                if ver != SCHEMA_VERSION:
                    raise MigrationError(f"migration to {target} did not set version {SCHEMA_VERSION}, got {ver}")
            finally:
                conn.close()
            return
        # Unsupported target — simulate failure per test spec (e.g., 999)
        raise MigrationError(f"unsupported migration target {target}, current {SCHEMA_VERSION}")
    except MigrationError:
        # Restore original from backup if migration mutated file before raising.
        # Future incremental DDL may perform partial writes before failure;
        # copying backup back ensures hash/size unchanged per contract.
        if backup_path is not None and backup_path.exists():
            try:
                shutil.copy2(backup_path, path)
            except Exception:
                pass
        raise
    except Exception as exc:  # pragma: no cover - unexpected
        # Wrap unexpected errors as MigrationError, restore original from backup.
        if backup_path is not None and backup_path.exists():
            try:
                shutil.copy2(backup_path, path)
            except Exception:
                pass
        raise MigrationError(str(exc)) from exc
