"""Primary-session ownership — Plan02 Task2.

One project has one primary session that can commit canonical decisions.
Side sessions and unknown sessions cannot.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ProjectSessions:
    """Project session registry.

    Attributes:
        primary_session_id: the single primary chat session that may commit.
        side_session_ids: immutable set of side-chat session ids.
    """

    primary_session_id: str
    side_session_ids: frozenset[str]

    def __post_init__(self) -> None:
        if not isinstance(self.primary_session_id, str) or not self.primary_session_id.strip():
            raise ValueError("primary_session_id must be non-empty string")
        if not isinstance(self.side_session_ids, frozenset):
            # coerce to frozenset for determinism while keeping frozen semantics
            object.__setattr__(self, "side_session_ids", frozenset(self.side_session_ids))
        # ensure all side ids are strings
        for sid in self.side_session_ids:
            if not isinstance(sid, str) or not sid.strip():
                raise ValueError("side_session_ids must contain non-empty strings")

    def can_commit(self, session_id: str) -> bool:
        """Return True iff session_id is the primary session.

        Side sessions and unknown sessions cannot commit canonical state.
        """
        if not isinstance(session_id, str):
            return False
        return session_id == self.primary_session_id
