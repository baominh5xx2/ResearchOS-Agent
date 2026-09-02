"""TDD RED phase for Plan05 Task3 — Hugging Face artifact mirror.

Covers brief plus additional edges:
- failure does not change local completed run
- successful sync returns success
- failure returns failed with redacted detail
- later sync of already-completed run works
- never changes RunResult file
- handles missing artifacts
- redacts tokens
- handles missing result.json / lazy import
"""

from __future__ import annotations

import sys
from pathlib import Path

from researchos.experiments.result import ArtifactRef, RunResult


# --- Helpers ---

def completed_run_with_artifacts(tmp_path: Path, with_artifact_file: bool = True) -> tuple[Path, RunResult]:
    """Create run_dir with completed RunResult and optional artifact file."""
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = Path("model.bin")
    if with_artifact_file:
        (run_dir / artifact_path).write_text("dummy checkpoint", encoding="utf-8")
    result = RunResult.completed(
        metrics={"acc": 0.91},
        artifacts=[ArtifactRef(path=artifact_path)] if with_artifact_file else [],
    )
    result.write(run_dir / "result.json")
    return run_dir, result


def completed_run_no_artifacts(tmp_path: Path) -> tuple[Path, RunResult]:
    run_dir = tmp_path / "run2"
    run_dir.mkdir(parents=True, exist_ok=True)
    result = RunResult.completed(metrics={"acc": 0.9}, artifacts=[])
    result.write(run_dir / "result.json")
    return run_dir, result


class FailingHfClient:
    def __init__(self, token: str = "hf_abc123secret") -> None:
        self.token = token
        self.calls = 0

    def sync(self, run_dir: Path, result: RunResult) -> None:
        self.calls += 1
        raise RuntimeError(f"huggingface upload failed token {self.token}")

    # also support single-arg sync for flexibility
    # def sync(self, result) fallback tested in mirror


class FailingHfClientSingleArg:
    def sync(self, result: RunResult) -> None:
        raise RuntimeError("failed hf_zzzzz leaked")


class SucceedingHfClient:
    def __init__(self) -> None:
        self.calls = 0
        self.last = None

    def sync(self, run_dir: Path, result: RunResult) -> None:
        self.calls += 1
        self.last = (run_dir, result)


# --- Verbatim style (adapted for ArtifactMirror signature) ---

def test_hf_failure_does_not_change_local_completed_run(tmp_path: Path) -> None:
    from researchos.integrations.huggingface import ArtifactMirror

    run_dir, result = completed_run_no_artifacts(tmp_path)
    receipt = ArtifactMirror(FailingHfClient()).sync(run_dir, result)
    assert receipt.status == "failed"
    assert RunResult.read(run_dir / "result.json").status == "completed"


def test_hf_successful_sync_returns_success(tmp_path: Path) -> None:
    from researchos.integrations.huggingface import ArtifactMirror

    run_dir, result = completed_run_with_artifacts(tmp_path, with_artifact_file=True)
    before = (run_dir / "result.json").read_bytes()
    receipt = ArtifactMirror(SucceedingHfClient()).sync(run_dir, result)
    assert receipt.status == "success"
    after = (run_dir / "result.json").read_bytes()
    assert before == after


def test_hf_failure_returns_failed_with_redacted_detail_no_token(tmp_path: Path) -> None:
    from researchos.integrations.huggingface import ArtifactMirror

    run_dir, result = completed_run_no_artifacts(tmp_path)
    receipt = ArtifactMirror(FailingHfClient(token="hf_secretToken123")).sync(run_dir, result)
    assert receipt.status == "failed"
    assert "[REDACTED]" in receipt.detail
    assert "hf_secretToken123" not in receipt.detail


def test_hf_later_sync_of_already_completed_run_works(tmp_path: Path) -> None:
    from researchos.integrations.huggingface import ArtifactMirror

    run_dir, result = completed_run_no_artifacts(tmp_path)
    client = SucceedingHfClient()
    mirror = ArtifactMirror(client)
    r1 = mirror.sync(run_dir, result)
    assert r1.status == "success"
    r2 = mirror.sync(run_dir, result)
    assert r2.status == "success"
    assert client.calls == 2
    assert RunResult.read(run_dir / "result.json").status == "completed"


def test_hf_never_changes_runresult_file(tmp_path: Path) -> None:
    from researchos.integrations.huggingface import ArtifactMirror

    run_dir, result = completed_run_with_artifacts(tmp_path, with_artifact_file=True)
    before = (run_dir / "result.json").read_bytes()
    ArtifactMirror(FailingHfClient()).sync(run_dir, result)
    assert (run_dir / "result.json").read_bytes() == before
    ArtifactMirror(SucceedingHfClient()).sync(run_dir, result)
    assert (run_dir / "result.json").read_bytes() == before


def test_hf_handles_missing_artifacts(tmp_path: Path) -> None:
    from researchos.integrations.huggingface import ArtifactMirror, MirrorReceipt

    # Create result that references artifact that does NOT exist on disk
    run_dir = tmp_path / "run_missing_art"
    run_dir.mkdir(parents=True, exist_ok=True)
    missing_ref = ArtifactRef(path=Path("nonexistent_model.bin"))
    result = RunResult.completed(metrics={"acc": 0.88}, artifacts=[missing_ref])
    result.write(run_dir / "result.json")
    # Ensure file truly missing
    assert not (run_dir / "nonexistent_model.bin").exists()
    before = (run_dir / "result.json").read_bytes()
    # Succeeding client should not crash even though artifact missing
    receipt = ArtifactMirror(SucceedingHfClient()).sync(run_dir, result)
    assert isinstance(receipt, MirrorReceipt)
    assert receipt.status in ("success", "failed")
    # file must not have been modified
    assert (run_dir / "result.json").read_bytes() == before
    # Failing client with missing artifact should also redact and not modify
    receipt2 = ArtifactMirror(FailingHfClient()).sync(run_dir, result)
    assert receipt2.status == "failed"
    assert "[REDACTED]" in receipt2.detail
    assert (run_dir / "result.json").read_bytes() == before


def test_hf_handles_missing_result_json(tmp_path: Path) -> None:
    from researchos.integrations.huggingface import ArtifactMirror, MirrorReceipt

    run_dir = tmp_path / "run_no_result"
    run_dir.mkdir(parents=True, exist_ok=True)
    # No result.json written
    assert not (run_dir / "result.json").exists()
    result = RunResult.completed(metrics={"acc": 0.77}, artifacts=[])
    # Sync with succeeding client should not require file existence
    receipt = ArtifactMirror(SucceedingHfClient()).sync(run_dir, result)
    assert isinstance(receipt, MirrorReceipt)
    assert receipt.status in ("success", "failed")
    # Must not have created result.json (never canonical, never side-effect)
    # We enforce no file creation by mirror itself
    if (run_dir / "result.json").exists():
        # if it exists now, it must not have been created by mirror; but our implementation should not create
        assert not (run_dir / "result.json").exists(), "mirror must not create result.json when missing"
    # Failing case also handles missing file
    receipt2 = ArtifactMirror(FailingHfClient()).sync(run_dir, result)
    assert receipt2.status == "failed"
    assert "[REDACTED]" in receipt2.detail


def test_hf_redacts_tokens_variants(tmp_path: Path) -> None:
    from researchos.integrations.huggingface import ArtifactMirror

    run_dir, result = completed_run_no_artifacts(tmp_path)

    class SecretTokenClient:
        def sync(self, run_dir: Path, result: RunResult) -> None:
            raise RuntimeError("upload failed secret-token-super123")

    receipt = ArtifactMirror(SecretTokenClient()).sync(run_dir, result)
    assert receipt.status == "failed"
    assert "[REDACTED]" in receipt.detail
    assert "secret-token-super123" not in receipt.detail

    class HfTokenClient:
        def sync(self, run_dir: Path, result: RunResult) -> None:
            raise RuntimeError("auth error hf_12345ABC token invalid")

    receipt2 = ArtifactMirror(HfTokenClient()).sync(run_dir, result)
    assert "[REDACTED]" in receipt2.detail
    assert "hf_12345ABC" not in receipt2.detail


def test_hf_handles_sync_without_importing_sdk_at_import_time() -> None:
    had = "huggingface_hub" in sys.modules
    saved = sys.modules.pop("huggingface_hub", None)
    try:
        if "researchos.integrations.huggingface" in sys.modules:
            del sys.modules["researchos.integrations.huggingface"]
        import importlib.util

        spec = importlib.util.find_spec("researchos.integrations.huggingface")
        assert spec is not None
        mod = importlib.import_module("researchos.integrations.huggingface")
        assert "huggingface_hub" not in sys.modules, "huggingface_hub should not be imported at module load (lazy required)"
        import pathlib

        src_path = Path(mod.__file__)  # type: ignore
        text = src_path.read_text(encoding="utf-8")
        lines = text.splitlines()
        import_idx = None
        for i, line in enumerate(lines):
            if "import huggingface_hub" in line or "from huggingface_hub" in line:
                import_idx = i
                break
        if import_idx is not None:
            line = lines[import_idx]
            assert line.startswith(" ") or line.startswith("\t"), f"huggingface_hub import must be lazy inside sync, found top-level at line {import_idx+1}: {line}"
            sync_idx = None
            for j in range(import_idx, -1, -1):
                if "def sync" in lines[j]:
                    sync_idx = j
                    break
            assert sync_idx is not None and sync_idx < import_idx, "huggingface_hub import must be inside sync method"
    finally:
        if had and saved is not None:
            sys.modules["huggingface_hub"] = saved
        elif not had and "huggingface_hub" in sys.modules:
            del sys.modules["huggingface_hub"]


def test_hf_success_after_failure_still_works(tmp_path: Path) -> None:
    from researchos.integrations.huggingface import ArtifactMirror

    run_dir, result = completed_run_no_artifacts(tmp_path)
    fail = ArtifactMirror(FailingHfClient()).sync(run_dir, result)
    assert fail.status == "failed"
    success = ArtifactMirror(SucceedingHfClient()).sync(run_dir, result)
    assert success.status == "success"
    assert RunResult.read(run_dir / "result.json").status == "completed"


def test_hf_supports_single_arg_client_sync(tmp_path: Path) -> None:
    from researchos.integrations.huggingface import ArtifactMirror

    run_dir, result = completed_run_no_artifacts(tmp_path)
    # Client that only accepts single arg (result)
    receipt = ArtifactMirror(FailingHfClientSingleArg()).sync(run_dir, result)
    assert receipt.status == "failed"
    assert "[REDACTED]" in receipt.detail
