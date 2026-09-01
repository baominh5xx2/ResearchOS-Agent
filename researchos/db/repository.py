"""Transactional append/query/rebuild API for ResearchOS.

Implements Plan 01 Task 2:
- append() uses one SQLite transaction: insert event, load ordered events for
  that project, reduce, replace projection.
- rebuild_projections() constructs temporary projections and swaps only after
  all reducers succeed (no partial swap on failure).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import List

from researchos.db.schema import initialize_schema
from researchos.domain.events import ActorRef, ResearchEvent, _deep_freeze
from researchos.domain.project import ProjectProjection, reduce_project


def _thaw(obj: object) -> object:
    """Convert frozen payload back to JSON-serializable plain types."""
    if isinstance(obj, MappingProxyType):
        return {k: _thaw(v) for k, v in obj.items()}  # type: ignore[attr-defined]
    if isinstance(obj, dict):
        return {k: _thaw(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_thaw(v) for v in obj]
    if isinstance(obj, frozenset):
        return [_thaw(v) for v in obj]
    return obj


def _event_to_row(event: ResearchEvent) -> tuple:
    plain_payload = _thaw(dict(event.payload))  # type: ignore[arg-type]
    return (
        event.event_id,
        event.project_id,
        event.event_type,
        json.dumps(plain_payload, ensure_ascii=False, sort_keys=True),
        event.actor.kind,
        event.actor.id,
        event.occurred_at.isoformat(),
        event.causation_id,
    )


def _row_to_event(row: sqlite3.Row) -> ResearchEvent:
    # row: sequence, event_id, project_id, event_type, payload_json, actor_kind, actor_id, occurred_at, causation_id
    event_id = row[1]
    project_id = row[2]
    event_type = row[3]
    payload_json = row[4]
    actor_kind = row[5]
    actor_id = row[6]
    occurred_at_str = row[7]
    causation_id = row[8]

    payload_dict = json.loads(payload_json)
    # Deep-freeze for immutability (nested dicts -> MappingProxyType, lists -> tuple)
    payload = _deep_freeze(payload_dict)  # type: ignore[assignment]
    assert isinstance(payload, MappingProxyType)
    actor = ActorRef(kind=actor_kind, id=actor_id)
    # Parse occurred_at
    try:
        occurred_at = datetime.fromisoformat(occurred_at_str)
        if occurred_at.tzinfo is None:
            occurred_at = occurred_at.replace(tzinfo=timezone.utc)
    except Exception:
        occurred_at = datetime.now(timezone.utc)

    return ResearchEvent(
        event_id=event_id,
        project_id=project_id,
        event_type=event_type,
        payload=payload,
        actor=actor,
        occurred_at=occurred_at,
        causation_id=causation_id,
    )


def _projection_to_json(proj: ProjectProjection) -> str:
    return json.dumps(
        {
            "project_id": proj.project_id,
            "status": proj.status,
            "research_question": proj.research_question,
            "primary_session_id": proj.primary_session_id,
            "revision": proj.revision,
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def _json_to_projection(state_json: str, revision: int) -> ProjectProjection:
    data = json.loads(state_json)
    return ProjectProjection(
        project_id=data["project_id"],
        status=data["status"],
        research_question=data["research_question"],
        primary_session_id=data["primary_session_id"],
        revision=revision,
    )


class ResearchRepository:
    """SQLite-backed research event store.

    Args:
        path: Path to .researchos/research.db (parent will be created on initialize).
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        # Ensure parent exists for initialize; for other ops, sqlite will create file if needed
        conn = sqlite3.connect(str(self.path), isolation_level=None, check_same_thread=False)
        # Use WAL for better concurrency; fallback silently if not supported
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
        except Exception:
            pass
        conn.row_factory = None  # we use tuple rows for sequence handling
        return conn

    def initialize(self) -> None:
        """Create DB file and tables. Idempotent."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = self._connect()
        try:
            initialize_schema(conn)
        finally:
            conn.close()

    def append(self, event: ResearchEvent) -> int:
        """Append event and update projection atomically. Returns sequence id.

        Raises sqlite3.IntegrityError on duplicate event_id.
        Uses single transaction per spec.
        """
        conn = self._connect()
        try:
            # Ensure schema exists (idempotent)
            initialize_schema(conn)
            # Use explicit transaction: BEGIN IMMEDIATE to lock
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur = conn.cursor()
                cur.execute(
                    """
                    INSERT INTO research_events
                    (event_id, project_id, event_type, payload_json, actor_kind, actor_id, occurred_at, causation_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    _event_to_row(event),
                )
                sequence = cur.lastrowid
                # Load ordered events for this project
                cur.execute(
                    "SELECT sequence, event_id, project_id, event_type, payload_json, actor_kind, actor_id, occurred_at, causation_id "
                    "FROM research_events WHERE project_id=? ORDER BY sequence ASC",
                    (event.project_id,),
                )
                rows = cur.fetchall()
                events = [_row_to_event(r) for r in rows]
                # Reduce — this will validate (e.g., first event must be created)
                # If reduce fails, we rollback entire transaction (event not persisted)
                projection = reduce_project(events)
                # Upsert projection for this project only
                cur.execute(
                    "INSERT OR REPLACE INTO project_projection(project_id, revision, state_json) VALUES (?, ?, ?)",
                    (projection.project_id, projection.revision, _projection_to_json(projection)),
                )
                conn.execute("COMMIT")
                return int(sequence) if sequence is not None else -1
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
        finally:
            conn.close()

    def events(self, project_id: str) -> List[ResearchEvent]:
        """Return ordered events for project_id."""
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT sequence, event_id, project_id, event_type, payload_json, actor_kind, actor_id, occurred_at, causation_id "
                "FROM research_events WHERE project_id=? ORDER BY sequence ASC",
                (project_id,),
            )
            rows = cur.fetchall()
            return [_row_to_event(r) for r in rows]
        finally:
            conn.close()

    def project_view(self, project_id: str) -> ProjectProjection:
        """Return materialized projection for project_id.

        Raises ValueError if not found.
        """
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT revision, state_json FROM project_projection WHERE project_id=?",
                (project_id,),
            )
            row = cur.fetchone()
            if row is None:
                raise ValueError(f"project not found: {project_id}")
            revision, state_json = row
            return _json_to_projection(state_json, revision)
        finally:
            conn.close()

    def rebuild_projections(self) -> None:
        """Rebuild all projections from event log.

        Constructs temporary projections in memory and swaps only after all
        reducers succeed. No partial update on failure.
        """
        conn = self._connect()
        try:
            initialize_schema(conn)
            cur = conn.cursor()
            # Load all events ordered by sequence
            cur.execute(
                "SELECT sequence, event_id, project_id, event_type, payload_json, actor_kind, actor_id, occurred_at, causation_id "
                "FROM research_events ORDER BY sequence ASC"
            )
            rows = cur.fetchall()
            # Group by project_id preserving order
            grouped: dict[str, list] = {}
            for r in rows:
                proj_id = r[2]
                grouped.setdefault(proj_id, []).append(_row_to_event(r))

            # Build temporary projections — if any reducer fails, we abort before swap
            temp_projections: dict[str, tuple[int, str]] = {}
            for proj_id, ev_list in grouped.items():
                proj = reduce_project(ev_list)
                temp_projections[proj_id] = (proj.revision, _projection_to_json(proj))

            # All reducers succeeded — now swap in transaction
            conn.execute("BEGIN IMMEDIATE")
            try:
                cur.execute("DELETE FROM project_projection")
                for proj_id, (rev, state_json) in temp_projections.items():
                    cur.execute(
                        "INSERT INTO project_projection(project_id, revision, state_json) VALUES (?, ?, ?)",
                        (proj_id, rev, state_json),
                    )
                conn.execute("COMMIT")
            except Exception:
                try:
                    conn.execute("ROLLBACK")
                except Exception:
                    pass
                raise
        finally:
            conn.close()
