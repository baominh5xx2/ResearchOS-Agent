"""Immutable event/value types and validation for ResearchOS.

Spec: researchos is the canonical project state. Events are append-only,
immutable, and carry actor + causation for audit.
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Mapping


def _deep_freeze(obj: object) -> object:
    """Recursively freeze dicts/lists for payload immutability.

    Dict -> MappingProxyType, list -> tuple, set -> frozenset.
    Leaves other types (str, int, etc.) as-is.
    """
    if isinstance(obj, dict):
        return MappingProxyType({k: _deep_freeze(v) for k, v in obj.items()})
    if isinstance(obj, list):
        return tuple(_deep_freeze(v) for v in obj)  # type: ignore[return-value]
    if isinstance(obj, tuple):
        return tuple(_deep_freeze(v) for v in obj)  # type: ignore[return-value]
    if isinstance(obj, set):
        return frozenset(_deep_freeze(v) for v in obj)  # type: ignore[return-value]
    return obj


@dataclass(frozen=True, slots=True)
class ActorRef:
    """Who performed the action. Not a credential — just audit identity."""

    kind: str
    id: str

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str) or not self.kind.strip():
            raise ValueError("actor kind must be a non-empty string")
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("actor id must be a non-empty string")
        # Normalize whitespace for determinism (frozen -> use object.__setattr__)
        k = self.kind.strip()
        i = self.id.strip()
        if k != self.kind:
            object.__setattr__(self, "kind", k)
        if i != self.id:
            object.__setattr__(self, "id", i)


@dataclass(frozen=True, slots=True)
class ResearchEvent:
    """Immutable research event.

    Attributes:
        event_id: globally unique id (uuid4 hex)
        project_id: owning project
        event_type: e.g. 'project.created', 'project.question_set'
        payload: event-specific data — stored as immutable mapping
        actor: who caused it
        occurred_at: UTC timestamp
        causation_id: optional parent event id for correlation
    """

    event_id: str
    project_id: str
    event_type: str
    payload: Mapping[str, object]
    actor: ActorRef
    occurred_at: datetime
    causation_id: str | None = None

    def __post_init__(self) -> None:
        # frozen + slots -> use object.__setattr__ for any fixups, but here
        # we only validate. Payload is already wrapped as MappingProxyType by create().
        if not isinstance(self.event_id, str) or not self.event_id.strip():
            raise ValueError("event_id must be non-empty")
        if not isinstance(self.project_id, str) or not self.project_id.strip():
            raise ValueError("project_id must be non-empty")
        if not isinstance(self.event_type, str) or not self.event_type.strip():
            raise ValueError("event_type must be non-empty")
        if not isinstance(self.actor, ActorRef):
            raise ValueError("actor must be ActorRef")
        if not isinstance(self.payload, Mapping):
            raise ValueError("payload must be a mapping")
        if len(self.payload) == 0:
            raise ValueError("payload must not be empty")
        if self.causation_id is not None and not isinstance(self.causation_id, str):
            raise ValueError("causation_id must be str or None")
        if self.causation_id is not None and not self.causation_id.strip():
            raise ValueError("causation_id must be non-empty if provided")
        if not isinstance(self.occurred_at, datetime):
            raise ValueError("occurred_at must be datetime")
        # Ensure payload values are not mutated externally after creation.
        # MappingProxyType already prevents mutation via the view, but callers
        # could hold original dict reference — we defensively copied in create().
        # No additional check needed here.

    @classmethod
    def create(
        cls,
        project_id: str,
        event_type: str,
        payload: Mapping[str, object],
        actor: ActorRef,
        causation_id: str | None = None,
    ) -> ResearchEvent:
        """Create a validated, immutable event with fresh id and timestamp.

        Raises ValueError on empty project_id, event_type, actor, or payload.
        """
        # Validate inputs eagerly before allocating id/timestamp so errors are
        # cheap and deterministic.
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty")
        if not isinstance(event_type, str) or not event_type.strip():
            raise ValueError("event_type must be non-empty")
        if not isinstance(actor, ActorRef):
            raise ValueError("actor must be ActorRef")
        # ActorRef already validated kind/id non-empty via __post_init__
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a mapping")
        if len(payload) == 0:
            raise ValueError("payload must not be empty")
        if causation_id is not None:
            if not isinstance(causation_id, str) or not causation_id.strip():
                raise ValueError("causation_id must be non-empty string if provided")

        # Deep-copy payload to ensure isolation from caller mutation.
        # Use copy.deepcopy for nested structures; then deep-freeze.
        try:
            payload_copy = copy.deepcopy(dict(payload))
        except Exception as exc:
            raise ValueError(f"payload is not deep-copyable: {exc}") from exc

        # Deep-freeze for immutability: nested dicts -> MappingProxyType, lists -> tuple
        frozen = _deep_freeze(payload_copy)
        # _deep_freeze returns MappingProxyType for dicts
        assert isinstance(frozen, MappingProxyType)
        immutable_payload = frozen  # type: ignore[assignment]
        event_id = uuid.uuid4().hex
        occurred_at = datetime.now(timezone.utc)

        return cls(
            event_id=event_id,
            project_id=project_id.strip(),
            event_type=event_type.strip(),
            payload=immutable_payload,
            actor=actor,
            occurred_at=occurred_at,
            causation_id=causation_id.strip() if isinstance(causation_id, str) else None,
        )
