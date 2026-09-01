from pathlib import Path

import pytest

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent

ACTOR = ActorRef(kind="desktop", id="owner")


def test_rebuild_restores_projection_from_append_only_events(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("p-1", "project.created", {"question": "Q", "primary_session_id": "s"}, ACTOR))
    repo.append(ResearchEvent.create("p-1", "project.question_set", {"question": "Q2"}, ACTOR))
    repo.rebuild_projections()
    assert repo.project_view("p-1").research_question == "Q2"


def test_append_and_events_ordered(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    e1 = ResearchEvent.create("p-1", "project.created", {"question": "Q1", "primary_session_id": "s"}, ACTOR)
    e2 = ResearchEvent.create("p-1", "project.question_set", {"question": "Q2"}, ACTOR)
    repo.append(e1)
    repo.append(e2)
    events = repo.events("p-1")
    assert len(events) == 2
    assert events[0].event_id == e1.event_id
    assert events[1].event_id == e2.event_id
    assert events[0].payload["question"] == "Q1"


def test_duplicate_event_id_rejected(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    event = ResearchEvent.create("p-1", "project.created", {"question": "Q", "primary_session_id": "s"}, ACTOR)
    repo.append(event)
    # Try to append same event again — should fail UNIQUE constraint
    with pytest.raises(Exception):
        repo.append(event)


def test_project_view_after_single_create(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("p-1", "project.created", {"question": "Q", "primary_session_id": "s-1"}, ACTOR))
    view = repo.project_view("p-1")
    assert view.project_id == "p-1"
    assert view.revision == 1
    assert view.primary_session_id == "s-1"


def test_rebuild_is_idempotent(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("p-1", "project.created", {"question": "Q", "primary_session_id": "s"}, ACTOR))
    repo.append(ResearchEvent.create("p-1", "project.question_set", {"question": "Q2"}, ACTOR))
    repo.rebuild_projections()
    first = repo.project_view("p-1").research_question
    repo.rebuild_projections()
    second = repo.project_view("p-1").research_question
    assert first == second == "Q2"


def test_rebuild_with_empty_db_does_not_fail(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.rebuild_projections()  # should not raise
    with pytest.raises(Exception):
        repo.project_view("nonexistent")


def test_append_uses_transaction_and_updates_projection_atomically(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("p-1", "project.created", {"question": "Q", "primary_session_id": "s"}, ACTOR))
    assert repo.project_view("p-1").revision == 1
    repo.append(ResearchEvent.create("p-1", "project.question_set", {"question": "Q2"}, ACTOR))
    assert repo.project_view("p-1").revision == 2
    assert repo.project_view("p-1").research_question == "Q2"


def test_events_isolated_per_project(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("p-1", "project.created", {"question": "Q", "primary_session_id": "s1"}, ACTOR))
    repo.append(ResearchEvent.create("p-2", "project.created", {"question": "Q2", "primary_session_id": "s2"}, ACTOR))
    assert len(repo.events("p-1")) == 1
    assert len(repo.events("p-2")) == 1
    assert repo.project_view("p-1").research_question == "Q"
    assert repo.project_view("p-2").research_question == "Q2"
