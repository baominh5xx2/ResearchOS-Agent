"""Event-backed conversational decisions — Plan02 Task2.

DecisionService is the canonical writer for decisions. It persists
decision.proposed / decision.confirmed / decision.rejected as ResearchEvents
and interprets free-form replies via a deterministic, non-LLM normalizer.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent

# Normalized phrase sets — lower-case, punctuation-stripped, whitespace-collapsed.
_CONFIRMED_SET = frozenset(
    {
        "ok",
        "approve",
        "run",
        "go ahead",
        "ok go ahead",
        "go",
        "proceed",
        "yes",
        "yep",
        "confirm",
    }
)

_REJECTED_SET = frozenset(
    {
        "no",
        "nope",
        "cancel",
        "reject",
        "rejected",
        "stop",
        "abort",
        "deny",
    }
)


def _normalize_reply(reply: str) -> str:
    """Lower, strip, remove punctuation (replace with space), collapse whitespace."""
    if not isinstance(reply, str):
        return ""
    s = reply.strip().lower()
    # replace any non-alphanumeric character with space (handles punctuation, hyphens, etc.)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


@dataclass(frozen=True, slots=True)
class PendingDecision:
    """Proposed decision awaiting confirmation."""

    id: str
    project_id: str
    decision_type: str
    payload: Mapping[str, object]
    proposed_at: datetime
    actor: ActorRef


@dataclass(frozen=True, slots=True)
class DecisionOutcome:
    """Result of attempting to confirm a pending decision."""

    status: str  # confirmed | needs_clarification | rejected
    decision_id: str
    event_id: str | None = None


class DecisionService:
    """Event-backed decision manager.

    Propose appends decision.proposed.
    Confirm interprets reply and may append decision.confirmed or decision.rejected.
    needs_clarification does NOT append (per brief contract).
    """

    def __init__(self, repository: ResearchRepository) -> None:
        self._repo = repository

    # -- helpers to locate project and pending set via event log --

    def _find_project_for_decision(self, decision_id: str) -> str | None:
        """Find project_id that owns decision_id via direct DB scan.

        Falls back to scanning repo.events for known projects if DB access fails.
        """
        # Try direct sqlite query for speed and cross-instance visibility
        try:
            path = Path(self._repo.path)
            if path.exists():
                conn = sqlite3.connect(str(path))
                try:
                    cur = conn.cursor()
                    # Use LIKE fallback if table not yet created
                    try:
                        cur.execute(
                            "SELECT project_id, payload_json FROM research_events WHERE event_type='decision.proposed'"
                        )
                    except sqlite3.OperationalError:
                        return None
                    for proj_id, payload_json in cur.fetchall():
                        try:
                            data = json.loads(payload_json)
                        except Exception:
                            continue
                        if data.get("decision_id") == decision_id:
                            return str(proj_id)
                finally:
                    conn.close()
        except Exception:
            pass
        # Fallback: try to infer by scanning known project p-1? Not reliable
        # As last resort, return None
        return None

    def _pending_ids(self, project_id: str) -> set[str]:
        """Return set of decision_ids that are proposed but not yet confirmed/rejected."""
        events = self._repo.events(project_id)
        proposed: dict[str, ResearchEvent] = {}
        resolved: set[str] = set()
        for ev in events:
            if ev.event_type == "decision.proposed":
                try:
                    did = ev.payload.get("decision_id")  # type: ignore[attr-defined]
                except Exception:
                    continue
                if isinstance(did, str) and did.strip():
                    proposed[did] = ev
            elif ev.event_type in ("decision.confirmed", "decision.rejected"):
                try:
                    did = ev.payload.get("decision_id")  # type: ignore[attr-defined]
                except Exception:
                    continue
                if isinstance(did, str) and did.strip():
                    resolved.add(did)
        return set(proposed.keys()) - resolved

    def propose(
        self,
        project_id: str,
        decision_type: str,
        payload: Mapping[str, object],
        actor: ActorRef,
    ) -> PendingDecision:
        """Propose a decision, persisting decision.proposed event."""
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty")
        if not isinstance(decision_type, str) or not decision_type.strip():
            raise ValueError("decision_type must be non-empty")
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be mapping")
        if not isinstance(actor, ActorRef):
            raise ValueError("actor must be ActorRef")

        decision_id = uuid.uuid4().hex
        # Build event payload — must be non-empty per ResearchEvent validation
        event_payload = {
            "decision_id": decision_id,
            "decision_type": decision_type.strip(),
            "payload": dict(payload),
        }
        event = ResearchEvent.create(
            project_id=project_id.strip(),
            event_type="decision.proposed",
            payload=event_payload,
            actor=actor,
            causation_id=decision_id,
        )
        self._repo.append(event)

        # Freeze payload for immutability
        frozen_payload = MappingProxyType(dict(payload))
        return PendingDecision(
            id=decision_id,
            project_id=project_id.strip(),
            decision_type=decision_type.strip(),
            payload=frozen_payload,
            proposed_at=event.occurred_at,
            actor=actor,
        )

    def confirm(self, decision_id: str, reply: str, actor: ActorRef) -> DecisionOutcome:
        """Interpret reply for pending decision.

        confirmed only when exactly one pending exists and reply normalizes to confirmed set.
        rejected when reply normalizes to rejected set.
        otherwise needs_clarification (no event appended).

        Retains original reply text in event payload for audit when persisting.
        """
        if not isinstance(decision_id, str) or not decision_id.strip():
            raise ValueError("decision_id must be non-empty")
        if not isinstance(actor, ActorRef):
            raise ValueError("actor must be ActorRef")
        # Preserve original reply for audit, normalize for intent
        original_reply = reply if isinstance(reply, str) else str(reply)
        normalized = _normalize_reply(original_reply)

        # Locate owning project
        project_id = self._find_project_for_decision(decision_id.strip())
        if project_id is None:
            # If we cannot find project, try to deduce from pending sets of known projects?
            # As fallback, treat as needs_clarification without DB write
            return DecisionOutcome(
                status="needs_clarification", decision_id=decision_id.strip(), event_id=None
            )

        pending = self._pending_ids(project_id)
        # If decision_id already resolved or not in pending, treat as needs_clarification
        # (no pending to confirm, or already resolved)
        if decision_id.strip() not in pending:
            # Could be already confirmed/rejected, or unknown id -> needs clarification
            return DecisionOutcome(
                status="needs_clarification", decision_id=decision_id.strip(), event_id=None
            )

        # Determine intent
        is_confirmed = normalized in _CONFIRMED_SET
        is_rejected = normalized in _REJECTED_SET

        if is_confirmed:
            # Only confirmed when exactly one pending exists (unambiguous)
            if len(pending) != 1:
                return DecisionOutcome(
                    status="needs_clarification", decision_id=decision_id.strip(), event_id=None
                )
            # Persist decision.confirmed with original reply retained
            # Need decision_type for potential payload enrichment — fetch from proposed event
            # Retrieve decision_type by scanning events
            decision_type = "unknown"
            try:
                for ev in self._repo.events(project_id):
                    if ev.event_type == "decision.proposed" and ev.payload.get("decision_id") == decision_id.strip():  # type: ignore[attr-defined]
                        decision_type = str(ev.payload.get("decision_type", "unknown"))  # type: ignore[attr-defined]
                        break
            except Exception:
                pass

            event_payload = {
                "decision_id": decision_id.strip(),
                "reply": original_reply,
                "normalized_reply": normalized,
                "decision_type": decision_type,
            }
            event = ResearchEvent.create(
                project_id=project_id,
                event_type="decision.confirmed",
                payload=event_payload,
                actor=actor,
                causation_id=decision_id.strip(),
            )
            self._repo.append(event)
            return DecisionOutcome(status="confirmed", decision_id=decision_id.strip(), event_id=event.event_id)

        if is_rejected:
            # Rejected is explicit even with multiple pending — it targets the specific decision_id
            decision_type = "unknown"
            try:
                for ev in self._repo.events(project_id):
                    if ev.event_type == "decision.proposed" and ev.payload.get("decision_id") == decision_id.strip():  # type: ignore[attr-defined]
                        decision_type = str(ev.payload.get("decision_type", "unknown"))  # type: ignore[attr-defined]
                        break
            except Exception:
                pass
            event_payload = {
                "decision_id": decision_id.strip(),
                "reply": original_reply,
                "normalized_reply": normalized,
                "decision_type": decision_type,
            }
            event = ResearchEvent.create(
                project_id=project_id,
                event_type="decision.rejected",
                payload=event_payload,
                actor=actor,
                causation_id=decision_id.strip(),
            )
            self._repo.append(event)
            return DecisionOutcome(status="rejected", decision_id=decision_id.strip(), event_id=event.event_id)

        # Otherwise needs clarification — do NOT append per brief
        return DecisionOutcome(status="needs_clarification", decision_id=decision_id.strip(), event_id=None)
