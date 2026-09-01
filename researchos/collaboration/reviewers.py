"""Reviewer and channel authorization — Plan08 Task2.

Implements:
- ReviewerPermission literal
- ReviewerService with can(actor, project_id, permission) -> bool
- Persistence via Research DB events: reviewer.added, reviewer.permissions_updated
- Channel identity reuse via Hermes gateway IDs (ActorRef kind/id)
- Owner (project creator) can do all permissions; reviewer defaults to view/comment/challenge
- Permission changes via events are cross-instance persistent

Only validated evidence may reach paper is enforced elsewhere (evidence service);
General Chat not affected (no global state mutation).
"""

from __future__ import annotations

from typing import Literal

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent

ReviewerPermission = Literal["view", "comment", "challenge", "approve_method", "approve_run", "validate_evidence"]

ALLOWED_PERMISSIONS: frozenset[str] = frozenset(
    {"view", "comment", "challenge", "approve_method", "approve_run", "validate_evidence"}
)

DEFAULT_REVIEWER_PERMISSIONS: frozenset[str] = frozenset({"view", "comment", "challenge"})


def _normalize_permission(permission: str) -> str:
    if not isinstance(permission, str) or not permission.strip():
        raise ValueError("permission must be non-empty string")
    p = permission.strip()
    if p not in ALLOWED_PERMISSIONS:
        raise ValueError(f"unknown permission {p!r}, allowed: {sorted(ALLOWED_PERMISSIONS)}")
    return p


def _normalize_permissions(perms: set[str] | frozenset[str] | list[str] | tuple[str, ...]) -> frozenset[str]:
    if not isinstance(perms, (set, frozenset, list, tuple)):
        raise ValueError("permissions must be set/frozenset/list/tuple")
    out: set[str] = set()
    for p in perms:
        if not isinstance(p, str) or not p.strip():
            raise ValueError(f"permission must be non-empty string, got {p!r}")
        norm = _normalize_permission(p.strip())
        out.add(norm)
    return frozenset(out)


class ReviewerService:
    """Channel-aware reviewer authorization.

    Persists owner/reviewer assignment and permission changes as Research DB events
    (reviewer.added, reviewer.permissions_updated). Gateway channel identities
    are reused via ActorRef kind (platform: slack, telegram, discord, etc.) and
    id (gateway user ID).

    Spec:
    - Project owner (actor of project.created) can do all permissions.
    - Added reviewer with default perms can view/comment/challenge but not approve.
    - Permission changes via set_permissions are persisted and cross-instance.
    - Unknown project or unknown reviewer -> can returns False (fail closed).
    """

    def __init__(self, repository: ResearchRepository) -> None:
        if not isinstance(repository, ResearchRepository):
            raise ValueError("repository must be ResearchRepository")
        self._repo = repository

    def _ensure_project_exists(self, project_id: str) -> None:
        """Ensure project.created exists so collaboration events don't violate reduction.

        reduce_project requires first event == project.created. If collaboration
        is used before any project was created (opt_in/add_reviewer on not-yet-created
        project), repo.append would raise ValueError: first event must be project.created.
        To handle gracefully, create a minimal project.created if no events exist.
        Uses a neutral system actor (desktop:owner) so auto-created owner does not
        grant reviewer owner privileges.
        """
        try:
            existing = self._repo.events(project_id)
        except Exception:
            existing = []
        if existing:
            return
        system_actor = ActorRef(kind="desktop", id="owner")
        evt = ResearchEvent.create(
            project_id=project_id,
            event_type="project.created",
            payload={"question": "auto", "primary_session_id": "system"},
            actor=system_actor,
        )
        try:
            self._repo.append(evt)
        except ValueError:
            # Concurrent creation race: if project now exists, suppress;
            # otherwise re-raise so caller sees real validation error.
            try:
                if self._repo.events(project_id):
                    return
            except Exception:
                pass
            raise

    # -- persistence helpers --

    def add_reviewer(
        self,
        project_id: str,
        reviewer: ActorRef,
        permissions: set[str] | frozenset[str] | None = None,
    ) -> None:
        """Persist reviewer assignment for project.

        Args:
            project_id: owning project id (must be non-empty)
            reviewer: channel identity via gateway (kind=platform, id=user id)
            permissions: optional explicit set; defaults to view/comment/challenge
        """
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(reviewer, ActorRef):
            raise ValueError("reviewer must be ActorRef")
        pid = project_id.strip()
        self._ensure_project_exists(pid)
        if permissions is None:
            perms = DEFAULT_REVIEWER_PERMISSIONS
        else:
            perms = _normalize_permissions(permissions)
        payload: dict[str, object] = {
            "reviewer_kind": reviewer.kind.strip(),
            "reviewer_id": reviewer.id.strip(),
            "permissions": sorted(perms),
            "project_id": pid,
        }
        event = ResearchEvent.create(
            project_id=pid,
            event_type="reviewer.added",
            payload=payload,
            actor=reviewer,
        )
        self._repo.append(event)

    def set_permissions(
        self,
        project_id: str,
        reviewer: ActorRef,
        permissions: set[str] | frozenset[str] | list[str],
    ) -> None:
        """Update reviewer's permissions (persisted as event)."""
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(reviewer, ActorRef):
            raise ValueError("reviewer must be ActorRef")
        perms = _normalize_permissions(permissions)
        pid = project_id.strip()
        self._ensure_project_exists(pid)
        payload: dict[str, object] = {
            "reviewer_kind": reviewer.kind.strip(),
            "reviewer_id": reviewer.id.strip(),
            "permissions": sorted(perms),
            "project_id": pid,
        }
        event = ResearchEvent.create(
            project_id=pid,
            event_type="reviewer.permissions_updated",
            payload=payload,
            actor=reviewer,
        )
        self._repo.append(event)

    def _get_owner(self, project_id: str) -> ActorRef | None:
        """Find project owner as actor of project.created (first event)."""
        try:
            events = self._repo.events(project_id)
        except Exception:
            return None
        for ev in events:
            if ev.event_type == "project.created":
                return ev.actor
        # also try direct scan fallback via repo.events returning empty but DB may have? try sqlite direct?
        # repo.events already covers DB scan, so if not found, no owner.
        return None

    def _get_reviewers_map(self, project_id: str) -> dict[tuple[str, str], frozenset[str]]:
        """Build reviewer -> permissions map from event log."""
        try:
            events = self._repo.events(project_id)
        except Exception:
            return {}
        reviewers: dict[tuple[str, str], frozenset[str]] = {}
        for ev in events:
            if ev.event_type == "reviewer.added":
                try:
                    kind = str(ev.payload.get("reviewer_kind", "")).strip()  # type: ignore[attr-defined]
                    rid = str(ev.payload.get("reviewer_id", "")).strip()  # type: ignore[attr-defined]
                    perms_raw = ev.payload.get("permissions")  # type: ignore[attr-defined]
                    if not kind or not rid:
                        continue
                    if isinstance(perms_raw, (list, tuple, set, frozenset)):
                        perms = frozenset(str(p).strip() for p in perms_raw if isinstance(p, str) and str(p).strip())
                        # validate against allowed
                        perms = frozenset(p for p in perms if p in ALLOWED_PERMISSIONS)
                    else:
                        perms = DEFAULT_REVIEWER_PERMISSIONS
                    reviewers[(kind, rid)] = perms
                except Exception:
                    continue
            elif ev.event_type in ("reviewer.permissions_updated", "reviewer.permissions_set"):
                try:
                    kind = str(ev.payload.get("reviewer_kind", "")).strip()  # type: ignore[attr-defined]
                    rid = str(ev.payload.get("reviewer_id", "")).strip()  # type: ignore[attr-defined]
                    perms_raw = ev.payload.get("permissions")  # type: ignore[attr-defined]
                    if not kind or not rid:
                        continue
                    if isinstance(perms_raw, (list, tuple, set, frozenset)):
                        perms = frozenset(str(p).strip() for p in perms_raw if isinstance(p, str) and str(p).strip())
                        perms = frozenset(p for p in perms if p in ALLOWED_PERMISSIONS)
                    else:
                        continue
                    reviewers[(kind, rid)] = perms
                except Exception:
                    continue
        return reviewers

    def can(self, actor: ActorRef, project_id: str, permission: ReviewerPermission) -> bool:
        """Check if actor has permission for project.

        Owner (project.created actor) can do all. Reviewer check is exact on kind/id
        (gateway channel ID reuse). Unknown project/reviewer -> False.

        Args:
            actor: who is acting (kind=platform/gateway, id=user id)
            project_id: project to check
            permission: one of ReviewerPermission literal

        Returns:
            True if allowed, False otherwise
        """
        if not isinstance(actor, ActorRef):
            raise ValueError("actor must be ActorRef")
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(permission, str) or not permission.strip():
            raise ValueError("permission must be non-empty string")
        perm = permission.strip()
        if perm not in ALLOWED_PERMISSIONS:
            # fail closed for unknown permission
            return False
        pid = project_id.strip()
        # owner check (exact kind/id after strip)
        owner = self._get_owner(pid)
        if owner is not None:
            if actor.kind.strip() == owner.kind.strip() and actor.id.strip() == owner.id.strip():
                return True
        # reviewer check
        reviewers = self._get_reviewers_map(pid)
        key = (actor.kind.strip(), actor.id.strip())
        perms = reviewers.get(key)
        if perms is None:
            return False
        return perm in perms
