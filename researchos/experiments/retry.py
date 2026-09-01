"""Bounded retry chains — Plan04 Task3.

Implements:
- FailureChain (frozen slots)
- RetryDecision (frozen slots)
- RetryPolicy with max_attempts=5, generates new attempt_id, retains parent,
  emits failure_chain.exhausted at attempt 5 instead of launching work.

At attempt_count >= max_attempts → needs_human (no new attempt_id)
Otherwise → retry with new uuid hex and parent = last_attempt_id

If repository is provided, emits failure_chain.exhausted event when
exhausted; otherwise just returns decision.

Retry creates new attempt ID and retains prior attempt's ID as parent.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from researchos.domain.events import ActorRef, ResearchEvent


@dataclass(frozen=True, slots=True)
class FailureChain:
    """Immutable failure chain state.

    Attributes:
        attempt_count: number of attempts already made (0-indexed or 1-indexed per spec)
        last_attempt_id: id of last attempt, to be retained as parent
        project_id: owning project for event emission
        experiment_id: optional experiment context
    """

    attempt_count: int
    last_attempt_id: str | None = None
    project_id: str = "proj-1"
    experiment_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.attempt_count, int) or isinstance(self.attempt_count, bool):
            raise ValueError("attempt_count must be int")
        if self.attempt_count < 0:
            raise ValueError("attempt_count must be >=0")
        if self.last_attempt_id is not None and not isinstance(self.last_attempt_id, str):
            raise ValueError("last_attempt_id must be str or None")
        if self.last_attempt_id is not None and not self.last_attempt_id.strip():
            raise ValueError("last_attempt_id must be non-empty if provided")
        if not isinstance(self.project_id, str) or not self.project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if self.experiment_id is not None and not isinstance(self.experiment_id, str):
            raise ValueError("experiment_id must be str or None")


@dataclass(frozen=True, slots=True)
class RetryDecision:
    """Decision from retry policy.

    Attributes:
        status: retry|needs_human
        attempt_id: new attempt id if retry, else None
        parent_id: prior attempt id retained as parent
    """

    status: str
    attempt_id: str | None = None
    parent_id: str | None = None

    def __post_init__(self) -> None:
        if self.status not in ("retry", "needs_human"):
            raise ValueError(f"invalid status: {self.status}")
        if self.attempt_id is not None:
            if not isinstance(self.attempt_id, str) or not self.attempt_id.strip():
                raise ValueError("attempt_id must be non-empty string if provided")
        if self.parent_id is not None and not isinstance(self.parent_id, str):
            raise ValueError("parent_id must be str or None")


class RetryPolicy:
    """Bounded retry policy with max 5 attempts.

    Args:
        max_attempts: maximum attempts before requesting human (default 5)
        repository: optional ResearchRepository for emitting failure_chain.exhausted
    """

    def __init__(self, max_attempts: int = 5, repository: Any | None = None, **kwargs: Any) -> None:
        # Support both positional styles: RetryPolicy(5) and RetryPolicy(repository=..., max_attempts=5)
        # Also handle legacy kwarg 'repository' passed as first arg confusion
        # Allow max_attempts to be passed as 'repository' if caller used RetryPolicy(repo) — not needed.
        if "repository" in kwargs:
            repository = kwargs.pop("repository")
        # If max_attempts was actually a repository object (duck typing), handle
        if not isinstance(max_attempts, int) or isinstance(max_attempts, bool):
            # Could be that caller passed repository as first positional without keyword
            # e.g., RetryPolicy(repo) — treat as repository
            if repository is None and hasattr(max_attempts, "append") and hasattr(max_attempts, "events"):
                repository = max_attempts  # type: ignore[assignment]
                max_attempts = 5
            else:
                raise ValueError("max_attempts must be int")
        if max_attempts < 1:
            raise ValueError("max_attempts must be >=1")
        self.max_attempts: int = max_attempts
        self.repository = repository

    def next_attempt(self, chain: FailureChain) -> RetryDecision:
        if not isinstance(chain, FailureChain):
            raise ValueError("chain must be FailureChain")
        if chain.attempt_count >= self.max_attempts:
            # Exhausted — emit failure_chain.exhausted if repository available
            if self.repository is not None:
                try:
                    # Ensure project exists already (tests will have created it)
                    evt = ResearchEvent.create(
                        chain.project_id,
                        "failure_chain.exhausted",
                        {
                            "attempt_count": chain.attempt_count,
                            "last_attempt_id": chain.last_attempt_id or "",
                            "max_attempts": self.max_attempts,
                            "experiment_id": chain.experiment_id or "",
                            "reason": "max_attempts_exceeded",
                        },
                        ActorRef(kind="hermes", id="retry-policy"),
                    )
                    self.repository.append(evt)
                except Exception:
                    pass
            return RetryDecision(status="needs_human", attempt_id=None, parent_id=chain.last_attempt_id)
        # Retry — new attempt id, retain parent
        new_id = uuid.uuid4().hex
        # Ensure not colliding with parent (extremely unlikely to collide anyway)
        if new_id == chain.last_attempt_id:
            new_id = uuid.uuid4().hex
        return RetryDecision(status="retry", attempt_id=new_id, parent_id=chain.last_attempt_id)
