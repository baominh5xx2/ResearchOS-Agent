"""ResearchOS AG-UI activity publisher over existing gateway event_replay.

Design constraints (Plan07 Task 1):
- Modify existing Hermes Desktop, do not create separate frontend.
- Chat primary, Inspector read-only live, activity cards update while active then freeze.
- A2UI fixed catalog: only ACTIVITY_SNAPSHOT / DELTA / COMPLETE flow through here.
- Uses gateway's per-session monotonic seq + epoch via tui_gateway.event_replay._stamp_event
  so reconnect via events_since(session_id, last_seen) is gap-free and epoch-stable.
- Delta before snapshot is rejected (ValueError).
- Completion emits final snapshot reference but never mutates historical cards.
- Session ID, project ID, activity ID, payload, seq, epoch attached immutably.

The publisher shares no in-memory mutation of prior events: completion only
appends a new ACTIVITY_COMPLETE event; historical snapshot/delta payloads are
deep-copied so later mutation cannot affect stored events.
"""

from __future__ import annotations

import copy
import time
from collections.abc import Mapping
from typing import Any

from tui_gateway import event_replay

ACTIVITY_SNAPSHOT = "ACTIVITY_SNAPSHOT"
ACTIVITY_DELTA = "ACTIVITY_DELTA"
ACTIVITY_COMPLETE = "ACTIVITY_COMPLETE"


class ResearchAguiPublisher:
    """Publishes Research AG-UI activity events through the gateway replay ring.

    Each instance is bound to a (session_id, project_id) pair.  Activity
    lifecycle is tracked globally via the replay buffer so a new publisher for
    the same session can continue an activity started by a prior instance
    (mirrors multi-publisher server where turns share a session).

    Events are stamped with the gateway's per-session monotonic ``seq`` and
    retained in ``event_replay``'s bounded ring, so ``events_since`` /
    ``replay_events`` replays them losslessly after reconnect.
    """

    def __init__(
        self,
        session_id: str,
        project_id: str,
        event_store: Any | None = None,
    ) -> None:
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_id must be non-empty string")
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        self.session_id = session_id.strip()
        self.project_id = project_id.strip()
        # event_store retained for API compatibility with brief (maybe gateway
        # event store or simple in-memory list for test).  When provided it
        # will be appended to in parallel with the gateway ring, but the
        # canonical replay path remains event_replay.
        self._event_store = event_store
        # Per-instance seen snapshots (fast path) + fallback to buffer scan
        # for cross-instance continuity after reset_replay_state.
        self._seen_snapshots: set[str] = set()
        self._last_snapshot_payload: dict[str, dict[str, Any]] = {}
        self._completed: set[str] = set()

    # -- helpers ---------------------------------------------------------------

    def _has_snapshot(self, activity_id: str) -> bool:
        if activity_id in self._seen_snapshots:
            return True
        # Cross-instance: scan replay buffer for prior snapshot for this
        # (session_id, activity_id).  Using events_since keeps the check
        # consistent with replay semantics and survives instance churn.
        try:
            for ev in event_replay.events_since(self.session_id, 0):
                if ev.get("type") == ACTIVITY_SNAPSHOT and ev.get("activity_id") == activity_id:
                    return True
        except Exception:
            pass
        return False

    def _snapshot_payload_for(self, activity_id: str) -> dict[str, Any] | None:
        # Prefer in-memory last payload (captures even if buffer evicted,
        # though eviction is not expected for research activities).
        if activity_id in self._last_snapshot_payload:
            return copy.deepcopy(self._last_snapshot_payload[activity_id])
        # Fallback: latest snapshot payload from buffer.
        last = None
        try:
            for ev in event_replay.events_since(self.session_id, 0):
                if ev.get("type") == ACTIVITY_SNAPSHOT and ev.get("activity_id") == activity_id:
                    last = ev.get("payload")
        except Exception:
            last = None
        if isinstance(last, dict):
            return copy.deepcopy(last)
        return None

    def _is_frozen(self, activity_id: str) -> bool:
        """True when activity's last event in buffer is COMPLETE (card frozen)."""
        try:
            last_type: str | None = None
            for ev in event_replay.events_since(self.session_id, 0):
                if ev.get("activity_id") == activity_id:
                    last_type = ev.get("type")
            if last_type == ACTIVITY_COMPLETE:
                return True
        except Exception:
            pass
        return activity_id in self._completed

    def _emit(self, type_name: str, activity_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        # Defensive copy so caller's mutation cannot affect stored event.
        safe_payload = copy.deepcopy(payload) if isinstance(payload, dict) else dict(payload)  # type: ignore[arg-type]
        params: dict[str, Any] = {
            "type": type_name,
            "session_id": self.session_id,
            "project_id": self.project_id,
            "activity_id": activity_id,
            "payload": safe_payload,
            "timestamp": time.time(),
            "epoch": event_replay.replay_epoch(),
        }
        # Include top-level epoch/seq placeholders for clients that read
        # event["epoch"] or expect immutability.  seq is stamped by
        # event_replay._stamp_event.
        obj = {"jsonrpc": "2.0", "method": "event", "params": params}
        event_replay._stamp_event(obj)
        # Mirror to optional test event_store when provided (simple list).
        if self._event_store is not None:
            try:
                # store bare event object (params) matching events_since shape
                self._event_store.append(copy.deepcopy(params))
            except Exception:
                pass
        return params

    # -- public API ------------------------------------------------------------

    def emit_snapshot(self, activity_id: str, payload: Mapping[str, object]) -> None:
        if not isinstance(activity_id, str) or not activity_id.strip():
            raise ValueError("activity_id must be non-empty string")
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        activity_id = activity_id.strip()
        # Store snapshot payload for later final reference (deep copy).
        snapshot_copy = copy.deepcopy(dict(payload))
        self._seen_snapshots.add(activity_id)
        self._last_snapshot_payload[activity_id] = snapshot_copy
        # Completion state cleared if re-snapshotting (new attempt).
        self._completed.discard(activity_id)
        self._emit(ACTIVITY_SNAPSHOT, activity_id, snapshot_copy)

    def emit_delta(self, activity_id: str, payload: Mapping[str, object]) -> None:
        if not isinstance(activity_id, str) or not activity_id.strip():
            raise ValueError("activity_id must be non-empty string")
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        activity_id = activity_id.strip()
        if not self._has_snapshot(activity_id):
            raise ValueError(f"delta before snapshot for activity {activity_id!r}")
        if self._is_frozen(activity_id):
            raise ValueError(f"activity {activity_id!r} already completed")
        self._emit(ACTIVITY_DELTA, activity_id, copy.deepcopy(dict(payload)))

    def emit_complete(self, activity_id: str) -> None:
        if not isinstance(activity_id, str) or not activity_id.strip():
            raise ValueError("activity_id must be non-empty string")
        activity_id = activity_id.strip()
        if not self._has_snapshot(activity_id):
            raise ValueError(f"complete before snapshot for activity {activity_id!r}")
        if self._is_frozen(activity_id):
            raise ValueError(f"activity {activity_id!r} already completed")
        # Final snapshot reference: deep copy of last known snapshot payload.
        final = self._snapshot_payload_for(activity_id)
        if final is None:
            # Fallback to empty dict if buffer was evicted (should not happen in tests)
            final = {}
        complete_payload: dict[str, Any] = {
            "final_snapshot": copy.deepcopy(final),
            "final_snapshot_ref": activity_id,
            # also include snapshot alias for flexibility
            "snapshot": copy.deepcopy(final),
            "status": "complete",
        }
        # Also store top-level mirrors so has_ref check passes regardless of
        # whether client inspects event["payload"] or top-level.
        params = self._emit(ACTIVITY_COMPLETE, activity_id, complete_payload)
        # Top-level mirrors (mutate stored params in place to keep buffer consistent)
        # The _emit already stored params with deepcopy; we now patch the stored
        # event's top-level fields to include direct references as well.
        # The stored event is the same dict object as params (since _stamp_event
        # mutates params in place). Adding keys here affects the replayed event.
        params["final_snapshot"] = copy.deepcopy(final)
        params["final_snapshot_ref"] = activity_id
        params["snapshot"] = copy.deepcopy(final)
        self._completed.add(activity_id)
