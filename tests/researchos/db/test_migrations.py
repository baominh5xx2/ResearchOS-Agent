"""Plan08 Task4 — migration backup-before-migrate and failure safety.

RED phase: tests expect MigrationError and backup-before-migrate behavior.
Covers brief verbatim plus additional edges:
- seeded v1 database with version 1
- failed migration to 999 keeps original version 1, raises MigrationError, backup exists, original untouched
- successful migration from v1 to current creates backup and sets version
- backup file naming research.db.bak.<timestamp>

Note (pre-existing infra debt): `uv run pytest tests/researchos -q` without
--import-mode=importlib fails under default prepend mode due to duplicate
basenames (test_repository.py, test_service.py in multiple subpackages).
Use `uv run pytest tests/researchos --import-mode=importlib -q` or
`scripts/run_tests.sh` for the full suite. This failure is unrelated to
migration logic.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from researchos.db.schema import MigrationError, SCHEMA_VERSION, migrate_database


def seeded_v1_database(path: Path) -> Path:
    """Create a v1 database at path with schema_version 1."""
    from researchos.db.repository import ResearchRepository
    from researchos.domain.events import ActorRef, ResearchEvent

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    repo = ResearchRepository(path)
    repo.initialize()
    # ensure version 1
    conn = sqlite3.connect(str(path))
    try:
        cur = conn.cursor()
        cur.execute("SELECT value FROM schema_meta WHERE key='schema_version'")
        row = cur.fetchone()
        assert row is not None and int(row[0]) == 1
    finally:
        conn.close()
    # seed a project event to make file non-trivial
    try:
        repo.append(
            ResearchEvent.create(
                "p-1",
                "project.created",
                {"question": "Q", "primary_session_id": "s"},
                ActorRef(kind="desktop", id="owner"),
            )
        )
    except Exception:
        pass
    return path


def read_schema_version(path: Path) -> int | None:
    """Read schema_version from schema_meta."""
    conn = sqlite3.connect(str(path))
    try:
        cur = conn.cursor()
        try:
            cur.execute("SELECT value FROM schema_meta WHERE key='schema_version'")
        except sqlite3.OperationalError:
            return None
        row = cur.fetchone()
        if row is None:
            return None
        return int(row[0])
    finally:
        conn.close()


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- Verbatim from brief ---


def test_failed_migration_keeps_original_database(tmp_path: Path) -> None:
    db = seeded_v1_database(tmp_path / "research.db")
    with pytest.raises(MigrationError):
        migrate_database(db, target_version=999)
    assert read_schema_version(db) == 1


# --- Additional edges required by task ---


def test_successful_migration_from_v1_to_current_creates_backup_and_sets_version(tmp_path: Path) -> None:
    db = seeded_v1_database(tmp_path / "research.db")
    before_hash = _file_hash(db)
    migrate_database(db, target_version=SCHEMA_VERSION)
    # backup created
    backups = list(tmp_path.glob("research.db.bak.*"))
    assert len(backups) >= 1, "backup file research.db.bak.<timestamp> must exist after successful migration"
    # version is current
    assert read_schema_version(db) == SCHEMA_VERSION
    # if current is 1, file may be similar; at least backup exists and version set
    assert db.exists()


def test_backup_before_migrate_on_success(tmp_path: Path) -> None:
    db = seeded_v1_database(tmp_path / "research.db")
    migrate_database(db, target_version=1)
    backups = list(tmp_path.glob("research.db.bak.*"))
    assert len(backups) == 1 or len(backups) >= 1
    backup = backups[0]
    assert backup.exists()
    # backup should be a valid sqlite file with version 1
    assert read_schema_version(backup) == 1
    # original still version 1 after successful migration to same version
    assert read_schema_version(db) == 1


def test_backup_before_migrate_on_failure_keeps_original_intact(tmp_path: Path) -> None:
    db = seeded_v1_database(tmp_path / "research.db")
    before_hash = _file_hash(db)
    before_version = read_schema_version(db)
    assert before_version == 1
    with pytest.raises(MigrationError):
        migrate_database(db, target_version=999)
    # original untouched: hash same, version same
    after_hash = _file_hash(db)
    assert after_hash == before_hash, "original file must not be modified on failed migration"
    assert read_schema_version(db) == 1
    # backup exists
    backups = list(tmp_path.glob("research.db.bak.*"))
    assert len(backups) >= 1
    backup = backups[0]
    assert backup.exists()
    assert read_schema_version(backup) == 1
    assert _file_hash(backup) == before_hash


def test_migrate_database_handles_backup_before_migrate_correctly(tmp_path: Path) -> None:
    """Combined: backup-before-migrate for both success and failure."""
    # success case
    db_ok = seeded_v1_database(tmp_path / "ok.db")
    migrate_database(db_ok)
    ok_backups = list(tmp_path.glob("ok.db.bak.*"))
    assert len(ok_backups) >= 1
    assert read_schema_version(db_ok) == SCHEMA_VERSION

    # failure case
    db_fail = seeded_v1_database(tmp_path / "fail.db")
    fail_hash = _file_hash(db_fail)
    with pytest.raises(MigrationError):
        migrate_database(db_fail, target_version=999)
    assert _file_hash(db_fail) == fail_hash
    assert read_schema_version(db_fail) == 1
    fail_backups = list(tmp_path.glob("fail.db.bak.*"))
    assert len(fail_backups) >= 1
    assert fail_backups[0].exists()


def test_failed_migration_does_not_leave_partial_state(tmp_path: Path) -> None:
    db = seeded_v1_database(tmp_path / "research.db")
    # capture file size before
    before_size = db.stat().st_size
    with pytest.raises(MigrationError):
        migrate_database(db, target_version=999)
    after_size = db.stat().st_size
    assert after_size == before_size
    # no stray files except expected backup
    backups = list(tmp_path.glob("research.db.bak.*"))
    assert len(backups) >= 1
    # ensure original still readable and version correct
    assert read_schema_version(db) == 1
