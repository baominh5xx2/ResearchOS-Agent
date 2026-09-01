"""High-level ResearchTools facade — Plan02 Task3.

Narrow Hermes interface: delegates to ResearchRepository + DecisionService
without exposing raw sqlite connection. Enforces primary-session ownership
via ProjectSessions.can_commit before any canonical write.
"""

from __future__ import annotations

from typing import Mapping

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef
from researchos.domain.project import ProjectProjection
from researchos.orchestration.decisions import DecisionOutcome, DecisionService, PendingDecision
from researchos.orchestration.ownership import ProjectSessions


class ResearchTools:
    """High-level facade for primary chat.

    Args:
        repository: ResearchRepository at .researchos/research.db
        sessions: ProjectSessions owning primary id.
        actor: default ActorRef for calls that omit it.
    """

    def __init__(
        self,
        repository: ResearchRepository,
        sessions: ProjectSessions,
        actor: ActorRef | None = None,
    ) -> None:
        if not isinstance(repository, ResearchRepository):
            raise ValueError("repository must be ResearchRepository")
        if not isinstance(sessions, ProjectSessions):
            raise ValueError("sessions must be ProjectSessions")
        if actor is not None and not isinstance(actor, ActorRef):
            raise ValueError("actor must be ActorRef or None")
        # private only — no public connection/repository exposed
        self._repository = repository
        self._sessions = sessions
        self._actor = actor
        self._decisions = DecisionService(repository)

    def get_project(self, project_id: str) -> ProjectProjection:
        """Return materialized projection for project_id.

        Delegates to repository.project_view without exposing raw connection.
        """
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        # delegate — never expose self._repository.connection
        return self._repository.project_view(project_id.strip())

    def propose_hypothesis(
        self,
        project_id: str,
        hypothesis_text: str,
        actor: ActorRef | None = None,
        session_id: str | None = None,
    ) -> PendingDecision:
        """Propose a hypothesis decision.

        Enforces can_commit when session_id is provided.
        """
        if session_id is not None and not self._sessions.can_commit(session_id):
            raise ValueError("side chats cannot commit")
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(hypothesis_text, str) or not hypothesis_text.strip():
            raise ValueError("hypothesis_text must be non-empty string")
        eff_actor = actor or self._actor
        if eff_actor is None or not isinstance(eff_actor, ActorRef):
            raise ValueError("actor must be ActorRef")
        return self._decisions.propose(
            project_id.strip(),
            "hypothesis.propose",
            {"hypothesis_text": hypothesis_text.strip()},
            eff_actor,
        )

    def propose_experiment(
        self,
        project_id: str,
        experiment_config: Mapping[str, object],
        actor: ActorRef | None = None,
        session_id: str | None = None,
    ) -> PendingDecision:
        """Propose an experiment decision."""
        if session_id is not None and not self._sessions.can_commit(session_id):
            raise ValueError("side chats cannot commit")
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(experiment_config, Mapping):
            raise ValueError("experiment_config must be mapping")
        eff_actor = actor or self._actor
        if eff_actor is None or not isinstance(eff_actor, ActorRef):
            raise ValueError("actor must be ActorRef")
        # store config as plain dict for event payload
        payload = dict(experiment_config)
        return self._decisions.propose(
            project_id.strip(),
            "experiment.propose",
            {"experiment_config": payload},
            eff_actor,
        )

    def confirm_decision(
        self,
        decision_id: str,
        reply: str,
        actor: ActorRef | None = None,
        session_id: str | None = None,
    ) -> DecisionOutcome:
        """Confirm (or clarify/reject) a pending decision.

        Checks sessions.can_commit(session_id) first — side chats cannot commit.
        Otherwise delegates to DecisionService.confirm.
        """
        if session_id is not None and not self._sessions.can_commit(session_id):
            raise ValueError("side chats cannot commit")
        if not isinstance(decision_id, str) or not decision_id.strip():
            raise ValueError("decision_id must be non-empty string")
        if not isinstance(reply, str):
            raise ValueError("reply must be string")
        eff_actor = actor or self._actor
        if eff_actor is None or not isinstance(eff_actor, ActorRef):
            raise ValueError("actor must be ActorRef")
        return self._decisions.confirm(decision_id.strip(), reply, eff_actor)

__all__ = ["ResearchTools"]
