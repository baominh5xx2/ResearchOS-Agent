"""Tests for conversational decisions — Plan02 Task2 TDD RED phase.

Covers:
- ambiguous reply does not append decision event (verbatim snippet required)
- propose creates decision.proposed event
- confirm variations (case-insensitive, whitespace, punctuation) -> confirmed only with single pending
- ambiguous multi-pending -> needs_clarification without append
- rejected phrases -> rejected with event
- retain original reply text in event payload
"""

from __future__ import annotations

import pytest
from pathlib import Path

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent
from researchos.orchestration.decisions import DecisionService

ACTOR = ActorRef(kind="desktop", id="owner")


@pytest.fixture
def repo(tmp_path: Path) -> ResearchRepository:
    r = ResearchRepository(tmp_path / "research.db")
    r.initialize()
    r.append(
        ResearchEvent.create(
            "p-1", "project.created", {"question": "Q", "primary_session_id": "primary"}, ACTOR
        )
    )
    return r


def test_ambiguous_reply_does_not_append_decision_event(repo: ResearchRepository) -> None:
    pending = DecisionService(repo).propose("p-1", "run.experiment", {"experiment_id": "e-1"}, ACTOR)
    assert DecisionService(repo).confirm(pending.id, "maybe later", ACTOR).status == "needs_clarification"
    assert [e.event_type for e in repo.events("p-1")] == ["project.created", "decision.proposed"]


def test_propose_creates_decision_proposed_event(repo: ResearchRepository) -> None:
    pending = DecisionService(repo).propose("p-1", "run.experiment", {"experiment_id": "e-1"}, ACTOR)
    events = repo.events("p-1")
    assert events[-1].event_type == "decision.proposed"
    # payload must contain decision_id matching pending.id
    assert events[-1].payload["decision_id"] == pending.id
    assert pending.project_id == "p-1"
    assert pending.decision_type == "run.experiment"
    # Causation_id should be decision_id
    assert events[-1].causation_id == pending.id


@pytest.mark.parametrize(
    "reply",
    [
        "ok",
        "OK",
        " ok ",
        "Ok!",
        "ok.",
        "approve",
        "Approve.",
        "APPROVE!",
        "run",
        "RUN!",
        "go ahead",
        "Go Ahead!",
        "  go   ahead  ",
        "go-ahead",
        "Go-Ahead.",
        "yes",
        "yep",
        "proceed",
        "confirm",
        "go",
    ],
)
def test_confirm_variations_are_confirmed_when_single_pending(repo: ResearchRepository, reply: str) -> None:
    pending = DecisionService(repo).propose(
        "p-1", "run.experiment", {"experiment_id": "e-1"}, ACTOR
    )
    outcome = DecisionService(repo).confirm(pending.id, reply, ACTOR)
    assert outcome.status == "confirmed"
    # confirmed should append decision.confirmed event
    events = repo.events("p-1")
    assert events[-1].event_type == "decision.confirmed"
    # original reply retained in payload for audit
    assert events[-1].payload["reply"] == reply
    assert events[-1].payload["decision_id"] == pending.id


def test_confirm_retains_original_reply_text(repo: ResearchRepository) -> None:
    pending = DecisionService(repo).propose("p-1", "run.experiment", {"experiment_id": "e-1"}, ACTOR)
    original = "  OK!  "
    outcome = DecisionService(repo).confirm(pending.id, original, ACTOR)
    assert outcome.status == "confirmed"
    ev = repo.events("p-1")[-1]
    assert ev.payload["reply"] == original  # exact original, not normalized


def test_multi_pending_ok_is_ambiguous_needs_clarification(repo: ResearchRepository) -> None:
    p1 = DecisionService(repo).propose("p-1", "run.experiment", {"experiment_id": "e-1"}, ACTOR)
    p2 = DecisionService(repo).propose("p-1", "run.experiment", {"experiment_id": "e-2"}, ACTOR)
    outcome = DecisionService(repo).confirm(p1.id, "ok", ACTOR)
    assert outcome.status == "needs_clarification"
    # ambiguous must NOT append confirmed event — only the two proposed remain
    assert [e.event_type for e in repo.events("p-1")] == [
        "project.created",
        "decision.proposed",
        "decision.proposed",
    ]
    # also test that second pending with ok still ambiguous
    outcome2 = DecisionService(repo).confirm(p2.id, "approve", ACTOR)
    assert outcome2.status == "needs_clarification"


@pytest.mark.parametrize(
    "reply",
    ["no", "No.", "NO!", "cancel", "Cancel!", "reject", "Reject.", "stop", "STOP"],
)
def test_rejected_phrases_are_rejected(repo: ResearchRepository, reply: str) -> None:
    pending = DecisionService(repo).propose("p-1", "run.experiment", {"experiment_id": "e-1"}, ACTOR)
    outcome = DecisionService(repo).confirm(pending.id, reply, ACTOR)
    assert outcome.status == "rejected"
    events = repo.events("p-1")
    assert events[-1].event_type == "decision.rejected"
    assert events[-1].payload["reply"] == reply
    assert events[-1].payload["decision_id"] == pending.id


def test_ambiguous_phrases_are_needs_clarification(repo: ResearchRepository) -> None:
    pending = DecisionService(repo).propose("p-1", "run.experiment", {"experiment_id": "e-1"}, ACTOR)
    for reply in ["maybe later", "hmm", "not now", "later", "maybe", ""]:
        # need fresh repo per sub-check? Use single pending but multiple confirms:
        # after first needs_clarification, pending still exists, so next also needs_clarification
        outcome = DecisionService(repo).confirm(pending.id, reply, ACTOR)
        assert outcome.status == "needs_clarification", f"reply {reply!r} should be needs_clarification"
    # needs_clarification should not have appended any extra events
    assert [e.event_type for e in repo.events("p-1")] == ["project.created", "decision.proposed"]


def test_confirm_after_confirmed_not_pending_again(repo: ResearchRepository) -> None:
    pending = DecisionService(repo).propose("p-1", "run.experiment", {"experiment_id": "e-1"}, ACTOR)
    first = DecisionService(repo).confirm(pending.id, "ok", ACTOR)
    assert first.status == "confirmed"
    # pending should now be resolved; even if we try to confirm again, pending count is 0
    # spec says confirmed only when exactly one pending exists — so second confirm should be needs_clarification or rejected?
    # For this implementation, after confirmation pending count is 0, so ok => needs_clarification (no pending)
    second = DecisionService(repo).confirm(pending.id, "ok", ACTOR)
    assert second.status == "needs_clarification"
