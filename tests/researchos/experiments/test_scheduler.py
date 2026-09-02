"""TDD RED phase for Plan04 Task3 — scheduler, duplicate reuse, bounded queue.

Covers brief verbatim plus additional edges:
- reuses completed identity (emits experiment.reused, no new submit)
- priority FIFO and concurrency limit
- pause/resume
- FIFO within same priority
"""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent
from researchos.experiments.identity import RunInputs
from researchos.experiments.scheduler import ExperimentPlan, ExperimentScheduler, ScheduleResult
from researchos.runners.base import ExperimentRunner, RunnerHandle, RunObserver, RunRequest
from researchos.experiments.result import RunResult

ACTOR = ActorRef(kind="desktop", id="owner")


def _make_inputs(runner: str = "local", commit: str = "abc123") -> RunInputs:
    return RunInputs(
        commit=commit,
        manifest_hash="def456",
        config={"lr": 0.001},
        dataset_id="ds1",
        seed=42,
        runner=runner,
        environment_hash="envhash",
    )


def _make_request(tmp_path: Path, run_id: str, project_id: str, inputs: RunInputs, worktree_sub: str | None = None) -> RunRequest:
    if worktree_sub is None:
        worktree = tmp_path / f"wt-{run_id}"
    else:
        worktree = tmp_path / worktree_sub
    worktree.mkdir(parents=True, exist_ok=True)
    run_dir = tmp_path / ".researchos" / "runs" / run_id
    return RunRequest(
        run_id=run_id,
        project_id=project_id,
        session_id="sess-1",
        worktree=worktree,
        run_dir=run_dir,
        argv=["python", "-c", "print('hi')"],
        inputs=inputs,
        environment={},
    )


def _make_plan(tmp_path: Path, experiment_id: str, hypothesis_id: str, priority: int, project_id: str, runner: str = "local", commit: str = "abc123") -> ExperimentPlan:
    inputs = _make_inputs(runner=runner, commit=commit)
    request = _make_request(tmp_path, run_id=f"run-{experiment_id}", project_id=project_id, inputs=inputs)
    return ExperimentPlan(
        experiment_id=experiment_id,
        hypothesis_id=hypothesis_id,
        priority=priority,
        runner=runner,
        request=request,
        inputs=inputs,
    )


class FakeHandle(RunnerHandle):
    def __init__(self, request: RunRequest):
        self._request = request
        self._running = True

    @property
    def is_running(self) -> bool:
        return self._running

    def wait(self, timeout: float | None = None) -> RunResult:
        self._running = False
        return RunResult.completed(metrics={}, artifacts=[])

    def cancel(self) -> None:
        self._running = False


class FakeRunner(ExperimentRunner):
    def __init__(self):
        self.submit_calls: list[RunRequest] = []
        self.handles: list[FakeHandle] = []

    def submit(self, request: RunRequest, observer: RunObserver | None = None) -> RunnerHandle:  # type: ignore[override]
        self.submit_calls.append(request)
        h = FakeHandle(request)
        self.handles.append(h)
        return h


# --- Fixtures for verbatim test ---

@pytest.fixture
def repository(tmp_path: Path) -> ResearchRepository:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("proj-1", "project.created", {"question": "Q", "primary_session_id": "s1"}, ACTOR))
    return repo


@pytest.fixture
def fake_runner() -> FakeRunner:
    return FakeRunner()


@pytest.fixture
def scheduler(repository: ResearchRepository, fake_runner: FakeRunner) -> ExperimentScheduler:
    return ExperimentScheduler(repository=repository, runners={"local": fake_runner}, max_concurrent=1)


@pytest.fixture
def completed_plan(tmp_path: Path, repository: ResearchRepository) -> ExperimentPlan:
    # Use same project_id as repository fixture's project to allow reuse detection
    # Note: tmp_path here is the test function's tmp_path; repository fixture also uses same tmp_path?
    # To ensure single repository, we recreate plan using repository's path parent.
    # However pytest gives each fixture its own tmp_path proxy that resolves to same per-test temp dir,
    # so repository.path.parent == tmp_path.
    # We need to ensure project exists — repository fixture already created proj-1.
    # Create plan with proj-1 and persist run.finished with same identity.
    # We need to derive tmp_path from repository.path
    base_tmp = repository.path.parent.parent  # .researchos -> tmp_path
    # fallback if structure different
    if not base_tmp.exists():
        base_tmp = Path(tmp_path)
    # Use tmp_path directly (pytest provides same object to test)
    # To avoid mismatched paths, just use repository.path.parent
    actual_tmp = repository.path.parent
    # actual_tmp is .../tmpXXX/.researchos ; parent is tmpXXX
    # Use that parent for worktree creation
    tmp_root = actual_tmp.parent if actual_tmp.name == ".researchos" else actual_tmp
    plan = _make_plan(tmp_root, experiment_id="exp-completed", hypothesis_id="hyp-1", priority=5, project_id="proj-1")
    # Persist completed run with same identity
    identity = plan.inputs.identity()
    repository.append(
        ResearchEvent.create(
            "proj-1",
            "run.finished",
            {"identity": identity, "experiment_id": plan.experiment_id, "status": "completed", "run_id": plan.request.run_id},
            ACTOR,
        )
    )
    return plan


# --- Verbatim snippet from brief ---

def test_scheduler_reuses_completed_identity(scheduler: ExperimentScheduler, completed_plan: ExperimentPlan) -> None:
    assert scheduler.enqueue(completed_plan).status == "reused"


# --- Additional edges ---

def test_scheduler_reuses_completed_identity_no_submit_and_emits_event(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("proj-reuse", "project.created", {"question": "Q", "primary_session_id": "s1"}, ACTOR))
    runner = FakeRunner()
    sched = ExperimentScheduler(repository=repo, runners={"local": runner}, max_concurrent=1)
    plan = _make_plan(tmp_path, experiment_id="exp-1", hypothesis_id="hyp-1", priority=5, project_id="proj-reuse")
    identity = plan.inputs.identity()
    # Persist completed identity
    repo.append(
        ResearchEvent.create(
            "proj-reuse",
            "run.finished",
            {"identity": identity, "experiment_id": "exp-0", "status": "completed"},
            ACTOR,
        )
    )
    result = sched.enqueue(plan)
    assert result.status == "reused"
    assert len(runner.submit_calls) == 0, "reused should not launch new run"
    events = repo.events("proj-reuse")
    reused_events = [e for e in events if e.event_type == "experiment.reused"]
    assert len(reused_events) >= 1, "must emit experiment.reused event"
    last = reused_events[-1]
    assert last.payload.get("identity") == identity or last.payload.get("inputs_identity") == identity or last.payload.get("reused_identity") == identity


def test_scheduler_queues_and_runs_with_priority_FIFO(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("proj-q", "project.created", {"question": "Q", "primary_session_id": "s1"}, ACTOR))
    runner = FakeRunner()
    sched = ExperimentScheduler(repository=repo, runners={"local": runner}, max_concurrent=1)

    plan_high = _make_plan(tmp_path, experiment_id="exp-high", hypothesis_id="hyp-1", priority=10, project_id="proj-q", commit="c1")
    plan_low = _make_plan(tmp_path, experiment_id="exp-low", hypothesis_id="hyp-1", priority=1, project_id="proj-q", commit="c2")
    plan_mid = _make_plan(tmp_path, experiment_id="exp-mid", hypothesis_id="hyp-1", priority=5, project_id="proj-q", commit="c3")

    r_high = sched.enqueue(plan_high)
    assert r_high.status == "started"
    assert len(runner.submit_calls) == 1
    assert len(sched._active) == 1  # type: ignore[attr-defined]

    r_low = sched.enqueue(plan_low)
    assert r_low.status == "queued"
    assert len(runner.submit_calls) == 1, "second enqueue must wait when concurrency=1"
    r_mid = sched.enqueue(plan_mid)
    assert r_mid.status == "queued"

    # Only one active, two queued
    assert len(sched._active) == 1  # type: ignore[attr-defined]
    assert len(sched._queue) == 2  # type: ignore[attr-defined]

    # Queue must be priority ordered: mid (5) before low (1)
    # _queue stores (-priority, seq, plan)
    q = sched._queue  # type: ignore[attr-defined]
    # sort as scheduler does (already sorted on insert)
    # Check first queued is mid
    first_queued_plan = q[0][2] if isinstance(q[0], tuple) else q[0]
    # Handle tuple case
    if isinstance(first_queued_plan, tuple):
        # In case of tuple nesting confusion, unwrap
        first_queued_plan = q[0][2]
    else:
        first_queued_plan = q[0][2]  # type: ignore[index]
    assert first_queued_plan.experiment_id == "exp-mid"
    second_queued_plan = q[1][2]  # type: ignore[index]
    assert second_queued_plan.experiment_id == "exp-low"

    # Events emitted: queued and started
    events = repo.events("proj-q")
    types = [e.event_type for e in events]
    assert "run.queued" in types
    assert "run.started" in types


def test_scheduler_fifo_within_same_priority(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("proj-fifo", "project.created", {"question": "Q", "primary_session_id": "s1"}, ACTOR))
    runner = FakeRunner()
    sched = ExperimentScheduler(repository=repo, runners={"local": runner}, max_concurrent=1)

    plan_a = _make_plan(tmp_path, experiment_id="exp-a", hypothesis_id="hyp-1", priority=5, project_id="proj-fifo", commit="c-a")
    plan_b = _make_plan(tmp_path, experiment_id="exp-b", hypothesis_id="hyp-1", priority=5, project_id="proj-fifo", commit="c-b")
    plan_c = _make_plan(tmp_path, experiment_id="exp-c", hypothesis_id="hyp-1", priority=5, project_id="proj-fifo", commit="c-c")

    # Fill slot
    blocker = _make_plan(tmp_path, experiment_id="exp-block", hypothesis_id="hyp-1", priority=10, project_id="proj-fifo", commit="c-block")
    r_block = sched.enqueue(blocker)
    assert r_block.status == "started"

    r_a = sched.enqueue(plan_a)
    r_b = sched.enqueue(plan_b)
    r_c = sched.enqueue(plan_c)
    assert r_a.status == "queued"
    assert r_b.status == "queued"
    assert r_c.status == "queued"

    q = sched._queue  # type: ignore[attr-defined]
    assert len(q) == 3
    # FIFO within same priority: a before b before c
    assert q[0][2].experiment_id == "exp-a"  # type: ignore[index]
    assert q[1][2].experiment_id == "exp-b"  # type: ignore[index]
    assert q[2][2].experiment_id == "exp-c"  # type: ignore[index]


def test_scheduler_pause_resume(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("proj-pause", "project.created", {"question": "Q", "primary_session_id": "s1"}, ACTOR))
    runner = FakeRunner()
    sched = ExperimentScheduler(repository=repo, runners={"local": runner}, max_concurrent=1)

    sched.pause("proj-pause")
    plan = _make_plan(tmp_path, experiment_id="exp-paused", hypothesis_id="hyp-1", priority=5, project_id="proj-pause")
    result = sched.enqueue(plan)
    assert result.status == "queued", "paused project should queue not start"
    assert len(runner.submit_calls) == 0
    # At this point active should be 0, queue 1
    assert len(sched._active) == 0  # type: ignore[attr-defined]
    assert len(sched._queue) == 1  # type: ignore[attr-defined]

    sched.resume("proj-pause")
    # After resume, queued should be drained and launched
    assert len(runner.submit_calls) == 1
    assert len(sched._active) == 1  # type: ignore[attr-defined]
    assert len(sched._queue) == 0  # type: ignore[attr-defined]
    events = repo.events("proj-pause")
    assert any(e.event_type == "run.started" for e in events)


def test_scheduler_one_active_per_slot_concurrency(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("proj-conc", "project.created", {"question": "Q", "primary_session_id": "s1"}, ACTOR))
    runner = FakeRunner()
    sched = ExperimentScheduler(repository=repo, runners={"local": runner}, max_concurrent=1)

    p1 = _make_plan(tmp_path, experiment_id="exp-1", hypothesis_id="hyp-1", priority=5, project_id="proj-conc", commit="c1")
    p2 = _make_plan(tmp_path, experiment_id="exp-2", hypothesis_id="hyp-1", priority=5, project_id="proj-conc", commit="c2")
    r1 = sched.enqueue(p1)
    r2 = sched.enqueue(p2)
    assert r1.status == "started"
    assert r2.status == "queued"
    assert len(sched._active) == 1  # type: ignore[attr-defined]
    # Ensure no more than max_concurrent active
    p3 = _make_plan(tmp_path, experiment_id="exp-3", hypothesis_id="hyp-1", priority=5, project_id="proj-conc", commit="c3")
    r3 = sched.enqueue(p3)
    assert r3.status == "queued"
    assert len(sched._active) == 1  # type: ignore[attr-defined]
