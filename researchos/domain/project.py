"""Project projection and event reducer for Plan 01 Task 1.

Deterministic, side-effect-free. Must not mutate event payloads.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from researchos.domain.events import ResearchEvent


@dataclass(frozen=True, slots=True)
class ProjectProjection:
    """Materialized view of a project from its event log."""

    project_id: str
    status: str
    research_question: str
    primary_session_id: str
    revision: int

    # Optional: keep history length for debugging, not required by spec
    # but useful for rebuild verification.


def reduce_project(events: Sequence[ResearchEvent]) -> ProjectProjection:
    """Reduce ordered events into a ProjectProjection.

    Rules:
    - events must be non-empty and first event must be 'project.created'
    - all events must belong to same project_id
    - payloads are never mutated
    - revision == len(events) after successful reduction
    - deterministic: same input order => same output

    Raises ValueError on violation.
    """
    if not events:
        raise ValueError("events must be non-empty")

    # Defensive copy of sequence to avoid caller mutation during iteration,
    # but do not copy individual events (they are immutable).
    events_list = list(events)

    first = events_list[0]
    if first.event_type != "project.created":
        raise ValueError(f"first event must be 'project.created', got '{first.event_type}'")

    project_id = first.project_id

    # Validate all events belong to same project
    for ev in events_list:
        if ev.project_id != project_id:
            raise ValueError(f"event project_id mismatch: {ev.project_id} != {project_id}")

    # Extract initial state from first event payload without mutating it
    # Payload is MappingProxyType, so we only read.
    try:
        question = first.payload["question"]
        primary_session_id = first.payload["primary_session_id"]
    except KeyError as exc:
        raise ValueError(f"project.created payload missing key: {exc}") from exc

    if not isinstance(question, str) or not question.strip():
        raise ValueError("project.created payload 'question' must be non-empty string")
    if not isinstance(primary_session_id, str) or not primary_session_id.strip():
        raise ValueError("project.created payload 'primary_session_id' must be non-empty string")

    research_question = question
    status = "active"
    revision = 1

    # Replay remaining events
    for ev in events_list[1:]:
        # Never mutate ev.payload — only read.
        if ev.event_type == "project.question_set":
            try:
                q = ev.payload["question"]
            except KeyError as exc:
                raise ValueError(f"project.question_set payload missing key: {exc}") from exc
            if not isinstance(q, str) or not q.strip():
                raise ValueError("project.question_set payload 'question' must be non-empty string")
            research_question = q
            revision += 1
        elif ev.event_type == "project.created":
            # Duplicate creation is not allowed after first
            raise ValueError("project.created must only appear as first event")
        else:
            # For unknown event types, we still increment revision but do not
            # change projection fields. This keeps revision == len(events) for
            # events that don't affect projection, and remains deterministic.
            # If strict validation is desired, uncomment next line:
            # raise ValueError(f"unknown event type: {ev.event_type}")
            revision += 1

    return ProjectProjection(
        project_id=project_id,
        status=status,
        research_question=research_question,
        primary_session_id=primary_session_id,
        revision=revision,
    )
