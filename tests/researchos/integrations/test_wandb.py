"""TDD RED phase for Plan05 Task3 — W&B telemetry mirror.

Covers brief verbatim plus additional edges:
- failure does not change local completed run
- successful sync returns success
- failure returns failed with redacted detail (no token)
- later sync of already-completed run works
- never changes RunResult file
- handles missing result.json
- handles sync without importing SDK at import time (lazy import)
"""

from __future__ import annotations

import sys
import importlib
from pathlib import Path

import pytest

from researchos.experiments.result import RunResult


# --- Helpers ---

def completed_run(tmp_path: Path) -> RunResult:
    """Create a completed RunResult and persist to tmp_path/result.json."""
    result = RunResult.completed(metrics={"acc": 0.95}, artifacts=[])
    result.write(tmp_path / "result.json")
    return result


def completed_run_in_dir(run_dir: Path) -> RunResult:
    """Create completed RunResult in given run_dir."""
    run_dir.mkdir(parents=True, exist_ok=True)
    result = RunResult.completed(metrics={"acc": 0.95}, artifacts=[])
    result.write(run_dir / "result.json")
    return result


class FailingClient:
    """Client whose sync raises with a token-bearing message."""
    def __init__(self, token: str = "secret-token-abc123") -> None:
        self.token = token
        self.calls = 0

    def sync(self, run) -> None:
        self.calls += 1
        raise RuntimeError(f"wandb sync failed due to token {self.token}")


class FailingClientWithHfToken:
    def sync(self, run) -> None:
        raise RuntimeError("upload failed hf_abc123xyz token leaked")


class SucceedingClient:
    def __init__(self) -> None:
        self.calls = 0
        self.last_run = None

    def sync(self, run) -> None:
        self.calls += 1
        self.last_run = run
        # success — do nothing


# --- Verbatim snippet from brief ---

def test_wandb_failure_does_not_change_local_completed_run(tmp_path: Path) -> None:
    from researchos.integrations.wandb import WandbMirror

    result = completed_run(tmp_path)
    # ensure file exists and is completed before sync
    assert RunResult.read(tmp_path / "result.json").status == "completed"
    receipt = WandbMirror(FailingClient()).sync(result)
    assert receipt.status == "failed"
    assert RunResult.read(tmp_path / "result.json").status == "completed"


# --- Additional edges ---

def test_wandb_alias_telemetry_mirror_exists() -> None:
    """TelemetryMirror is canonical name, WandbMirror alias."""
    from researchos.integrations.wandb import TelemetryMirror, WandbMirror, MirrorReceipt

    assert TelemetryMirror is not None
    assert WandbMirror is not None
    # They should be same or compatible
    client = SucceedingClient()
    r = RunResult.completed()
    receipt1 = TelemetryMirror(client).sync(r)
    assert isinstance(receipt1, MirrorReceipt)
    assert receipt1.status == "success"


def test_wandb_successful_sync_returns_success(tmp_path: Path) -> None:
    from researchos.integrations.wandb import WandbMirror

    result = completed_run(tmp_path)
    before_text = (tmp_path / "result.json").read_text(encoding="utf-8")
    receipt = WandbMirror(SucceedingClient()).sync(result)
    assert receipt.status == "success"
    # detail may be non-empty but should indicate success
    # never changes RunResult file
    after_text = (tmp_path / "result.json").read_text(encoding="utf-8")
    assert before_text == after_text


def test_wandb_failure_returns_failed_with_redacted_detail_no_token(tmp_path: Path) -> None:
    from researchos.integrations.wandb import WandbMirror

    result = completed_run(tmp_path)
    receipt = WandbMirror(FailingClient(token="secret-token-abc123")).sync(result)
    assert receipt.status == "failed"
    # detail must be redacted: should contain [REDACTED] and not contain original token
    assert "[REDACTED]" in receipt.detail
    assert "secret-token-abc123" not in receipt.detail
    # also test hf token redaction
    receipt2 = WandbMirror(FailingClientWithHfToken()).sync(result)
    assert receipt2.status == "failed"
    assert "[REDACTED]" in receipt2.detail
    assert "hf_abc123xyz" not in receipt2.detail


def test_wandb_later_sync_of_already_completed_run_works(tmp_path: Path) -> None:
    from researchos.integrations.wandb import WandbMirror

    result = completed_run(tmp_path)
    client = SucceedingClient()
    mirror = WandbMirror(client)
    receipt1 = mirror.sync(result)
    assert receipt1.status == "success"
    # second sync should also work (idempotent)
    receipt2 = mirror.sync(result)
    assert receipt2.status == "success"
    assert client.calls == 2
    # RunResult file still completed
    assert RunResult.read(tmp_path / "result.json").status == "completed"


def test_wandb_never_changes_runresult_file(tmp_path: Path) -> None:
    from researchos.integrations.wandb import WandbMirror

    result = completed_run(tmp_path)
    path = tmp_path / "result.json"
    before = path.read_bytes()
    # failure should not change file
    WandbMirror(FailingClient()).sync(result)
    after_fail = path.read_bytes()
    assert before == after_fail
    # success should not change file either
    WandbMirror(SucceedingClient()).sync(result)
    after_success = path.read_bytes()
    assert before == after_success


def test_wandb_handles_missing_result_json(tmp_path: Path) -> None:
    from researchos.integrations.wandb import WandbMirror, MirrorReceipt

    # No result.json written yet; create RunResult in memory only
    result = RunResult.completed(metrics={"acc": 0.9})
    # There is no file at tmp_path/result.json
    assert not (tmp_path / "result.json").exists()
    # Succeeding client should still return receipt without requiring file
    receipt = WandbMirror(SucceedingClient()).sync(result)
    assert isinstance(receipt, MirrorReceipt)
    assert receipt.status in ("success", "failed")  # either is acceptable if mirror requires file, but must not crash
    # File must still not exist (mirror never creates/overwrites RunResult)
    # Actually if receipt is success, mirror shouldn't have created result.json; it should leave FS untouched
    # We allow either: if mirror synthesizes file, that would be wrong. So assert not exists or if exists then still completed?
    if (tmp_path / "result.json").exists():
        # if it was created, must be valid completed (but spec says never change RunResult - creating when missing might be considered changing)
        # For this test, we assert it remains not existing to prove no side effect
        # However some implementations may consider missing file as failure and not create; we enforce not created
        assert not (tmp_path / "result.json").exists(), "mirror must not create result.json when missing"
    # Also failing client with missing file should not change missing state
    receipt2 = WandbMirror(FailingClient()).sync(result)
    assert receipt2.status == "failed"
    assert "[REDACTED]" in receipt2.detail
    assert not (tmp_path / "result.json").exists()


def test_wandb_handles_sync_without_importing_sdk_at_import_time() -> None:
    """Verify wandb is not imported at module import — lazy import inside sync only."""
    # Ensure wandb not already loaded
    # First, remove wandb from sys.modules if present
    had_wandb = "wandb" in sys.modules
    saved = sys.modules.pop("wandb", None)
    try:
        # Import fresh
        if "researchos.integrations.wandb" in sys.modules:
            del sys.modules["researchos.integrations.wandb"]
        import importlib.util
        spec = importlib.util.find_spec("researchos.integrations.wandb")
        assert spec is not None
        mod = importlib.import_module("researchos.integrations.wandb")
        # After import, wandb should NOT be in sys.modules (lazy)
        assert "wandb" not in sys.modules, "wandb should not be imported at module load (lazy import required)"
        # Also check source does not contain top-level import wandb
        import inspect, pathlib
        src_path = Path(mod.__file__)  # type: ignore
        text = src_path.read_text(encoding="utf-8")
        lines = text.splitlines()
        # Find top-level imports: lines that start with 'import wandb' or 'from wandb' before any class/def
        # Simple: ensure no line at module top contains 'import wandb' outside of a function
        # We'll check that first occurrence of 'import wandb' is inside sync method (indented)
        import_idx = None
        for i, line in enumerate(lines):
            if "import wandb" in line:
                import_idx = i
                break
        if import_idx is not None:
            # Check indentation: should be inside function (leading spaces)
            line = lines[import_idx]
            assert line.startswith(" ") or line.startswith("\t"), f"wandb import must be lazy inside sync, found top-level at line {import_idx+1}: {line}"
            # Also ensure it's inside def sync
            # Find preceding 'def sync' before import_idx
            sync_idx = None
            for j in range(import_idx, -1, -1):
                if "def sync" in lines[j]:
                    sync_idx = j
                    break
            assert sync_idx is not None and sync_idx < import_idx, "wandb import must be inside sync method"
    finally:
        if had_wandb and saved is not None:
            sys.modules["wandb"] = saved
        elif not had_wandb and "wandb" in sys.modules:
            del sys.modules["wandb"]


def test_wandb_failure_with_token_in_exception_is_redacted_even_generic_token(tmp_path: Path) -> None:
    from researchos.integrations.wandb import WandbMirror

    result = completed_run(tmp_path)

    class GenericTokenClient:
        def sync(self, run):
            raise RuntimeError("Failed: WANDB_API_KEY=secret-token-xyz leaked")

    receipt = WandbMirror(GenericTokenClient()).sync(result)
    assert receipt.status == "failed"
    assert "[REDACTED]" in receipt.detail
    assert "secret-token-xyz" not in receipt.detail


def test_wandb_success_after_failure_still_works(tmp_path: Path) -> None:
    from researchos.integrations.wandb import WandbMirror

    result = completed_run(tmp_path)
    # first failure
    fail = WandbMirror(FailingClient()).sync(result)
    assert fail.status == "failed"
    # later success with different client should work (supports later sync)
    mirror2 = WandbMirror(SucceedingClient())
    success = mirror2.sync(result)
    assert success.status == "success"
    assert RunResult.read(tmp_path / "result.json").status == "completed"
