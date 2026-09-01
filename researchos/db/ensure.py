"""Project existence check — deduplicated helper for I2.

Single source of truth for checking whether a project exists before
collaboration events are appended. Used by ReviewerService and
NotificationService to keep read paths fail-closed and to avoid
duplicate auto-creation that would shadow real project creation and
lock owner to a system actor.

- project_exists(repository, project_id) -> bool: True iff at least one
  event exists for the project (via repository.events or project_view).
- ensure_project_exists(...) retained for backward-compat with callers
  that truly need auto-creation (mirrors), but collaboration mutating
  paths now use project_exists and fail-closed instead of auto-creating.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from researchos.db.repository import ResearchRepository


def _resolve_args(a, b):
    """Accept both (repository, project_id) and (project_id, repository) orders.

    Spec says ensure_project_exists(project_id, repository); legacy callers
    use (repository, project_id). Detect by type: repository has 'events' attr,
    project_id is str.
    """
    # a is repository if it has 'events', else project_id
    if isinstance(a, str) and hasattr(b, "events"):
        return b, a
    if hasattr(a, "events") and isinstance(b, str):
        return a, b
    # fallback: try to infer
    if isinstance(a, str):
        return b, a
    return a, b


def project_exists(repository: ResearchRepository, project_id: str) -> bool:
    """Return True iff project has at least one event (project.created).

    Checks repository.events(project_id) length, with project_view fallback.
    Fail-closed: any error returns False.

    Accepts both (repository, project_id) and (project_id, repository) for
    deduplication compatibility (spec says project_id first).
    """
    # flexible order support
    repo, pid_raw = _resolve_args(repository, project_id)
    repository = repo  # type: ignore[assignment]
    project_id = pid_raw  # type: ignore[assignment]
    if not isinstance(project_id, str) or not project_id.strip():
        return False
    pid = project_id.strip()
    try:
        events = repository.events(pid)  # type: ignore[attr-defined]
        if events:
            return True
    except Exception:
        pass
    try:
        # Fallback: project_view exists iff project.created was persisted
        repository.project_view(pid)  # type: ignore[attr-defined]
        return True
    except Exception:
        return False


def ensure_project_exists(
    repository: ResearchRepository,
    project_id: str,
    actor=None,
) -> bool:
    """Ensure project.created exists; create minimal auto project if missing.

    Returns True if project now exists (already existed or was created),
    False if creation failed. Used only by non-collaboration mirrors that
    must not lose audit events when project_id is orphaned.

    Collaboration services (reviewers/notifications) should NOT call this
    for read paths (can/enqueue/is_opted_in) — they remain fail-closed.
    For mutating collaboration paths, callers should now check
    project_exists and raise/return error instead of auto-creating,
    to avoid shadowing real creation and locking owner.

    Accepts both argument orders (project_id, repository) and
    (repository, project_id) for spec compatibility.
    """
    repo, pid_raw = _resolve_args(repository, project_id)
    repository = repo  # type: ignore[assignment]
    project_id = pid_raw  # type: ignore[assignment]
    if project_exists(repository, project_id):
        return True
    # create minimal project.created with neutral system actor
    try:
        from researchos.domain.events import ActorRef, ResearchEvent

        pid = project_id.strip()
        system_actor = actor
        if system_actor is None:
            system_actor = ActorRef(kind="system", id="system")
        evt = ResearchEvent.create(
            project_id=pid,
            event_type="project.created",
            payload={"question": "auto", "primary_session_id": "system"},
            actor=system_actor,
        )
        try:
            repository.append(evt)  # type: ignore[attr-defined]
            return True
        except ValueError:
            # concurrent creation race — check again
            if project_exists(repository, project_id):
                return True
            raise
    except Exception:
        return False
