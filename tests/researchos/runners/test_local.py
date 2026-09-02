"""TDD RED phase for Plan04 Task2 — Local runner adapter.

Covers brief verbatim plus additional edges:
- captures logs and synthesizes failure
- success case where script writes valid result.json and runner respects it
- interruption (process killed, expect interrupted)
- invalid result.json (malformed JSON) synthesizes failed
- run_dir creation before start
- environment.json written
- stdout/stderr incremental
- worktree isolation (run only from worktree)
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path
from typing import Sequence, Mapping

import pytest

from researchos.experiments.identity import RunInputs
from researchos.runners.base import RunRequest
from researchos.runners.local import LocalRunner


class NullObserver:
    def on_start(self, request: RunRequest) -> None:
        pass

    def on_progress(self, request: RunRequest, message: str) -> None:
        pass

    def on_complete(self, request: RunRequest, result) -> None:
        pass


class TrackingObserver:
    def __init__(self):
        self.starts = []
        self.progress = []
        self.completes = []

    def on_start(self, request: RunRequest) -> None:
        self.starts.append(request.run_id)

    def on_progress(self, request: RunRequest, message: str) -> None:
        self.progress.append(message)

    def on_complete(self, request: RunRequest, result) -> None:
        self.completes.append(result)


def make_request(tmp_path: Path, argv: Sequence[str], environment: Mapping[str, str] | None = None, worktree_sub: str = "worktree", run_id: str | None = None) -> RunRequest:
    worktree = tmp_path / worktree_sub
    worktree.mkdir(parents=True, exist_ok=True)
    if run_id is None:
        run_id = f"run-{uuid.uuid4().hex[:8]}"
    run_dir = tmp_path / ".researchos" / "runs" / run_id
    inputs = RunInputs(
        commit="abc123",
        manifest_hash="def456",
        config={"lr": 0.001},
        dataset_id="ds1",
        seed=42,
        runner="local",
        environment_hash="envhash",
    )
    return RunRequest(
        run_id=run_id,
        project_id="proj1",
        session_id="sess1",
        worktree=worktree,
        run_dir=run_dir,
        argv=list(argv),
        inputs=inputs,
        environment=dict(environment) if environment is not None else {},
    )


# --- Verbatim snippet from brief ---

def test_local_runner_captures_logs_and_synthesizes_failure_result(tmp_path: Path) -> None:
    request = make_request(tmp_path, [sys.executable, "-c", "import sys; print('hello'); sys.exit(3)"])
    result = LocalRunner().submit(request, NullObserver()).wait(timeout=10)
    assert result.status == "failed"
    assert (request.run_dir / "stdout.log").read_text(encoding="utf-8").strip() == "hello"
    assert (request.run_dir / "result.json").exists()


# --- Additional edges ---

def test_local_runner_success_respects_valid_result_json(tmp_path: Path) -> None:
    # Script that writes a valid result.json with completed status and metrics
    worktree = tmp_path / "worktree"
    worktree.mkdir(parents=True, exist_ok=True)
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    run_dir = tmp_path / ".researchos" / "runs" / run_id
    # Script: writes result.json with metrics, exits 0
    script = (
        "import json, pathlib, datetime; "
        "p=pathlib.Path(r'" + str(run_dir).replace('\\', '\\\\') + "') / 'result.json'; "
        "p.parent.mkdir(parents=True, exist_ok=True); "
        "data={'schema_version':1,'status':'completed','metrics':{'acc':0.99},'artifacts':[],'checkpoint':None,"
        "'started_at':'2026-09-01T00:00:00+00:00','finished_at':'2026-09-01T00:00:05+00:00','runtime_seconds':5.0,'cost':None,'provenance':None}; "
        "p.write_text(json.dumps(data), encoding='utf-8'); "
        "print('ok')"
    )
    request = make_request(tmp_path, [sys.executable, "-c", script], run_id=run_id)
    result = LocalRunner().submit(request, NullObserver()).wait(timeout=10)
    assert result.status == "completed"
    assert result.metrics == {"acc": 0.99}
    # stdout captured
    assert "ok" in (request.run_dir / "stdout.log").read_text(encoding="utf-8")
    # result.json respected (not overwritten)
    loaded = json.loads((request.run_dir / "result.json").read_text(encoding="utf-8"))
    assert loaded["metrics"] == {"acc": 0.99}


def test_local_runner_interruption_synthesizes_interrupted(tmp_path: Path) -> None:
    # Script sleeps 10s, we cancel after 0.3s
    request = make_request(tmp_path, [sys.executable, "-c", "import time; time.sleep(10)"])
    handle = LocalRunner().submit(request, NullObserver())
    # give process a moment to start
    time.sleep(0.3)
    assert handle.is_running is True
    handle.cancel()
    result = handle.wait(timeout=10)
    assert result.status == "interrupted"
    assert (request.run_dir / "result.json").exists()
    # ensure logs exist (may be empty)
    assert (request.run_dir / "stdout.log").exists()
    assert (request.run_dir / "stderr.log").exists()


def test_local_runner_invalid_result_json_synthesizes_failed(tmp_path: Path) -> None:
    worktree = tmp_path / "worktree"
    worktree.mkdir(parents=True, exist_ok=True)
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    run_dir = tmp_path / ".researchos" / "runs" / run_id
    script = (
        "import pathlib; "
        "p=pathlib.Path(r'" + str(run_dir).replace('\\', '\\\\') + "') / 'result.json'; "
        "p.parent.mkdir(parents=True, exist_ok=True); "
        "p.write_text('{ not valid json', encoding='utf-8'); "
        "print('bad json')"
    )
    request = make_request(tmp_path, [sys.executable, "-c", script], run_id=run_id)
    result = LocalRunner().submit(request, NullObserver()).wait(timeout=10)
    assert result.status == "failed"
    # stdout still captured
    assert "bad json" in (request.run_dir / "stdout.log").read_text(encoding="utf-8")
    # result.json exists and is now a valid synthesized failed result (overwritten)
    assert (request.run_dir / "result.json").exists()
    # must be parseable as failed
    import researchos.experiments.result as res_mod
    loaded = res_mod.RunResult.read(request.run_dir / "result.json")
    assert loaded.status == "failed"


def test_local_runner_creates_run_dir_before_start(tmp_path: Path) -> None:
    request = make_request(tmp_path, [sys.executable, "-c", "import time; time.sleep(0.5)"])
    assert not request.run_dir.exists()
    handle = LocalRunner().submit(request, NullObserver())
    # immediately after submit, run_dir must exist (mkdir -p before start)
    assert request.run_dir.exists()
    assert request.run_dir.is_dir()
    # also stdout.log should be created (maybe empty) before completion?
    # At least run_dir exists
    result = handle.wait(timeout=10)
    assert result.status in ("completed", "failed", "interrupted")


def test_local_runner_writes_environment_json(tmp_path: Path) -> None:
    env = {"FOO": "bar", "BAZ": "qux"}
    request = make_request(tmp_path, [sys.executable, "-c", "print('hi')"], environment=env)
    result = LocalRunner().submit(request, NullObserver()).wait(timeout=10)
    env_path = request.run_dir / "environment.json"
    assert env_path.exists()
    data = json.loads(env_path.read_text(encoding="utf-8"))
    # must contain environment dict
    # either top-level keys are env vars, or nested under "environment"
    if "environment" in data:
        assert data["environment"]["FOO"] == "bar"
        assert data["environment"]["BAZ"] == "qux"
    else:
        assert data.get("FOO") == "bar"
    # must contain python version info
    assert "python_version" in data or "pythonVersion" in data or "version" in str(data).lower()


def test_local_runner_stdout_stderr_incremental(tmp_path: Path) -> None:
    # Script prints to stdout and stderr with flush and sleeps, we test incremental capture via polling file size during execution
    script = (
        "import sys, time; "
        "print('out1', flush=True); print('err1', file=sys.stderr, flush=True); time.sleep(0.3); "
        "print('out2', flush=True); print('err2', file=sys.stderr, flush=True); time.sleep(0.3); "
        "print('out3', flush=True); print('err3', file=sys.stderr, flush=True)"
    )
    request = make_request(tmp_path, [sys.executable, "-c", script])
    handle = LocalRunner().submit(request, NullObserver())
    # Poll for incremental writes while running
    saw_partial = False
    for _ in range(20):
        time.sleep(0.15)
        stdout_path = request.run_dir / "stdout.log"
        stderr_path = request.run_dir / "stderr.log"
        if stdout_path.exists():
            content = stdout_path.read_text(encoding="utf-8")
            # if incremental, we should see intermediate state before completion (out1 but not yet out3)
            if "out1" in content and "out3" not in content:
                saw_partial = True
                break
        if not handle.is_running:
            break
    result = handle.wait(timeout=10)
    assert result.status in ("completed", "failed")
    # After completion, all lines must be present
    stdout_content = (request.run_dir / "stdout.log").read_text(encoding="utf-8")
    stderr_content = (request.run_dir / "stderr.log").read_text(encoding="utf-8")
    assert "out1" in stdout_content
    assert "out2" in stdout_content
    assert "out3" in stdout_content
    assert "err1" in stderr_content
    assert "err2" in stderr_content
    assert "err3" in stderr_content
    # If polling didn't catch partial due to fast execution, at least ensure incremental writing logic was used (we already tested file existence during run, so allow relaxed check)
    # But ideally saw_partial should be True; if runner buffers all at end, this will be False -> fail
    assert saw_partial, "stdout.log was not written incrementally (did not observe partial content before completion)"


def test_local_runner_worktree_isolation(tmp_path: Path) -> None:
    # Create a marker file only in worktree, ensure script sees it via cwd
    worktree = tmp_path / "worktree"
    worktree.mkdir(parents=True, exist_ok=True)
    (worktree / "marker.txt").write_text("secret123", encoding="utf-8")
    # Also create a different marker in tmp_path root to ensure we don't accidentally see repo root
    (tmp_path / "marker.txt").write_text("wrong", encoding="utf-8")
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    run_dir = tmp_path / ".researchos" / "runs" / run_id
    # Script reads marker.txt via relative path and prints cwd
    script = (
        "import pathlib, os; "
        "print(os.getcwd(), flush=True); "
        "print(pathlib.Path('marker.txt').read_text(encoding='utf-8').strip(), flush=True) if pathlib.Path('marker.txt').exists() else print('missing', flush=True)"
    )
    # Use make_request but ensure worktree is the one we prepared
    inputs = RunInputs(
        commit="abc123",
        manifest_hash="def456",
        config={"lr": 0.001},
        dataset_id="ds1",
        seed=42,
        runner="local",
        environment_hash="envhash",
    )
    request = RunRequest(
        run_id=run_id,
        project_id="proj1",
        session_id="sess1",
        worktree=worktree,
        run_dir=run_dir,
        argv=[sys.executable, "-c", script],
        inputs=inputs,
        environment={},
    )
    result = LocalRunner().submit(request, NullObserver()).wait(timeout=10)
    stdout = (request.run_dir / "stdout.log").read_text(encoding="utf-8")
    # cwd should be worktree
    assert str(worktree) in stdout or str(worktree.resolve()) in stdout
    # marker content should be from worktree, not tmp_path root
    assert "secret123" in stdout
    assert "wrong" not in stdout
    # ensure result synthesized (since no result.json written) -> failed? But script exit 0 with no result => synthesizes failed per spec? Could also be completed? Check status is completed or failed but not missing
    assert result.status in ("completed", "failed")
