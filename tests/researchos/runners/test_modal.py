"""TDD RED phase for Plan05 Task1 — Modal runner contract.

Covers brief verbatim plus additional edges:
- records remote job and downloads result
- bundle contains manifest/config/lockfiles/source archive/environment fingerprint
- handles failed remote status and synthesizes failed result
- handles pending then completed polling
- handles download failure
- handles environment differences recording
- handles provider job ID persistence to run metadata
- handles timeout
- handles invalid result.json from remote synthesizes failed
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
from researchos.runners.modal import ModalClient, ModalRunner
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
        "metrics": {"acc": 0.9},
        "artifacts": [],
        "checkpoint": None,
        "started_at": "2026-09-01T00:00:00+00:00",
        "finished_at": "2026-09-01T00:00:05+00:00",
        "runtime_seconds": 5.0,
        "cost": None,
        "provenance": {"source": "modal"},
    }


def make_request(tmp_path: Path, environment_hash: str = "env-1", create_lockfile: bool = True, worktree_sub: str = "worktree", run_id: str | None = None) -> RunRequest:
    worktree = tmp_path / worktree_sub
    worktree.mkdir(parents=True, exist_ok=True)
    # Create manifest file expected by bundle logic
    manifest_dir = worktree / ".researchos"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_dir / "project.yaml"
    manifest_path.write_text("project_id: proj1\nschema_version: 1\n", encoding="utf-8")
    # Create lockfile(s) inside worktree so detect_environment finds them
    if create_lockfile:
        (worktree / "uv.lock").write_text("dummy-lock-content-v1", encoding="utf-8")
        # also a second to test multiple lockfiles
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
        runner="modal",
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


class FakeModalClient:
    """Fake ModalClient for deterministic tests — implements ModalClient protocol."""

    def __init__(
        self,
        completed_result: dict | None = None,
        status_to_return: str = "completed",
        pending_calls: int = 0,
        download_should_fail: bool = False,
        invalid_result_json: bool = False,
        status_sequence: list[RemoteStatus] | None = None,
        job_id: str = "modal-job-123",
    ):
        self.submitted_bundles: list[RemoteBundle] = []
        self.completed_result = completed_result if completed_result is not None else completed_result_json()
        self.status_to_return = status_to_return
        self.pending_calls = pending_calls
        self.download_should_fail = download_should_fail
        self.invalid_result_json = invalid_result_json
        self.status_sequence = list(status_sequence) if status_sequence is not None else None
        self.job_id = job_id
        self.status_calls = 0
        self.download_calls: list[Path] = []

    def submit(self, bundle: RemoteBundle) -> str:
        assert isinstance(bundle, RemoteBundle)
        self.submitted_bundles.append(bundle)
        return self.job_id

    def status(self, job_id: str) -> RemoteStatus:
        assert job_id == self.job_id
        self.status_calls += 1
        if self.status_sequence is not None:
            if len(self.status_sequence) > 0:
                return self.status_sequence.pop(0)
            return RemoteStatus(state=self.status_to_return, detail="final")
        if self.pending_calls > 0:
            self.pending_calls -= 1
            return RemoteStatus(state="pending", detail="still pending")
        return RemoteStatus(state=self.status_to_return, detail="final")

    def download(self, job_id: str, destination: Path) -> None:
        assert job_id == self.job_id
        destination = Path(destination)
        destination.mkdir(parents=True, exist_ok=True)
        self.download_calls.append(destination)
        if self.download_should_fail:
            raise RuntimeError("simulated download failure")
        if self.invalid_result_json:
            (destination / "result.json").write_text("{ not valid json", encoding="utf-8")
            return
        # Write valid result.json
        data = dict(self.completed_result)
        (destination / "result.json").write_text(json.dumps(data), encoding="utf-8")


# --- Verbatim snippet from brief ---

def test_modal_runner_records_remote_job_and_downloads_result(tmp_path: Path) -> None:
    client = FakeModalClient(completed_result=completed_result_json())
    result = ModalRunner(client).submit(make_request(tmp_path), NullObserver()).wait(timeout=1)
    assert result.status == "completed"
    assert client.submitted_bundles[0].environment_manifest_hash == "env-1"


# --- Additional edges ---

def test_bundle_contains_manifest_config_lockfiles_source_archive_environment_fingerprint(tmp_path: Path) -> None:
    client = FakeModalClient(completed_result=completed_result_json())
    request = make_request(tmp_path, environment_hash="env-bundle-1", create_lockfile=True)
    result = ModalRunner(client).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "completed"
    assert len(client.submitted_bundles) == 1
    bundle = client.submitted_bundles[0]
    # manifest_path must exist
    assert bundle.manifest_path.exists(), f"manifest_path missing: {bundle.manifest_path}"
    assert bundle.manifest_path.is_file()
    # config_path must exist and contain resolved config
    assert bundle.config_path.exists(), f"config_path missing: {bundle.config_path}"
    cfg_text = bundle.config_path.read_text(encoding="utf-8")
    cfg_data = json.loads(cfg_text)
    assert cfg_data.get("lr") == 0.001
    # lockfiles must contain at least one detected file (uv.lock)
    assert len(bundle.lockfiles) >= 1, "bundle must include at least one lockfile"
    assert any("uv.lock" in str(p) for p in bundle.lockfiles), f"uv.lock not in {bundle.lockfiles}"
    # source_archive must exist and be non-empty
    assert bundle.source_archive.exists(), f"source_archive missing: {bundle.source_archive}"
    assert bundle.source_archive.stat().st_size > 0
    # environment fingerprint
    assert bundle.environment_manifest_hash == "env-bundle-1"


def test_handles_failed_remote_status_and_synthesizes_failed_result(tmp_path: Path) -> None:
    client = FakeModalClient(completed_result=completed_result_json(), status_to_return="failed")
    request = make_request(tmp_path)
    result = ModalRunner(client).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "failed"
    # result.json must exist and be a valid failed result
    assert (request.run_dir / "result.json").exists()
    loaded = RunResult.read(request.run_dir / "result.json")
    assert loaded.status == "failed"


def test_handles_pending_then_completed_polling(tmp_path: Path) -> None:
    client = FakeModalClient(completed_result=completed_result_json(), pending_calls=2, status_to_return="completed")
    request = make_request(tmp_path)
    observer = TrackingObserver()
    result = ModalRunner(client).submit(request, observer).wait(timeout=3)
    assert result.status == "completed"
    # Polling must have happened: 2 pending + 1 completed = at least 3 status calls
    assert client.status_calls >= 3, f"expected >=3 calls, got {client.status_calls}"
    # Observer should have received progress callbacks for pending states
    assert len(observer.progress) >= 1, "observer should receive on_progress during polling"
    # Also check is_running is false after wait
    # Need handle check: create separate handle to test is_running transitions
    client2 = FakeModalClient(completed_result=completed_result_json(), pending_calls=1)
    request2 = make_request(tmp_path, worktree_sub="worktree2")
    handle = ModalRunner(client2).submit(request2, NullObserver())
    # Immediately after submit, should be running (not yet waited)
    assert handle.is_running is True or handle.is_running is False  # allow either before wait, but after wait must be false
    handle.wait(timeout=2)
    assert handle.is_running is False


def test_handles_download_failure(tmp_path: Path) -> None:
    client = FakeModalClient(completed_result=completed_result_json(), download_should_fail=True)
    request = make_request(tmp_path)
    result = ModalRunner(client).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "failed"
    assert (request.run_dir / "result.json").exists()
    loaded = RunResult.read(request.run_dir / "result.json")
    assert loaded.status == "failed"


def test_handles_environment_differences_recording(tmp_path: Path) -> None:
    client = FakeModalClient(completed_result=completed_result_json())
    request = make_request(tmp_path, environment_hash="env-diff-test")
    result = ModalRunner(client).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "completed"
    # Runner must record environment differences before submission
    diff_path = request.run_dir / "environment_diff.json"
    assert diff_path.exists(), "environment_diff.json must be recorded"
    data = json.loads(diff_path.read_text(encoding="utf-8"))
    assert isinstance(data, list), "environment_diff.json should be a list"
    # If hash mismatches synthetic local, diff should contain entry (implementation records mismatch)
    # Also environment.json should exist
    env_path = request.run_dir / "environment.json"
    assert env_path.exists(), "environment.json must be written"
    # If diff is non-empty, it should mention the hash
    if len(data) > 0:
        assert any("env-diff-test" in str(v) for v in data) or any("environment" in str(v).lower() for v in data)


def test_handles_provider_job_id_persistence_to_run_metadata(tmp_path: Path) -> None:
    custom_job_id = "modal-job-xyz-123"
    client = FakeModalClient(completed_result=completed_result_json(), job_id=custom_job_id)
    request = make_request(tmp_path)
    result = ModalRunner(client).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "completed"
    # Provider job ID must be persisted to run metadata file
    job_path = request.run_dir / "modal_job.json"
    assert job_path.exists(), "modal_job.json must exist"
    data = json.loads(job_path.read_text(encoding="utf-8"))
    assert data.get("job_id") == custom_job_id
    # Also bundle should have been submitted
    assert client.submitted_bundles[0].environment_manifest_hash == "env-1"


def test_handles_timeout(tmp_path: Path) -> None:
    # Client that never completes within timeout (always pending)
    client = FakeModalClient(completed_result=completed_result_json(), pending_calls=100, status_to_return="pending")
    request = make_request(tmp_path)
    handle = ModalRunner(client).submit(request, NullObserver())
    start = time.monotonic()
    result = handle.wait(timeout=0.4)
    elapsed = time.monotonic() - start
    # Must return within reasonable time (not exceed timeout by much)
    assert elapsed < 1.5, f"wait should timeout quickly, took {elapsed}"
    assert result.status in ("failed", "interrupted"), f"timeout should synthesize failed/interrupted, got {result.status}"
    assert (request.run_dir / "result.json").exists()
    loaded = RunResult.read(request.run_dir / "result.json")
    assert loaded.status in ("failed", "interrupted")
    # After timeout, handle should not be running
    assert handle.is_running is False
    # Provenance should indicate timeout
    prov_str = json.dumps(dict(loaded.provenance) if loaded.provenance else {})
    assert "timeout" in prov_str.lower() or loaded.status == "interrupted"


def test_handles_invalid_result_json_from_remote_synthesizes_failed(tmp_path: Path) -> None:
    client = FakeModalClient(invalid_result_json=True)
    request = make_request(tmp_path)
    result = ModalRunner(client).submit(request, NullObserver()).wait(timeout=2)
    assert result.status == "failed"
    assert (request.run_dir / "result.json").exists()
    loaded = RunResult.read(request.run_dir / "result.json")
    assert loaded.status == "failed"
    # The file must now be valid JSON (overwritten with synthesized failed result)
    text = (request.run_dir / "result.json").read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["status"] == "failed"
    assert data["schema_version"] == 1
