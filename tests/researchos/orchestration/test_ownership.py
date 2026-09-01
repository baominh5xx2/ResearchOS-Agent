"""Tests for primary-session ownership — Plan02 Task2 TDD RED phase.

Covers:
- primary can commit, side cannot (verbatim snippet required)
- unknown session cannot commit
- empty/whitespace session cannot
- frozen dataclass immutability
"""

from __future__ import annotations

import pytest

from researchos.orchestration.ownership import ProjectSessions


def test_side_chat_cannot_commit_but_primary_can() -> None:
    sessions = ProjectSessions(primary_session_id="primary", side_session_ids=frozenset({"side"}))
    assert sessions.can_commit("primary") is True
    assert sessions.can_commit("side") is False


def test_unknown_session_cannot_commit() -> None:
    sessions = ProjectSessions(primary_session_id="primary", side_session_ids=frozenset({"side"}))
    assert sessions.can_commit("unknown") is False
    assert sessions.can_commit("") is False
    assert sessions.can_commit("other-session") is False


def test_primary_exact_match_required() -> None:
    sessions = ProjectSessions(primary_session_id="primary", side_session_ids=frozenset({"side"}))
    # case-sensitive, whitespace-sensitive — only exact primary id commits
    assert sessions.can_commit("PRIMARY") is False
    assert sessions.can_commit(" primary") is False
    assert sessions.can_commit("primary ") is False


def test_side_chat_multiple_sides_cannot_commit() -> None:
    sessions = ProjectSessions(
        primary_session_id="primary",
        side_session_ids=frozenset({"side1", "side2", "side3"}),
    )
    assert sessions.can_commit("primary") is True
    assert sessions.can_commit("side1") is False
    assert sessions.can_commit("side2") is False
    assert sessions.can_commit("side3") is False
    assert sessions.can_commit("side-unknown") is False


def test_project_sessions_is_frozen_and_slotted() -> None:
    sessions = ProjectSessions(primary_session_id="primary", side_session_ids=frozenset({"side"}))
    with pytest.raises(Exception):
        sessions.primary_session_id = "hacked"  # type: ignore[misc]
    # side_session_ids should be frozenset and immutable
    assert isinstance(sessions.side_session_ids, frozenset)
