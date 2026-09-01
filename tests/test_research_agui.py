"""Task 1 — AG-UI Research activity stream over existing gateway event_replay.

Covers:
- snapshot → delta replay order
- delta before snapshot rejected
- completion final snapshot ref + freeze (no historical mutation on reconnect)
- session_id / project_id / activity_id attached
- monotonic sequence numbers
- event_replay retains Research sequence/epoch with existing replay semantics
"""

from __future__ import annotations

import pytest

from tui_gateway.event_replay import (
    events_since,
    latest_seq,
    replay_epoch,
    reset_replay_state,
)
from tui_gateway.research_agui import ResearchAguiPublisher


@pytest.fixture(autouse=True)
def _clean_replay():
    reset_replay_state()
    yield
    reset_replay_state()


def publisher_for_test(
    session_id: str = "session-1", project_id: str = "project-1"
) -> ResearchAguiPublisher:
    return ResearchAguiPublisher(session_id=session_id, project_id=project_id)


def replay_events(session_id: str, from_seq: int):
    return events_since(session_id, from_seq)


def test_activity_delta_replays_after_its_snapshot() -> None:
    publisher = publisher_for_test()
    publisher.emit_snapshot("run-1", {"status": "running"})
    publisher.emit_delta("run-1", {"progress": 0.5})
    assert [event["type"] for event in replay_events("session-1", 0)] == [
        "ACTIVITY_SNAPSHOT",
        "ACTIVITY_DELTA",
    ]


def test_delta_before_snapshot_rejected() -> None:
    publisher = publisher_for_test()
    with pytest.raises(ValueError):
        publisher.emit_delta("run-1", {"progress": 0.1})
    # no events should have been persisted
    assert replay_events("session-1", 0) == []
    # after valid snapshot, delta should succeed
    publisher.emit_snapshot("run-1", {"status": "running"})
    publisher.emit_delta("run-1", {"progress": 0.2})
    assert len(replay_events("session-1", 0)) == 2


def test_delta_before_snapshot_rejected_per_activity() -> None:
    publisher = publisher_for_test()
    publisher.emit_snapshot("run-1", {"s": 1})
    # different activity without snapshot -> reject
    with pytest.raises(ValueError):
        publisher.emit_delta("run-2", {"p": 1})
    assert len(replay_events("session-1", 0)) == 1


def test_completion_emits_final_snapshot_reference_and_freezes_history() -> None:
    publisher = publisher_for_test()
    publisher.emit_snapshot("run-1", {"status": "running", "step": 1})
    publisher.emit_delta("run-1", {"progress": 0.5})
    snapshot_before = dict(replay_events("session-1", 0)[0]["payload"])
    publisher.emit_complete("run-1")
    events = replay_events("session-1", 0)
    assert [e["type"] for e in events] == [
        "ACTIVITY_SNAPSHOT",
        "ACTIVITY_DELTA",
        "ACTIVITY_COMPLETE",
    ]
    # completion carries reference to final snapshot but does not mutate history
    complete = events[2]
    assert complete["type"] == "ACTIVITY_COMPLETE"
    # final snapshot reference present (payload or top-level)
    has_ref = (
        "final_snapshot" in complete
        or "final_snapshot_ref" in complete
        or "payload" in complete
        and isinstance(complete["payload"], dict)
        and any(k in complete["payload"] for k in ("final_snapshot", "snapshot", "final_snapshot_ref"))
    )
    assert has_ref, "ACTIVITY_COMPLETE must carry final snapshot reference"
    # historical snapshot unchanged on reconnect (replay again)
    events_again = replay_events("session-1", 0)
    assert events_again[0]["payload"] == snapshot_before
    assert events_again[0]["payload"] == {"status": "running", "step": 1}
    # no mutation: delta still there, complete does not rewrite snapshot
    assert [e["type"] for e in events_again] == [
        "ACTIVITY_SNAPSHOT",
        "ACTIVITY_DELTA",
        "ACTIVITY_COMPLETE",
    ]


def test_session_project_activity_ids_attached() -> None:
    publisher = publisher_for_test(session_id="session-1", project_id="project-1")
    publisher.emit_snapshot("run-1", {"status": "running"})
    publisher.emit_delta("run-1", {"progress": 0.5})
    publisher.emit_complete("run-1")
    events = replay_events("session-1", 0)
    for ev in events:
        assert ev["session_id"] == "session-1"
        assert ev["project_id"] == "project-1"
        assert ev["activity_id"] == "run-1"


def test_monotonic_sequence_numbers() -> None:
    publisher = publisher_for_test()
    publisher.emit_snapshot("run-1", {"status": "running"})
    publisher.emit_delta("run-1", {"progress": 0.25})
    publisher.emit_delta("run-1", {"progress": 0.5})
    publisher.emit_complete("run-1")
    # also snapshot on another activity interleaved later
    publisher.emit_snapshot("run-2", {"status": "running"})
    events = replay_events("session-1", 0)
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs)
    assert seqs == list(range(1, len(events) + 1))
    assert seqs == [1, 2, 3, 4, 5]
    # strictly increasing
    for a, b in zip(seqs, seqs[1:]):
        assert b == a + 1


def test_event_replay_retains_research_activity_sequence_epoch() -> None:
    epoch_before = replay_epoch()
    assert isinstance(epoch_before, str) and epoch_before
    publisher = publisher_for_test()
    publisher.emit_snapshot("run-1", {"status": "running"})
    publisher.emit_delta("run-1", {"progress": 0.5})
    # sequence retained via existing replay semantics
    assert latest_seq("session-1") == 2
    assert replay_epoch() == epoch_before  # epoch stable within process
    # replay from 0 returns all; from 1 returns only newer
    all_events = replay_events("session-1", 0)
    assert len(all_events) == 2
    assert [e["seq"] for e in all_events] == [1, 2]
    newer = replay_events("session-1", 1)
    assert len(newer) == 1
    assert newer[0]["seq"] == 2
    assert newer[0]["type"] == "ACTIVITY_DELTA"
    # events persist across publisher instances (same session)
    publisher2 = publisher_for_test(session_id="session-1", project_id="project-1")
    publisher2.emit_delta("run-1", {"progress": 0.9})
    assert latest_seq("session-1") == 3
    assert len(replay_events("session-1", 0)) == 3
    assert len(replay_events("session-1", 2)) == 1


def test_complete_without_snapshot_rejected() -> None:
    publisher = publisher_for_test()
    with pytest.raises(ValueError):
        publisher.emit_complete("run-1")


def test_payload_immutable_after_emit() -> None:
    publisher = publisher_for_test()
    payload = {"status": "running"}
    publisher.emit_snapshot("run-1", payload)
    payload["status"] = "mutated"
    stored = replay_events("session-1", 0)[0]
    assert stored["payload"]["status"] == "running"


def test_replay_from_zero_after_complete_no_mutation() -> None:
    publisher = publisher_for_test()
    publisher.emit_snapshot("run-1", {"s": 1})
    publisher.emit_delta("run-1", {"d": 1})
    publisher.emit_complete("run-1")
    first_replay = [dict(e) for e in replay_events("session-1", 0)]
    second_replay = replay_events("session-1", 0)
    # reconnect: still same order and content, no historical mutation
    assert [e["type"] for e in second_replay] == ["ACTIVITY_SNAPSHOT", "ACTIVITY_DELTA", "ACTIVITY_COMPLETE"]
    assert first_replay[0]["payload"] == second_replay[0]["payload"]
    assert first_replay[1]["payload"] == second_replay[1]["payload"]
