"""Project-channel notification intents — Plan08 Task2.

Implements:
- NotificationIntent dataclass
- NotificationService with opt_in/opt_out and enqueue(project_id, channel, event_type) -> Intent|None
- Persistence via Research DB events: notification.channel_opted_in / notification.channel_opted_out
- Delivery via existing Hermes gateway only; never navigates/focuses Desktop UI
- Per-project/channel opt-in required; unknown project or non-opted channel -> None
"""

from __future__ import annotations

from dataclasses import dataclass

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent


@dataclass(frozen=True, slots=True)
class NotificationIntent:
    """Delivery intent for Hermes gateway (no UI navigation)."""

    project_id: str
    channel: str
    event_type: str
    # Indicates delivery via existing gateway; never navigates/focuses UI
    delivery_via_gateway: bool = True
    navigates_ui: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.project_id, str) or not self.project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(self.channel, str) or not self.channel.strip():
            raise ValueError("channel must be non-empty string")
        if not isinstance(self.event_type, str) or not self.event_type.strip():
            raise ValueError("event_type must be non-empty string")


class NotificationService:
    """Per-project/channel notification opt-in and enqueue.

    Persist opt-in as Research DB events. enqueue creates delivery intents
    for existing Hermes gateway only; it never navigates or focuses Desktop UI.

    Event types:
    - notification.channel_opted_in  payload: {channel: str}
    - notification.channel_opted_out payload: {channel: str}
    """

    def __init__(self, repository: ResearchRepository) -> None:
        if not isinstance(repository, ResearchRepository):
            raise ValueError("repository must be ResearchRepository")
        self._repo = repository
        # system actor for persistence (does not appear in UI)
        self._system_actor = ActorRef(kind="desktop", id="owner")

    def _ensure_project_exists(self, project_id: str) -> None:
        """Ensure project.created exists before appending collaboration events.

        Mirrors ReviewerService._ensure_project_exists: if no events exist for
        project_id, first append a minimal project.created so the DB reduction
        (first event must be project.created) does not raise ValueError.
        """
        try:
            existing = self._repo.events(project_id)
        except Exception:
            existing = []
        if existing:
            return
        evt = ResearchEvent.create(
            project_id=project_id,
            event_type="project.created",
            payload={"question": "auto", "primary_session_id": "system"},
            actor=self._system_actor,
        )
        try:
            self._repo.append(evt)
        except ValueError:
            try:
                if self._repo.events(project_id):
                    return
            except Exception:
                pass
            raise

    def opt_in(self, project_id: str, channel: str) -> None:
        """Enable notifications for project/channel.

        Persists notification.channel_opted_in event. Idempotent.
        """
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(channel, str) or not channel.strip():
            raise ValueError("channel must be non-empty string")
        pid = project_id.strip()
        ch = channel.strip()
        self._ensure_project_exists(pid)
        payload: dict[str, object] = {"channel": ch, "enabled": True, "project_id": pid}
        event = ResearchEvent.create(
            project_id=pid,
            event_type="notification.channel_opted_in",
            payload=payload,
            actor=self._system_actor,
        )
        self._repo.append(event)

    def opt_out(self, project_id: str, channel: str) -> None:
        """Disable notifications for project/channel."""
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(channel, str) or not channel.strip():
            raise ValueError("channel must be non-empty string")
        pid = project_id.strip()
        ch = channel.strip()
        self._ensure_project_exists(pid)
        payload: dict[str, object] = {"channel": ch, "enabled": False, "project_id": pid}
        event = ResearchEvent.create(
            project_id=pid,
            event_type="notification.channel_opted_out",
            payload=payload,
            actor=self._system_actor,
        )
        self._repo.append(event)

    def is_opted_in(self, project_id: str, channel: str) -> bool:
        """Return True iff project/channel is opted in (latest event)."""
        if not isinstance(project_id, str) or not project_id.strip():
            return False
        if not isinstance(channel, str) or not channel.strip():
            return False
        pid = project_id.strip()
        ch = channel.strip()
        try:
            events = self._repo.events(pid)
        except Exception:
            return False
        # track latest state per channel; only for requested channel we need final value
        opted: bool | None = None
        for ev in events:
            if ev.event_type == "notification.channel_opted_in":
                try:
                    c = str(ev.payload.get("channel", "")).strip()  # type: ignore[attr-defined]
                    if c == ch:
                        opted = True
                except Exception:
                    continue
            elif ev.event_type == "notification.channel_opted_out":
                try:
                    c = str(ev.payload.get("channel", "")).strip()  # type: ignore[attr-defined]
                    if c == ch:
                        opted = False
                except Exception:
                    continue
        return opted is True

    def enqueue(self, project_id: str, channel: str, event_type: str) -> NotificationIntent | None:
        """Create delivery intent if project/channel is opted in, else None.

        - Requires per-project/channel opt-in.
        - Unknown project -> None (no opt-in).
        - Not opted-in channel -> None.
        - Handles different channels independently.
        - Never navigates or focuses UI (intent flag navigates_ui=False).
        """
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(channel, str) or not channel.strip():
            raise ValueError("channel must be non-empty string")
        if not isinstance(event_type, str) or not event_type.strip():
            raise ValueError("event_type must be non-empty string")
        pid = project_id.strip()
        ch = channel.strip()
        evt = event_type.strip()
        if not self.is_opted_in(pid, ch):
            return None
        # create intent for existing Hermes gateway; never navigates UI
        return NotificationIntent(
            project_id=pid,
            channel=ch,
            event_type=evt,
            delivery_via_gateway=True,
            navigates_ui=False,
        )
