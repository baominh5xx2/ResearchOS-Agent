# ResearchOS 04: Local Execution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Execute approved Local experiments independently of the chat turn, normalize outputs, schedule resources, and perform bounded derived retries.

**Architecture:** The scheduler is a project-aware in-process Hermes service. The Local runner starts a child process inside the immutable worktree/environment, writes adapter output below `.researchos/runs`, and emits Research DB events. Existing scripts remain unchanged; `result.json` is the integration contract.

**Tech Stack:** Python, `subprocess`, `asyncio`, JSON, existing Hermes process lifecycle, pytest.

**Spec:** `docs/superpowers/specs/2026-09-01-researchos-hermes-design.md`

## Global Constraints

- Local jobs follow existing Hermes Desktop lifecycle; no new resident daemon.
- Local telemetry and artifacts remain functional without W&B or Hugging Face.
- The same run identity must reuse completed results and never launch duplicate compute.
- Existing runs are immutable; fixes create derived attempts.
- A failure chain stops after five automatic attempts and asks the user.

---

## File structure

| Path | Responsibility |
| --- | --- |
| `researchos/experiments/result.py` | Result JSON schema and file reader/writer. |
| `researchos/runners/base.py` | Runner contract and event callbacks. |
| `researchos/runners/local.py` | Local process execution and log capture. |
| `researchos/experiments/scheduler.py` | Priority queue, per-project limits, duplicate reuse. |
| `researchos/experiments/retry.py` | Derived-attempt/failure-chain policy. |

### Task 1: Establish `result.json` and runner contract

**Files:**
- Create: `researchos/experiments/result.py`
- Create: `researchos/runners/__init__.py`
- Create: `researchos/runners/base.py`
- Test: `tests/researchos/experiments/test_result.py`

**Interfaces:**
- Produces `RunRequest(run_id: str, project_id: str, session_id: str, worktree: Path, run_dir: Path, argv: Sequence[str], inputs: RunInputs, environment: Mapping[str, str])`.
- Produces `RemoteBundle(source_archive: Path, manifest_path: Path, config_path: Path, lockfiles: Sequence[Path], environment_manifest_hash: str)` and `RemoteStatus(state: str, detail: str = "")` for Plan 05.
- Produces `RunResult(status: Literal["completed", "failed", "interrupted"], metrics: Mapping[str, float], artifacts: Sequence[ArtifactRef], checkpoint: str | None, started_at: datetime, finished_at: datetime)`.
- Produces `RunResult.write(path: Path) -> None` and `RunResult.read(path: Path) -> RunResult`.
- Produces `ExperimentRunner.submit(request: RunRequest, observer: RunObserver) -> RunnerHandle`.

- [ ] **Step 1: Write a failing round-trip test**

```python
def test_result_round_trip_keeps_metrics_and_checkpoint(tmp_path: Path) -> None:
    result = RunResult.completed(metrics={"macro_f1": 0.81}, checkpoint="model.pt", artifacts=[])
    result.write(tmp_path / "result.json")
    assert RunResult.read(tmp_path / "result.json").metrics == {"macro_f1": 0.81}
```

- [ ] **Step 2: Run test to verify failure**

Run: `uv run pytest tests/researchos/experiments/test_result.py -q`

Expected: FAIL because `RunResult` does not exist.

- [ ] **Step 3: Implement strict result serialization**

Include schema version, status, metrics, artifacts, checkpoint, timestamps, runtime seconds, optional cost, and provenance. Reject non-finite metrics and paths outside the run directory when parsing artifacts.

- [ ] **Step 4: Run test**

Run: `uv run pytest tests/researchos/experiments/test_result.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/experiments/result.py researchos/runners tests/researchos/experiments/test_result.py
git commit -m "feat(researchos): define normalized runner results"
```

### Task 2: Implement the Local runner adapter

**Files:**
- Create: `researchos/runners/local.py`
- Test: `tests/researchos/runners/test_local.py`

**Interfaces:**
- Consumes `RunRequest`, `RunResult`, and `ExperimentRunner` from Task 1.
- Produces `LocalRunner.submit(request: RunRequest, observer: RunObserver) -> RunnerHandle`.

- [ ] **Step 1: Write a failing child-process integration test**

```python
def test_local_runner_captures_logs_and_synthesizes_failure_result(tmp_path: Path) -> None:
    request = make_request(tmp_path, [sys.executable, "-c", "import sys; print('hello'); sys.exit(3)"])
    result = LocalRunner().submit(request, NullObserver()).wait(timeout=10)
    assert result.status == "failed"
    assert (request.run_dir / "stdout.log").read_text().strip() == "hello"
    assert (request.run_dir / "result.json").exists()
```

- [ ] **Step 2: Run the test to verify failure**

Run: `uv run pytest tests/researchos/runners/test_local.py -q`

Expected: FAIL because `LocalRunner` does not exist.

- [ ] **Step 3: Implement process isolation and adapter output**

Create the run directory before process start. Run only from the immutable hypothesis worktree, write stdout and stderr incrementally, write `environment.json`, and accept a script-written `result.json` if it validates; otherwise synthesize a failed/interrupted result. Register the process with the existing Hermes process registry using the primary session ID.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/runners/test_local.py -q`

Expected: PASS for success, failure, interruption, and invalid script result.

- [ ] **Step 5: Commit**

```bash
git add researchos/runners/local.py tests/researchos/runners/test_local.py
git commit -m "feat(researchos): run local experiments with adapter output"
```

### Task 3: Add scheduler, duplicate reuse, and bounded retry chains

**Files:**
- Create: `researchos/experiments/scheduler.py`
- Create: `researchos/experiments/retry.py`
- Test: `tests/researchos/experiments/test_scheduler.py`
- Test: `tests/researchos/experiments/test_retry.py`

**Interfaces:**
- Produces `ExperimentPlan(experiment_id: str, hypothesis_id: str, priority: int, runner: str, request: RunRequest, inputs: RunInputs)`.
- Produces `ExperimentScheduler(repository: ResearchRepository, runners: Mapping[str, ExperimentRunner])` with `enqueue(plan: ExperimentPlan) -> ScheduleResult`, `pause(project_id: str) -> None`, and `resume(project_id: str) -> None`.
- Produces `RetryPolicy(max_attempts: int = 5).next_attempt(chain: FailureChain) -> RetryDecision`.

- [ ] **Step 1: Write failing reuse and retry-bound tests**

```python
def test_scheduler_reuses_completed_identity(scheduler: ExperimentScheduler, completed_plan: ExperimentPlan) -> None:
    assert scheduler.enqueue(completed_plan).status == "reused"

def test_retry_policy_requests_human_after_five_attempts() -> None:
    assert RetryPolicy().next_attempt(FailureChain(attempt_count=5)).status == "needs_human"
```

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/researchos/experiments/test_scheduler.py tests/researchos/experiments/test_retry.py -q`

Expected: FAIL because scheduler and retry policy do not exist.

- [ ] **Step 3: Implement queue and immutable events**

Use FIFO ordering within priority, one active Local run per configured local resource slot, and `experiment.reused`, `run.queued`, `run.started`, `run.finished`, and `run.failed` events. A retry must receive a new attempt ID and retain the prior attempt's ID as parent. At attempt five emit `failure_chain.exhausted` rather than launching work.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/experiments/test_scheduler.py tests/researchos/experiments/test_retry.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/experiments/scheduler.py researchos/experiments/retry.py tests/researchos/experiments
git commit -m "feat(researchos): schedule local experiments safely"
```
