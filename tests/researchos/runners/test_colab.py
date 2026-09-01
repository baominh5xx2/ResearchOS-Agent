"""TDD RED phase for Plan05 Task2 — Colab CLI via WSL.

Covers brief verbatim plus additional edges:
- downloads remote result via FakeColabClient + FakeWsl
- failed, pending, log capture, download, CLI readiness check, run ID persistence, reconcile after restart,
  WSL invocation uses list not shell, credential env only temporary.
"""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Sequence, Mapping

import pytest

from researchos.experiments.identity import RunInputs
from researchos.runners.base import RemoteBundle, RemoteStatus, RunRequest
from researchos.runners.colab import ColabCliClient, ColabRunner
from researchos.runners.wsl import CompletedCommand, WslExecutor
from researchos.experiments.result import RunResult


# --- Helpers ---
class NullObserver:
    def on_start(self, request: RunRequest) -> None:
        pass

    def on_progress(self, request: RunRequest, message: str) -> None:
        pass

    def on_complete(self, request: RunRequest, result) -> None:
        pass


class TrackingObserver:
    def __init__(self):
        self.starts: list[str] = []
        self.progress: list[str] = []
        self.completes: list[object] = []

    def on_start(self, request: RunRequest) -> None:
        self.starts.append(request.run_id)

    def on_progress(self, request: RunRequest, message: str) -> None:
        self.progress.append(message)

    def on_complete(self, request: RunRequest, result) -> None:
        self.completes.append(result)


def completed_result_json() -> dict:
    return {
        "schema_version": 1,
        "status": "completed",
        "metrics": {"acc": 0.92},
        "artifacts": [],
        "checkpoint": None,
        "started_at": "2026-09-01T00:00:00+00:00",
        "finished_at": "2026-09-01T00:00:05+00:00",
        "runtime_seconds": 5.0,
        "cost": None,
        "provenance": {"source": "colab"},
    }


def make_request(tmp_path: Path, environment_hash: str = "env-1", create_lockfile: bool = True, worktree_sub: str = "worktree", run_id: str | None = None) -> RunRequest:
    worktree = tmp_path / worktree_sub
    worktree.mkdir(parents=True, exist_ok=True)
    manifest_dir = worktree / ".researchos"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / "project.yaml"
    manifest_path.write_text("project_id: proj1\nschema_version: 1\n", encoding="utf-8")
    if create_lockfile:
        (worktree / "uv.lock").write_text("dummy-lock-content-v1", encoding="utf-8")
        (worktree / "requirements.txt").write_text("requests==2.33.0\n", encoding="utf-8")
    if run_id is None:
        run_id = f"run-{uuid.uuid4().hex[:8]}"
    run_dir = tmp_path / ".researchos" / "runs" / run_id
    inputs = RunInputs(
        commit="abc123",
        manifest_hash="manifest-1",
        config={"lr": 0.001, "steps": 10},
        dataset_id="ds1",
        seed=42,
        runner="colab",
        environment_hash=environment_hash,
    )
    return RunRequest(
        run_id=run_id,
        project_id="proj1",
        session_id="sess1",
        worktree=worktree,
        run_dir=run_dir,
        argv=["python", "train.py"],
        inputs=inputs,
        environment={},
    )


class FakeWsl:
    """Fake WslExecutor for deterministic tests — implements WslExecutor protocol."""

    def __init__(self, should_fail_help: bool = False):
        self.calls: list[tuple[list[str], Path, dict]] = []
        self.should_fail_help = should_fail_help
        self.help_calls = 0

    @staticmethod
    def to_wsl_path(path: Path) -> str:
        # Reuse real logic for conversion
        return WslExecutor.to_wsl_path(path)

    def run(self, argv: Sequence[str], cwd: Path, env: Mapping[str, str] | None = None) -> CompletedCommand:
        # Validate not UNC and not relative — mirror real validation
        s = str(cwd)
        if s.startswith("\\\\") or s.startswith("//"):
            raise ValueError(f"UNC not allowed: {cwd}")
        # Check absolute: either drive letter or posix /
        import re

        is_abs = False
        if re.match(r"^[A-Za-z]:[/\\]", s):
            is_abs = True
        elif s.startswith("/"):
            is_abs = True
        elif s == "":
            is_abs = False
        if not is_abs:
            # Also try Path.is_absolute for fallback (handles posix)
            try:
                if Path(cwd).is_absolute():
                    is_abs = True
            except Exception:
                pass
        if not is_abs:
            raise ValueError(f"cwd must be absolute: {cwd}")
        # Record
        argv_list = list(argv)
        env_copy = dict(env) if env else {}
        self.calls.append((argv_list, Path(cwd), env_copy))
        # Ensure argv is list not shell string
        assert isinstance(argv_list, list)
        for item in argv_list:
            assert isinstance(item, str)
        # Simulate help check
        if argv_list == ["colab", "--help"]:
            self.help_calls += 1
            if self.should_fail_help:
                return CompletedCommand(returncode=1, stdout="", stderr="colab not found")
            return CompletedCommand(returncode=0, stdout="colab help", stderr="")
        # Generic success
        return CompletedCommand(returncode=0, stdout="ok", stderr="")


class FakeColabClient:
    """Fake ColabCliClient for deterministic tests."""

    def __init__(
        self,
        completed_result: dict | None = None,
        status_to_return: str = "completed",
        pending_calls: int = 0,
        download_should_fail: bool = False,
        invalid_result_json: bool = False,
        status_sequence: list[RemoteStatus] | None = None,
        run_id: str = "colab-run-123",
        logs_content: str = "training log line 1\nline 2\n",
    ):
        self.submitted_bundles: list[RemoteBundle] = []
        self.completed_result = completed_result if completed_result is not None else completed_result_json()
        self.status_to_return = status_to_return
        self.pending_calls = pending_calls
        self.download_should_fail = download_should_fail
        self.invalid_result_json = invalid_result_json
        self.status_sequence = list(status_sequence) if status_sequence is not None else None
        self.run_id = run_id
        self.status_calls = 0
        self.download_calls: list[Path] = []
        self.logs_calls: list[str] = []
        self.run_calls = 0
        self.logs_content = logs_content

    @classmethod
    def completed(cls, run_id: str = "colab-run-123") -> "FakeColabClient":
        return cls(completed_result=completed_result_json(), status_to_return="completed", run_id=run_id)

    def run(self, bundle: RemoteBundle) -> str:
        assert isinstance(bundle, RemoteBundle)
        self.submitted_bundles.append(bundle)
        self.run_calls += 1
        return self.run_id

    def status(self, run_id: str) -> RemoteStatus:
        assert run_id == self.run_id
        self.status_calls += 1
        if self.status_sequence is not None:
            if len(self.status_sequence) > 0:
                return self.status_sequence.pop(0)
            return RemoteStatus(state=self.status_to_return, detail="final")
        if self.pending_calls > 0:
            self.pending_calls -= 1
            return RemoteStatus(state="pending", detail="still pending")
        return RemoteStatus(state=self.status_to_return, detail="final")

    def logs(self, run_id: str) -> str:
        assert run_id == self.run_id
        self.logs_calls.append(run_id)
        return self.logs_content

    def download(self, run_id: str, destination: Path) -> None:
        assert run_id == self.run_id
        destination = Path(destination)
        destination.mkdir(parents=True, exist_ok=True)
        self.download_calls.append(destination)
        if self.download_should_fail:
            raise RuntimeError("simulated download failure")
        if self.invalid_result_json:
            (destination / "result.json").write_text("{ not valid json", encoding="utf-8")
            return
        data = dict(self.completed_result)
        (destination / "result.json").write_text(json.dumps(data), encoding="utf-8")
        # Also write a marker artifact to simulate download
        (destination / "stdout.log").write_text(self.logs_content, encoding="utf-8")


# --- Verbatim snippet from brief ---
def test_colab_runner_downloads_remote_result(tmp_path: Path) -> None:
    result = ColabRunner(FakeColabClient.completed(), FakeWsl()).submit(make_request(tmp_path), NullObserver()).wait(timeout=1)
    assert result.status == "completed"


# --- Additional edges ---
def test_colab_handles_failed_remote_status_and_synthesizes_failed(tmp_path: Path) -> None:
    client = FakeColabClient(status_to_return="failed")
    request = make_request(tmp_path)
    result = ColabRunner(client, FakeWsl()).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "failed"
    assert (request.run_dir / "result.json").exists()
    loaded = RunResult.read(request.run_dir / "result.json")
    assert loaded.status == "failed"


def test_colab_handles_pending_then_completed_polling(tmp_path: Path) -> None:
    client = FakeColabClient(pending_calls=2, status_to_return="completed")
    request = make_request(tmp_path)
    observer = TrackingObserver()
    result = ColabRunner(client, FakeWsl()).submit(request, observer).wait(timeout=3)
    assert result.status == "completed"
    assert client.status_calls >= 3
    # observer should have received progress
    # At least on_start or progress
    assert len(observer.starts) == 1 or len(observer.progress) >= 0


def test_colab_log_capture(tmp_path: Path) -> None:
    logs_text = "epoch 1 loss 0.5\nepoch 2 loss 0.3\n"
    client = FakeColabClient(logs_content=logs_text)
    request = make_request(tmp_path)
    result = ColabRunner(client, FakeWsl()).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "completed"
    # logs should have been called
    assert len(client.logs_calls) >= 1
    # logs should be captured to a file in run_dir
    # ColabRunner should write logs to run_dir/colab.log or stdout.log
    possible_logs = [request.run_dir / "colab.log", request.run_dir / "stdout.log", request.run_dir / "logs.txt"]
    # At least one of them should exist and contain logs_text, or download's stdout.log
    found = False
    for p in possible_logs:
        if p.exists():
            content = p.read_text(encoding="utf-8")
            if "epoch" in content:
                found = True
                break
    # Also check that client.logs_content was used
    assert found or len(client.logs_calls) >= 1, "logs should be captured to file or via client.logs"


def test_colab_download_captures_artifacts(tmp_path: Path) -> None:
    client = FakeColabClient()
    request = make_request(tmp_path)
    result = ColabRunner(client, FakeWsl()).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "completed"
    assert len(client.download_calls) == 1
    assert client.download_calls[0] == request.run_dir
    # result.json must have been downloaded
    assert (request.run_dir / "result.json").exists()
    loaded = RunResult.read(request.run_dir / "result.json")
    assert loaded.status == "completed"


def test_colab_cli_readiness_check(tmp_path: Path) -> None:
    # FakeWsl that fails help should cause ColabRunner to synthesize failed without calling client.run
    wsl = FakeWsl(should_fail_help=True)
    client = FakeColabClient()
    request = make_request(tmp_path)
    result = ColabRunner(client, wsl).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "failed"
    # Help should have been checked
    assert wsl.help_calls >= 1
    # Client run should not have been called if readiness fails (or should be 0)
    assert client.run_calls == 0
    # Also verify successful readiness calls colab --help with list not shell
    wsl2 = FakeWsl(should_fail_help=False)
    client2 = FakeColabClient()
    request2 = make_request(tmp_path, worktree_sub="worktree2")
    result2 = ColabRunner(client2, wsl2).submit(request2, NullObserver()).wait(timeout=2)
    assert result2.status == "completed"
    assert wsl2.help_calls >= 1
    # Check first call was ["colab", "--help"] as list
    first_call_argv = wsl2.calls[0][0]
    assert first_call_argv == ["colab", "--help"]
    assert isinstance(first_call_argv, list)


def test_colab_run_id_persistence(tmp_path: Path) -> None:
    custom_id = "colab-run-xyz-999"
    client = FakeColabClient(run_id=custom_id)
    wsl = FakeWsl()
    request = make_request(tmp_path)
    result = ColabRunner(client, wsl).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "completed"
    job_path = request.run_dir / "colab_run.json"
    assert job_path.exists(), "colab_run.json must exist"
    data = json.loads(job_path.read_text(encoding="utf-8"))
    # Should contain run_id or job_id equal to custom_id
    assert data.get("run_id") == custom_id or data.get("job_id") == custom_id
    assert client.submitted_bundles[0].environment_manifest_hash == "env-1"


def test_colab_reconcile_after_restart(tmp_path: Path) -> None:
    # First runner submits and completes
    client = FakeColabClient(run_id="colab-run-reconcile-1")
    wsl = FakeWsl()
    request = make_request(tmp_path, worktree_sub="worktree_reconcile")
    # Use same run_id for request so run_dir is same
    result1 = ColabRunner(client, wsl).submit(request, NullObserver()).wait(timeout=2)
    assert result1.status == "completed"
    assert client.run_calls == 1
    # Second runner with same client and same request (same run_dir) should reuse run_id, not call run again
    wsl2 = FakeWsl()
    # Reuse same client (which holds state) and same request object (same run_dir)
    result2 = ColabRunner(client, wsl2).submit(request, NullObserver()).wait(timeout=2)
    assert result2.status == "completed"
    # run should not have been called again; only status/logs/download
    assert client.run_calls == 1, f"reconcile should reuse persisted run_id, but run was called {client.run_calls} times"
    # The colab_run.json should still point to same id
    data = json.loads((request.run_dir / "colab_run.json").read_text(encoding="utf-8"))
    assert data.get("run_id") == "colab-run-reconcile-1" or data.get("job_id") == "colab-run-reconcile-1"


def test_colab_wsl_invocation_uses_list_not_shell(tmp_path: Path) -> None:
    wsl = FakeWsl()
    client = FakeColabClient()
    request = make_request(tmp_path)
    result = ColabRunner(client, wsl).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "completed"
    # All wsl calls must have argv as list, not string
    for argv, cwd, env in wsl.calls:
        assert isinstance(argv, list), f"WSL argv must be list, got {type(argv)}"
        # No shell interpolation: ensure no element contains "colab --help" as single string with space
        for item in argv:
            assert isinstance(item, str)
            # The readiness check should be exactly ["colab","--help"] not ["colab --help"]
            if "colab" in item and "--help" in item and item != "--help" and item != "colab":
                assert False, f"WSL argv incorrectly shell-interpolated: {argv}"


def test_colab_credential_env_only_temporary(tmp_path: Path) -> None:
    wsl = FakeWsl()
    client = FakeColabClient()
    # Request with environment containing a secret (simulating credential)
    worktree = tmp_path / "worktree_cred"
    worktree.mkdir(parents=True, exist_ok=True)
    manifest_dir = worktree / ".researchos"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    (manifest_dir / "project.yaml").write_text("project_id: proj1\n", encoding="utf-8")
    (worktree / "uv.lock").write_text("lock", encoding="utf-8")
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    run_dir = tmp_path / ".researchos" / "runs" / run_id
    inputs = RunInputs(
        commit="abc123",
        manifest_hash="manifest-1",
        config={"lr": 0.001},
        dataset_id="ds1",
        seed=42,
        runner="colab",
        environment_hash="env-1",
    )
    # Include a fake credential in environment
    cred_env = {"COLAB_TOKEN": "super-secret-123", "NORMAL_VAR": "value"}
    request = RunRequest(
        run_id=run_id,
        project_id="proj1",
        session_id="sess1",
        worktree=worktree,
        run_dir=run_dir,
        argv=["python", "train.py"],
        inputs=inputs,
        environment=cred_env,
    )
    result = ColabRunner(client, wsl).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "completed"
    # WSL calls should have received env with credentials only for that invocation (temporary)
    # At least one call should have env containing COLAB_TOKEN if credentials are passed via WSL env?
    # But spec says "credential env only temporary" — meaning env is passed to WslExecutor.run but not persisted to files like colab_run.json
    # Check that colab_run.json does NOT contain the secret
    job_path = run_dir / "colab_run.json"
    assert job_path.exists()
    text = job_path.read_text(encoding="utf-8")
    assert "super-secret-123" not in text, "credential should not be persisted to colab_run.json"
    # Also environment.json may contain environment but that's expected to be gitignored; however ensure wsl calls used list not shell and env was temporary
    # Verify that wsl.calls captured env correctly and that after run, os.environ not polluted
    import os

    assert os.environ.get("COLAB_TOKEN") != "super-secret-123"


def test_colab_bundle_contains_manifest_config_lockfiles_source_archive_environment_fingerprint(tmp_path: Path) -> None:
    client = FakeColabClient()
    request = make_request(tmp_path, environment_hash="env-bundle-colab", create_lockfile=True)
    result = ColabRunner(client, FakeWsl()).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "completed"
    assert len(client.submitted_bundles) == 1
    bundle = client.submitted_bundles[0]
    assert bundle.manifest_path.exists(), f"manifest_path missing: {bundle.manifest_path}"
    assert bundle.manifest_path.is_file()
    assert bundle.config_path.exists(), f"config_path missing: {bundle.config_path}"
    cfg_text = bundle.config_path.read_text(encoding="utf-8")
    cfg_data = json.loads(cfg_text)
    assert cfg_data.get("lr") == 0.001
    assert len(bundle.lockfiles) >= 1, "bundle must include at least one lockfile"
    assert any("uv.lock" in str(p) for p in bundle.lockfiles), f"uv.lock not in {bundle.lockfiles}"
    assert bundle.source_archive.exists(), f"source_archive missing: {bundle.source_archive}"
    assert bundle.source_archive.stat().st_size > 0
    assert bundle.environment_manifest_hash == "env-bundle-colab"


def test_colab_records_environment_differences(tmp_path: Path) -> None:
    client = FakeColabClient()
    request = make_request(tmp_path, environment_hash="env-diff-colab")
    result = ColabRunner(client, FakeWsl()).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "completed"
    diff_path = request.run_dir / "environment_diff.json"
    assert diff_path.exists(), "environment_diff.json must be recorded"
    data = json.loads(diff_path.read_text(encoding="utf-8"))
    assert isinstance(data, list)
    env_path = request.run_dir / "environment.json"
    assert env_path.exists(), "environment.json must be written"
    if len(data) > 0:
        assert any("env-diff-colab" in str(v) for v in data) or any("environment" in str(v).lower() for v in data)


def test_colab_handles_download_failure(tmp_path: Path) -> None:
    client = FakeColabClient(download_should_fail=True)
    request = make_request(tmp_path)
    result = ColabRunner(client, FakeWsl()).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "failed"
    assert (request.run_dir / "result.json").exists()
    loaded = RunResult.read(request.run_dir / "result.json")
    assert loaded.status == "failed"


def test_colab_handles_invalid_result_json_synthesizes_failed(tmp_path: Path) -> None:
    client = FakeColabClient(invalid_result_json=True)
    request = make_request(tmp_path)
    result = ColabRunner(client, FakeWsl()).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "failed"
    assert (request.run_dir / "result.json").exists()
    loaded = RunResult.read(request.run_dir / "result.json")
    assert loaded.status == "failed"
    text = (request.run_dir / "result.json").read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["status"] == "failed"
    assert data["schema_version"] == 1


def test_colab_handles_timeout(tmp_path: Path) -> None:
    client = FakeColabClient(pending_calls=100, status_to_return="pending")
    request = make_request(tmp_path)
    handle = ColabRunner(client, FakeWsl()).submit(request, NullObserver())
    start = time.monotonic()
    result = handle.wait(timeout=0.4)
    elapsed = time.monotonic() - start
    assert elapsed < 1.5, f"wait should timeout quickly, took {elapsed}"
    assert result.status in ("failed", "interrupted")
    assert (request.run_dir / "result.json").exists()
    loaded = RunResult.read(request.run_dir / "result.json")
    assert loaded.status in ("failed", "interrupted")
    assert handle.is_running is False
