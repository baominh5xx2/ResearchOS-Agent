from researchos.domain.events import ActorRef, ResearchEvent
from researchos.domain.project import ProjectProjection, reduce_project


def test_reduce_project_replays_creation_and_question_change() -> None:
    actor = ActorRef(kind="desktop", id="owner")
    events = [
        ResearchEvent.create("p-1", "project.created", {"question": "Does gating help?", "primary_session_id": "s-1"}, actor),
        ResearchEvent.create("p-1", "project.question_set", {"question": "Does gating improve F1?"}, actor),
    ]
    view = reduce_project(events)
    assert (view.project_id, view.research_question, view.revision) == ("p-1", "Does gating improve F1?", 2)


def test_reduce_project_rejects_empty_project_id() -> None:
    actor = ActorRef(kind="desktop", id="owner")
    try:
        ResearchEvent.create("", "project.created", {"question": "Q", "primary_session_id": "s"}, actor)
        assert False, "should reject empty project_id"
    except ValueError:
        pass


def test_reduce_project_rejects_first_event_not_created() -> None:
    actor = ActorRef(kind="desktop", id="owner")
    events = [
        ResearchEvent.create("p-1", "project.question_set", {"question": "Q2"}, actor),
    ]
    try:
        reduce_project(events)
        assert False, "should reject first event not project.created"
    except ValueError:
        pass


def test_event_payload_is_immutable() -> None:
    actor = ActorRef(kind="desktop", id="owner")
    payload = {"question": "Q", "primary_session_id": "s"}
    event = ResearchEvent.create("p-1", "project.created", payload, actor)
    payload["question"] = "MUTATED"
    # payload inside event must not be mutated
    assert event.payload["question"] == "Q"


def test_reduce_does_not_mutate_payloads() -> None:
    actor = ActorRef(kind="desktop", id="owner")
    events = [
        ResearchEvent.create("p-1", "project.created", {"question": "Q", "primary_session_id": "s"}, actor),
        ResearchEvent.create("p-1", "project.question_set", {"question": "Q2"}, actor),
    ]
    original = dict(events[1].payload)
    reduce_project(events)
    assert events[1].payload == original
