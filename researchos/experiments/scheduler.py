"""Scheduler, duplicate reuse, and bounded queue — Plan04 Task3.

Implements:
- ExperimentPlan (frozen slots)
- ScheduleResult (frozen slots)
- ExperimentScheduler with enqueue, pause, resume, FIFO within priority,
  one active Local run per slot, immutable events.

Events emitted:
- run.queued, run.started, run.failed
- experiment.reused (when identity already completed)
- failure_chain.exhausted is handled in retry.py, not here

Reuse detection: scans repository events for run.finished with same
inputs.identity() (payload key "identity").

Pause/resume: in-memory set of paused project_ids; paused enqueues are
queued without launch; resume drains queue.

Queue: priority FIFO — higher priority first, FIFO within same priority via
sequence counter. Only one active run per max_concurrent slot.

Local jobs follow Desktop lifecycle (no daemon) — handled by LocalRunner.
Scheduler tracks active handles and ensures concurrency limit.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent
from researchos.experiments.identity import RunInputs
from researchos.runners.base import ExperimentRunner, RunnerHandle, RunRequest


_ACTOR = ActorRef(kind="hermes", id="scheduler")


@dataclass(frozen=True, slots=True)
class ExperimentPlan:
    """Immutable experiment plan for scheduling.

    Attributes:
        experiment_id: unique experiment identifier
        hypothesis_id: owning hypothesis
        priority: integer priority (higher runs first)
        runner: runner name (local/modal/colab)
        request: RunRequest with immutable commit/worktree/run_dir
        inputs: RunInputs for identity (code+config+dataset+seed+env)
    """

    experiment_id: str
    hypothesis_id: str
    priority: int
    runner: str
    request: RunRequest
    inputs: RunInputs

    def __post_init__(self) -> None:
        if not isinstance(self.experiment_id, str) or not self.experiment_id.strip():
            raise ValueError("experiment_id must be non-empty string")
        if not isinstance(self.hypothesis_id, str) or not self.hypothesis_id.strip():
            raise ValueError("hypothesis_id must be non-empty string")
        if not isinstance(self.priority, int) or isinstance(self.priority, bool):
            raise ValueError("priority must be int")
        if not isinstance(self.runner, str) or not self.runner.strip():
            raise ValueError("runner must be non-empty string")
        if not isinstance(self.request, RunRequest):
            raise ValueError("request must be RunRequest")
        if not isinstance(self.inputs, RunInputs):
            raise ValueError("inputs must be RunInputs")


@dataclass(frozen=True, slots=True)
class ScheduleResult:
    """Result of enqueue."""

    status: str  # reused|queued|started|failed
    experiment_id: str
    reason: str | None = None
    handle: RunnerHandle | None = None

    def __post_init__(self) -> None:
        if self.status not in ("reused", "queued", "started", "failed"):
            raise ValueError(f"invalid status: {self.status}")
        if not isinstance(self.experiment_id, str) or not self.experiment_id.strip():
            raise ValueError("experiment_id must be non-empty string")


class ExperimentScheduler:
    """Queue with priority FIFO, concurrency limit, and duplicate reuse.

    Args:
        repository: ResearchRepository for event log
        runners: mapping runner name -> ExperimentRunner
        max_concurrent: maximum active runs (local resource slots)
    """

    def __init__(
        self,
        repository: ResearchRepository,
        runners: Mapping[str, ExperimentRunner],
        max_concurrent: int = 1,
    ) -> None:
        if not isinstance(max_concurrent, int) or isinstance(max_concurrent, bool):
            raise ValueError("max_concurrent must be int")
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >=1")
        self.repository: ResearchRepository = repository
        self.runners: dict[str, ExperimentRunner] = dict(runners)
        self.max_concurrent: int = max_concurrent
        self._active: dict[str, RunnerHandle] = {}
        self._queue: list[tuple[int, int, ExperimentPlan]] = []
        self._seq: int = 0
        self._paused: set[str] = set()
        self._lock = threading.Lock()

    # -- Pause / Resume --

    def pause(self, project_id: str) -> None:
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        self._paused.add(project_id.strip())

    def resume(self, project_id: str) -> None:
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        self._paused.discard(project_id.strip())
        self._drain_queue()

    # -- Core logic --

    def _is_completed_identity(self, project_id: str, identity: str) -> bool:
        try:
            events = self.repository.events(project_id)
        except Exception:
            return False
        for ev in events:
            if ev.event_type not in ("run.finished", "run.completed", "run.succeeded", "run.success"):
                continue
            try:
                payload = ev.payload
                # Direct identity match
                if payload.get("identity") == identity:  # type: ignore[union-attr]
                    status = payload.get("status")  # type: ignore[union-attr]
                    if status is None or status in ("completed", "finished", "success", "succeeded", "done"):
                        return True
                # Alternate keys
                for alt_key in ("inputs_identity", "run_identity", "experiment_identity", "reused_identity"):
                    try:
                        if payload.get(alt_key) == identity:  # type: ignore[union-attr]
                            return True
                    except Exception:
                        continue
            except Exception:
                continue
        return False

    def _emit(self, project_id: str, event_type: str, payload: dict[str, Any]) -> None:
        # Ensure payload non-empty and JSON serializable
        if not payload:
            payload = {"_": True}
        evt = ResearchEvent.create(project_id, event_type, payload, _ACTOR)
        self.repository.append(evt)

    def _drain_queue(self) -> None:
        while True:
            with self._lock:
                if len(self._active) >= self.max_concurrent:
                    break
                if not self._queue:
                    break
                # Find first non-paused in priority order
                # Queue is already sorted by (-priority, seq)
                idx: int | None = None
                for i, (_, _, plan) in enumerate(self._queue):
                    if plan.request.project_id not in self._paused:
                        idx = i
                        break
                if idx is None:
                    break
                _, _, plan = self._queue.pop(idx)
            # Launch outside lock
            project_id = plan.request.project_id
            identity = plan.inputs.identity()
            runner = self.runners.get(plan.runner)
            if runner is None:
                try:
                    self._emit(
                        project_id,
                        "run.failed",
                        {
                            "identity": identity,
                            "experiment_id": plan.experiment_id,
                            "reason": f"runner not found: {plan.runner}",
                        },
                    )
                except Exception:
                    pass
                continue
            try:
                handle = runner.submit(plan.request, observer=None)
                with self._lock:
                    self._active[plan.experiment_id] = handle
                try:
                    self._emit(
                        project_id,
                        "run.started",
                        {
                            "identity": identity,
                            "experiment_id": plan.experiment_id,
                            "run_id": plan.request.run_id,
                            "status": "started",
                        },
                    )
                except Exception:
                    pass
            except Exception as exc:
                try:
                    self._emit(
                        project_id,
                        "run.failed",
                        {
                            "identity": identity,
                            "experiment_id": plan.experiment_id,
                            "reason": str(exc),
                        },
                    )
                except Exception:
                    pass
                continue

    def enqueue(self, plan: ExperimentPlan) -> ScheduleResult:
        if not isinstance(plan, ExperimentPlan):
            raise ValueError("plan must be ExperimentPlan")
        project_id = plan.request.project_id
        identity = plan.inputs.identity()

        # 1. Reuse check — identical completed run is reused, not launched.
        if self._is_completed_identity(project_id, identity):
            try:
                self._emit(
                    project_id,
                    "experiment.reused",
                    {
                        "identity": identity,
                        "experiment_id": plan.experiment_id,
                        "hypothesis_id": plan.hypothesis_id,
                        "runner": plan.runner,
                        "reason": "duplicate_identity",
                        "reused_identity": identity,
                    },
                )
            except Exception:
                pass
            return ScheduleResult(status="reused", experiment_id=plan.experiment_id)

        # 2. Paused check
        if project_id in self._paused:
            with self._lock:
                self._queue.append((-plan.priority, self._seq, plan))
                self._seq += 1
                self._queue.sort(key=lambda x: (x[0], x[1]))
            try:
                self._emit(
                    project_id,
                    "run.queued",
                    {
                        "identity": identity,
                        "experiment_id": plan.experiment_id,
                        "priority": plan.priority,
                        "status": "queued",
                        "paused": True,
                    },
                )
            except Exception:
                pass
            return ScheduleResult(status="queued", experiment_id=plan.experiment_id)

        # 3. Capacity check
        with self._lock:
            active_count = len(self._active)
        if active_count < self.max_concurrent:
            runner = self.runners.get(plan.runner)
            if runner is None:
                try:
                    self._emit(
                        project_id,
                        "run.failed",
                        {
                            "identity": identity,
                            "experiment_id": plan.experiment_id,
                            "reason": f"runner not found: {plan.runner}",
                        },
                    )
                except Exception:
                    pass
                return ScheduleResult(status="failed", experiment_id=plan.experiment_id, reason="runner not found")
            # Emit queued then started for traceability
            try:
                self._emit(
                    project_id,
                    "run.queued",
                    {
                        "identity": identity,
                        "experiment_id": plan.experiment_id,
                        "priority": plan.priority,
                        "status": "queued",
                    },
                )
            except Exception:
                pass
            try:
                handle = runner.submit(plan.request, observer=None)
                with self._lock:
                    self._active[plan.experiment_id] = handle
                try:
                    self._emit(
                        project_id,
                        "run.started",
                        {
                            "identity": identity,
                            "experiment_id": plan.experiment_id,
                            "run_id": plan.request.run_id,
                            "status": "started",
                        },
                    )
                except Exception:
                    pass
                return ScheduleResult(status="started", experiment_id=plan.experiment_id, handle=handle)
            except Exception as exc:
                try:
                    self._emit(
                        project_id,
                        "run.failed",
                        {
                            "identity": identity,
                            "experiment_id": plan.experiment_id,
                            "reason": str(exc),
                        },
                    )
                except Exception:
                    pass
                return ScheduleResult(status="failed", experiment_id=plan.experiment_id, reason=str(exc))
        else:
            # Queue — FIFO within priority via seq
            with self._lock:
                self._queue.append((-plan.priority, self._seq, plan))
                self._seq += 1
                self._queue.sort(key=lambda x: (x[0], x[1]))
            try:
                self._emit(
                    project_id,
                    "run.queued",
                    {
                        "identity": identity,
                        "experiment_id": plan.experiment_id,
                        "priority": plan.priority,
                        "status": "queued",
                    },
                )
            except Exception:
                pass
            return ScheduleResult(status="queued", experiment_id=plan.experiment_id)

    # -- Helpers for tests / lifecycle --

    def poll_completed(self) -> list[str]:
        """Remove handles that are no longer running and drain queue.

        Returns list of experiment_ids that completed.
        """
        completed: list[str] = []
        with self._lock:
            still_active: dict[str, RunnerHandle] = {}
            for exp_id, handle in self._active.items():
                try:
                    if getattr(handle, "is_running", False):
                        # property or bool
                        is_running = handle.is_running if isinstance(handle.is_running, bool) else handle.is_running()  # type: ignore
                        if is_running:
                            still_active[exp_id] = handle
                            continue
                    # Check via poll style
                    else:
                        # if is_running is property returning bool, already handled
                        # if it's False, it's completed
                        pass
                except Exception:
                    pass
                # If we reach here, consider completed
                completed.append(exp_id)
            self._active = still_active
        if completed:
            self._drain_queue()
        return completed

    def active_count(self) -> int:
        with self._lock:
            return len(self._active)

    def queued_count(self) -> int:
        with self._lock:
            return len(self._queue)
