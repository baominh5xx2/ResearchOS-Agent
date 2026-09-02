"""TDD RED for Plan02 Task3 — ResearchTools facade.

Verifies:
- tools.get_project delegates to repository.project_view
- tools does NOT expose raw sqlite connection
- propose_hypothesis creates PendingDecision via DecisionService
- confirm_decision delegates via DecisionService and enforces can_commit
- side chats cannot commit (propose/confirm raise or reject)
"""

from __future__ import annotations

import pytest
from pathlib import Path

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent
from researchos.orchestration.ownership import ProjectSessions

# SUT — will not exist in RED phase, must fail
from researchos.tools import ResearchTools  # type: ignore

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


def test_tools_do_not_expose_raw_sqlite_connection(repo: ResearchRepository) -> None:
    tools = ResearchTools(repo, ProjectSessions("primary", frozenset()))
    assert tools.get_project("p-1").project_id == "p-1"
    assert not hasattr(tools, "connection")


def test_tools_does_not_expose_repository_publicly(repo: ResearchRepository) -> None:
    tools = ResearchTools(repo, ProjectSessions("primary", frozenset()))
    # must not expose public repository/connection attributes
    assert not hasattr(tools, "connection")
    assert not hasattr(tools, "repository")
    assert not hasattr(tools, "repo")
    assert not hasattr(tools, "db")
    # private attribute is allowed
    assert hasattr(tools, "_repository") or hasattr(tools, "_repo")
    # ensure private is same object
    priv = getattr(tools, "_repository", None) or getattr(tools, "_repo", None)
    assert priv is repo
    # also sessions private
    assert hasattr(tools, "_sessions") or hasattr(tools, "_sessions_obj")
    # must not have public connection string
    for attr in dir(tools):
        if "connection" in attr.lower() and not attr.startswith("_"):
            assert False, f"tools exposes public connection attr {attr}"
    # ensure get_project still works
    proj = tools.get_project("p-1")
    assert proj.revision == 1
    assert proj.research_question == "Q"


def test_propose_hypothesis_creates_pending_and_confirm_via_decision_service(repo: ResearchRepository) -> None:
    tools = ResearchTools(repo, ProjectSessions("primary", frozenset()), actor=ACTOR)
    pending = tools.propose_hypothesis("p-1", "hypothesis: transformers generalize", ACTOR, session_id="primary")
    # pending should be PendingDecision with id
    assert pending.id
    assert pending.project_id == "p-1"
    # DecisionService event should be appended
    events = repo.events("p-1")
    assert any(e.event_type == "decision.proposed" and e.payload.get("decision_id") == pending.id for e in events)  # type: ignore[attr-defined]
    # confirm via tools should delegate to DecisionService and produce confirmed
    outcome = tools.confirm_decision(pending.id, "ok", ACTOR, session_id="primary")
    assert outcome.status == "confirmed"
    assert outcome.decision_id == pending.id
    assert outcome.event_id is not None
    # confirmed event in log
    events2 = repo.events("p-1")
    assert any(e.event_type == "decision.confirmed" for e in events2)


def test_propose_experiment_and_confirm(repo: ResearchRepository) -> None:
    tools = ResearchTools(repo, ProjectSessions("primary", frozenset()), actor=ACTOR)
    pending = tools.propose_experiment("p-1", {"model": "m", "lr": 0.001}, ACTOR, session_id="primary")
    assert pending.id
    assert pending.decision_type in ("experiment.propose", "run.experiment", "experiment.proposed")
    outcome = tools.confirm_decision(pending.id, "approve", ACTOR, session_id="primary")
    assert outcome.status == "confirmed"


def test_tools_enforces_can_commit_side_cannot_propose(repo: ResearchRepository) -> None:
    sessions = ProjectSessions(primary_session_id="primary", side_session_ids=frozenset({"side"}))
    tools = ResearchTools(repo, sessions, actor=ACTOR)
    # primary can propose
    p_ok = tools.propose_hypothesis("p-1", "primary hypothesis", ACTOR, session_id="primary")
    assert p_ok.id
    # side must be rejected — either raises ValueError with side chat message or returns rejected/throws
    try:
        result = tools.propose_hypothesis("p-1", "side hypothesis", ACTOR, session_id="side")
    except ValueError as e:
        assert "side chats cannot commit" in str(e).lower()
    else:
        # if not raised, it should have returned something that indicates rejection
        # but our contract says must raise; fail if no raise
        assert False, "side propose did not raise ValueError"
    # side also cannot confirm: even with valid decision_id, side confirm must fail
    pending = tools.propose_hypothesis("p-1", "another", ACTOR, session_id="primary")
    try:
        tools.confirm_decision(pending.id, "ok", ACTOR, session_id="side")
    except ValueError as e:
        assert "side chats cannot commit" in str(e).lower()
    else:
        assert False, "side confirm did not raise ValueError"


def test_confirm_with_maybe_later_is_needs_clarification(repo: ResearchRepository) -> None:
    tools = ResearchTools(repo, ProjectSessions("primary", frozenset()), actor=ACTOR)
    pending = tools.propose_hypothesis("p-1", "h", ACTOR, session_id="primary")
    outcome = tools.confirm_decision(pending.id, "maybe later", ACTOR, session_id="primary")
    assert outcome.status == "needs_clarification"
    # needs_clarification must NOT append confirmed/rejected event
    events = repo.events("p-1")
    # only proposed events plus maybe earlier confirmed ones — ensure last event is not confirmed for this decision
    # After maybe later, pending still exists
    assert pending.id not in {e.payload.get("decision_id") for e in events if e.event_type == "decision.confirmed"}  # type: ignore[attr-defined]


def test_get_project_invalid_raises(repo: ResearchRepository) -> None:
    tools = ResearchTools(repo, ProjectSessions("primary", frozenset()))
    with pytest.raises(Exception):
        tools.get_project("nonexistent")
    with pytest.raises(Exception):
        tools.get_project("")
