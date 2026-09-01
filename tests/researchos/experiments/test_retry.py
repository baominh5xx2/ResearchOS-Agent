"""TDD RED phase for Plan04 Task3 — bounded retry chains.

Covers brief verbatim plus additional edges:
- needs_human at 5, retry at 0-4
- new attempt ID retains parent
- exhausted event at 5
- max_attempts configurable
"""

from __future__ import annotations

import pytest
from pathlib import Path

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent
from researchos.experiments.retry import FailureChain, RetryDecision, RetryPolicy

ACTOR = ActorRef(kind="desktop", id="owner")


def test_retry_policy_requests_human_after_five_attempts() -> None:
    assert RetryPolicy().next_attempt(FailureChain(attempt_count=5)).status == "needs_human"


def test_retry_creates_new_attempt_id_and_retains_parent() -> None:
    chain = FailureChain(attempt_count=0, last_attempt_id="parent-123", project_id="proj-1")
    decision = RetryPolicy().next_attempt(chain)
    assert decision.status == "retry"
    assert decision.attempt_id is not None
    assert decision.attempt_id != "parent-123"
    assert decision.parent_id == "parent-123"


def test_retry_attempt_zero_to_four_returns_retry() -> None:
    policy = RetryPolicy(max_attempts=5)
    for count in range(5):
        chain = FailureChain(attempt_count=count, last_attempt_id=f"parent-{count}", project_id="proj-1")
        decision = policy.next_attempt(chain)
        assert decision.status == "retry", f"attempt {count} should be retry"
        assert decision.attempt_id is not None
        assert decision.parent_id == f"parent-{count}"


def test_retry_attempt_five_needs_human_and_exhausted_event(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("proj-1", "project.created", {"question": "Q", "primary_session_id": "s1"}, ACTOR))
    policy = RetryPolicy(max_attempts=5, repository=repo)
    chain = FailureChain(attempt_count=5, last_attempt_id="last-id", project_id="proj-1")
    decision = policy.next_attempt(chain)
    assert decision.status == "needs_human"
    # Should have emitted failure_chain.exhausted
    events = repo.events("proj-1")
    exhausted = [e for e in events if e.event_type == "failure_chain.exhausted"]
    assert len(exhausted) >= 1, "must emit failure_chain.exhausted at attempt 5"
    # Attempt 5 should not have attempt_id (or None)
    assert decision.attempt_id is None or decision.status == "needs_human"
    assert decision.parent_id == "last-id"


def test_retry_retains_parent_and_generates_unique_ids() -> None:
    policy = RetryPolicy()
    chain1 = FailureChain(attempt_count=1, last_attempt_id="a1", project_id="proj-1")
    d1 = policy.next_attempt(chain1)
    chain2 = FailureChain(attempt_count=2, last_attempt_id=d1.attempt_id, project_id="proj-1")
    d2 = policy.next_attempt(chain2)
    assert d1.attempt_id != d2.attempt_id
    assert d2.parent_id == d1.attempt_id
    assert d1.parent_id == "a1"


def test_retry_respects_max_attempts_boundary() -> None:
    policy = RetryPolicy(max_attempts=3)
    # 0,1,2 -> retry ; 3,4,5 -> needs_human
    for count, expected in [(0, "retry"), (1, "retry"), (2, "retry"), (3, "needs_human"), (5, "needs_human")]:
        chain = FailureChain(attempt_count=count, last_attempt_id="x", project_id="proj-1")
        assert policy.next_attempt(chain).status == expected


def test_retry_at_five_does_not_launch_new_attempt(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("proj-2", "project.created", {"question": "Q", "primary_session_id": "s1"}, ACTOR))
    policy = RetryPolicy(max_attempts=5, repository=repo)
    chain = FailureChain(attempt_count=5, last_attempt_id="prev", project_id="proj-2")
    dec = policy.next_attempt(chain)
    assert dec.status == "needs_human"
    assert dec.attempt_id is None
    # Ensure no additional retry launch; only exhausted event
    events = repo.events("proj-2")
    # Should have project.created + exhausted
    assert any(e.event_type == "failure_chain.exhausted" for e in events)
    # No run.queued or similar should be emitted by retry policy alone
    assert not any(e.event_type == "run.queued" for e in events)
