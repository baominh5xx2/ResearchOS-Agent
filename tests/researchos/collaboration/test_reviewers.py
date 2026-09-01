"""TDD RED for Plan08 Task2 — collaboration reviewers & notifications.

Spec snippet (verbatim):
  def test_channel_reviewer_can_challenge_but_cannot_approve_run_by_default(service: ReviewerService) -> None:
      reviewer = ActorRef(kind="slack", id="U123")
      assert service.can(reviewer, "p-1", "challenge") is True
      assert service.can(reviewer, "p-1", "approve_run") is False
  def test_notifications_require_project_channel_opt_in(service: NotificationService) -> None:
      assert service.enqueue("p-1", "slack", "run.finished") is None

Additional edges:
  - owner can do all permissions, reviewer default permissions, permission changes via events, channel mapping via gateway IDs
  - notifications with opt-in, different channels, unknown project, not opted-in channel
  - TS companion tests: research-providers.test.tsx
"""

from __future__ import annotations

import pytest
from pathlib import Path

from researchos.collaboration.notifications import NotificationIntent, NotificationService
from researchos.collaboration.reviewers import ReviewerPermission, ReviewerService
from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent

OWNER = ActorRef(kind="desktop", id="owner")
REVIEWER_SLACK = ActorRef(kind="slack", id="U123")
REVIEWER_TELEGRAM = ActorRef(kind="telegram", id="U123")
REVIEWER_SLACK_OTHER = ActorRef(kind="slack", id="U999")


@pytest.fixture
def repo(tmp_path: Path) -> ResearchRepository:
    r = ResearchRepository(tmp_path / "research.db")
    r.initialize()
    r.append(
        ResearchEvent.create(
            "p-1", "project.created", {"question": "Q", "primary_session_id": "primary"}, OWNER
        )
    )
    return r


@pytest.fixture
def reviewer_service(repo: ResearchRepository) -> ReviewerService:
    svc = ReviewerService(repo)
    # default reviewer with default perms (view, comment, challenge)
    svc.add_reviewer("p-1", REVIEWER_SLACK)
    return svc


@pytest.fixture
def notification_service(repo: ResearchRepository) -> NotificationService:
    return NotificationService(repo)


# Routing fixture named `service` to satisfy verbatim snippet expectations.
# For reviewer tests it returns ReviewerService with default reviewer;
# for notification tests it returns NotificationService without opt-in.
@pytest.fixture
def service(repo: ResearchRepository, request) -> object:
    name = request.node.name
    if "notification" in name:
        return NotificationService(repo)
    # reviewer path — add default reviewer
    svc = ReviewerService(repo)
    svc.add_reviewer("p-1", REVIEWER_SLACK)
    return svc  # type: ignore[return-value]


# --- Verbatim snippets from brief ---


def test_channel_reviewer_can_challenge_but_cannot_approve_run_by_default(service: ReviewerService) -> None:  # type: ignore[no-redef]
    reviewer = ActorRef(kind="slack", id="U123")
    assert service.can(reviewer, "p-1", "challenge") is True
    assert service.can(reviewer, "p-1", "approve_run") is False
    # additional edges required: view true, comment true
    assert service.can(reviewer, "p-1", "view") is True
    assert service.can(reviewer, "p-1", "comment") is True


def test_notifications_require_project_channel_opt_in(service: NotificationService) -> None:  # type: ignore[no-redef]
    assert service.enqueue("p-1", "slack", "run.finished") is None


# --- Additional edges: owner, reviewer defaults, permission changes, channel mapping ---


def test_owner_can_do_all_permissions(reviewer_service: ReviewerService) -> None:
    for perm in ("view", "comment", "challenge", "approve_method", "approve_run", "validate_evidence"):
        assert reviewer_service.can(OWNER, "p-1", perm) is True  # type: ignore[arg-type]


def test_reviewer_default_permissions(reviewer_service: ReviewerService) -> None:
    # view, comment, challenge True; approve_* and validate_evidence False
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "view") is True
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "comment") is True
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "challenge") is True
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "approve_method") is False
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "approve_run") is False
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "validate_evidence") is False


def test_permission_changes_via_events(repo: ResearchRepository, reviewer_service: ReviewerService) -> None:
    # initially cannot approve_run
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "approve_run") is False
    # grant approve_run via permission change
    reviewer_service.set_permissions("p-1", REVIEWER_SLACK, {"view", "comment", "challenge", "approve_run"})
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "approve_run") is True
    # also approve_method still false
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "approve_method") is False
    # persist via new service instance reading same repo
    svc2 = ReviewerService(repo)
    assert svc2.can(REVIEWER_SLACK, "p-1", "approve_run") is True
    assert svc2.can(REVIEWER_SLACK, "p-1", "approve_method") is False
    # verify event persisted
    events = repo.events("p-1")
    assert any(
        e.event_type in ("reviewer.permissions_updated", "reviewer.permissions_set", "reviewer.added")
        and e.payload.get("reviewer_id") == "U123"  # type: ignore[attr-defined]
        for e in events
    )
    # revoke again
    svc2.set_permissions("p-1", REVIEWER_SLACK, {"view"})
    assert svc2.can(REVIEWER_SLACK, "p-1", "approve_run") is False
    assert svc2.can(REVIEWER_SLACK, "p-1", "view") is True
    assert svc2.can(REVIEWER_SLACK, "p-1", "challenge") is False


def test_channel_mapping_via_gateway_ids(reviewer_service: ReviewerService) -> None:
    # slack U123 can challenge
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "challenge") is True
    # telegram same id U123 is distinct and not a reviewer -> cannot challenge
    assert reviewer_service.can(REVIEWER_TELEGRAM, "p-1", "challenge") is False
    assert reviewer_service.can(REVIEWER_TELEGRAM, "p-1", "view") is False
    # slack different id U999 is distinct -> cannot challenge
    assert reviewer_service.can(REVIEWER_SLACK_OTHER, "p-1", "challenge") is False
    # add telegram reviewer and verify isolation
    reviewer_service.add_reviewer("p-1", REVIEWER_TELEGRAM)
    assert reviewer_service.can(REVIEWER_TELEGRAM, "p-1", "view") is True
    # slack original still has permissions, telegram has default, slack other still none
    assert reviewer_service.can(REVIEWER_SLACK, "p-1", "view") is True
    assert reviewer_service.can(REVIEWER_SLACK_OTHER, "p-1", "view") is False


def test_notifications_require_project_channel_opt_in_extended(notification_service: NotificationService) -> None:
    # without opt-in -> None for multiple event types
    assert notification_service.enqueue("p-1", "slack", "run.finished") is None
    assert notification_service.enqueue("p-1", "slack", "hypothesis.proposed") is None
    # with opt-in -> returns intent
    notification_service.opt_in("p-1", "slack")
    intent = notification_service.enqueue("p-1", "slack", "run.finished")
    assert intent is not None
    assert isinstance(intent, NotificationIntent)
    assert intent.project_id == "p-1"
    assert intent.channel == "slack"
    assert intent.event_type == "run.finished"
    # must never navigate/focus UI — intent flags
    assert getattr(intent, "navigates_ui", False) is False
    assert getattr(intent, "delivery_via_gateway", True) is True


def test_notifications_handles_different_channels(notification_service: NotificationService) -> None:
    notification_service.opt_in("p-1", "slack")
    # slack opted in -> intent
    assert notification_service.enqueue("p-1", "slack", "run.finished") is not None
    # discord not opted in -> None
    assert notification_service.enqueue("p-1", "discord", "run.finished") is None
    # telegram also None
    assert notification_service.enqueue("p-1", "telegram", "run.finished") is None
    # opt in discord, now both slack and discord work, telegram still None
    notification_service.opt_in("p-1", "discord")
    assert notification_service.enqueue("p-1", "discord", "run.finished") is not None
    assert notification_service.enqueue("p-1", "slack", "run.finished") is not None
    assert notification_service.enqueue("p-1", "telegram", "run.finished") is None


def test_notifications_handles_unknown_project(notification_service: NotificationService) -> None:
    # unknown project -> None even without opt-in
    assert notification_service.enqueue("unknown-p-999", "slack", "run.finished") is None
    # even after opting in p-1, unknown still None (isolation)
    notification_service.opt_in("p-1", "slack")
    assert notification_service.enqueue("unknown-p-999", "slack", "run.finished") is None
    # unknown project without project.created should never return intent without opt-in, and must not crash
    assert notification_service.enqueue("unknown-p-999", "discord", "run.finished") is None
    # handling unknown project is fail-closed — ensure no exception and None (different channel also None)
    assert notification_service.enqueue("unknown-p-999", "telegram", "hypothesis.proposed") is None


def test_notifications_handles_not_opted_in_channel(notification_service: NotificationService) -> None:
    # opt in only slack
    notification_service.opt_in("p-1", "slack")
    # slack -> intent
    assert notification_service.enqueue("p-1", "slack", "run.finished") is not None
    # not opted in channels -> None
    for ch in ("discord", "telegram", "email", "webhook"):
        assert notification_service.enqueue("p-1", ch, "run.finished") is None, f"channel {ch} should not be opted in"


def test_notifications_persistence_across_service_instances(repo: ResearchRepository) -> None:
    svc = NotificationService(repo)
    svc.opt_in("p-1", "slack")
    assert svc.enqueue("p-1", "slack", "run.finished") is not None
    # new instance reads same repo
    svc2 = NotificationService(repo)
    assert svc2.enqueue("p-1", "slack", "run.finished") is not None
    assert svc2.enqueue("p-1", "discord", "run.finished") is None
    # verify event persisted
    events = repo.events("p-1")
    assert any(e.event_type == "notification.channel_opted_in" and e.payload.get("channel") == "slack" for e in events)  # type: ignore[attr-defined]


def test_reviewers_persisted_as_events(repo: ResearchRepository) -> None:
    svc = ReviewerService(repo)
    svc.add_reviewer("p-1", REVIEWER_SLACK)
    events = repo.events("p-1")
    # should have reviewer.added event
    assert any(e.event_type == "reviewer.added" for e in events)
    # set_permissions should create permissions event
    svc.set_permissions("p-1", REVIEWER_SLACK, {"view", "comment"})
    events2 = repo.events("p-1")
    assert any(e.event_type in ("reviewer.permissions_updated", "reviewer.permissions_set") for e in events2)


def test_notification_opt_in_persisted_as_event(repo: ResearchRepository) -> None:
    svc = NotificationService(repo)
    svc.opt_in("p-1", "telegram")
    events = repo.events("p-1")
    assert any(e.event_type == "notification.channel_opted_in" for e in events)
