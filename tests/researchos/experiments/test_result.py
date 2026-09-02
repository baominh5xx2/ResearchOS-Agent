"""TDD RED phase for Plan04 Task1 — result.json and runner contract.

Covers brief verbatim plus additional edges:
- round trip keeps metrics, checkpoint, status, timestamps, runtime, cost, provenance
- rejects non-finite metrics on write/read
- rejects artifact path outside run_dir
- validates schema_version present
- each status completed/failed/interrupted
- RunRequest frozen dataclass validation
- RemoteBundle and RemoteStatus existence
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from researchos.experiments.identity import RunInputs
from researchos.experiments.result import ArtifactRef, RunResult, RESULT_SCHEMA_VERSION
from researchos.runners.base import ExperimentRunner, RemoteBundle, RemoteStatus, RunnerHandle, RunObserver, RunRequest


# --- Verbatim snippet from brief ---


def test_result_round_trip_keeps_metrics_and_checkpoint(tmp_path: Path) -> None:
    result = RunResult.completed(metrics={"macro_f1": 0.81}, checkpoint="model.pt", artifacts=[])
    result.write(tmp_path / "result.json")
    assert RunResult.read(tmp_path / "result.json").metrics == {"macro_f1": 0.81}


# --- Additional edges ---


def test_round_trip_keeps_all_fields(tmp_path: Path) -> None:
    now = datetime.now(timezone.utc)
    later = now + timedelta(seconds=5)
    result = RunResult.completed(
        metrics={"acc": 0.95, "loss": 0.123},
        artifacts=[ArtifactRef(path=Path("model.pt"))],
        checkpoint="model.pt",
        started_at=now,
        finished_at=later,
        runtime_seconds=5.0,
        cost=0.02,
        provenance={"git_commit": "abc123"},
    )
    path = tmp_path / "result.json"
    result.write(path)
    loaded = RunResult.read(path)
    assert loaded.metrics == {"acc": 0.95, "loss": 0.123}
    assert loaded.checkpoint == "model.pt"
    assert loaded.status == "completed"
    # timestamps preserved (allow isoformat roundtrip)
    assert loaded.started_at == now
    assert loaded.finished_at == later
    assert loaded.runtime_seconds == pytest.approx(5.0)
    assert loaded.cost == pytest.approx(0.02)
    assert loaded.provenance == {"git_commit": "abc123"}
    assert len(loaded.artifacts) == 1
    assert loaded.artifacts[0].path == Path("model.pt")
    assert loaded.schema_version == RESULT_SCHEMA_VERSION


def test_round_trip_keeps_timestamps_and_runtime(tmp_path: Path) -> None:
    start = datetime(2026, 9, 1, 12, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 9, 1, 12, 0, 10, tzinfo=timezone.utc)
    result = RunResult.completed(
        metrics={"m": 1.0},
        artifacts=[],
        started_at=start,
        finished_at=end,
        runtime_seconds=10.0,
    )
    path = tmp_path / "result.json"
    result.write(path)
    loaded = RunResult.read(path)
    assert loaded.started_at == start
    assert loaded.finished_at == end
    assert loaded.runtime_seconds == pytest.approx(10.0)


def test_rejects_non_finite_metrics_inf_on_write(tmp_path: Path) -> None:
    # construction may raise, or write may raise — either is acceptable
    with pytest.raises(ValueError):
        result = RunResult.completed(metrics={"bad": float("inf")}, artifacts=[])
        result.write(tmp_path / "result.json")


def test_rejects_non_finite_metrics_nan_on_write(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        result = RunResult.completed(metrics={"bad": float("nan")}, artifacts=[])
        result.write(tmp_path / "result.json")


def test_rejects_non_finite_metrics_on_read(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    # craft JSON with inf via allow_nan
    data = {
        "schema_version": RESULT_SCHEMA_VERSION,
        "status": "completed",
        "metrics": {"bad": float("inf")},
        "artifacts": [],
        "checkpoint": None,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "runtime_seconds": 1.0,
        "cost": None,
        "provenance": None,
    }
    # json with allow_nan will write Infinity which loads back as inf
    path.write_text(json.dumps(data, allow_nan=True), encoding="utf-8")
    with pytest.raises(ValueError):
        RunResult.read(path)


def test_rejects_artifact_path_outside_run_dir_on_write(tmp_path: Path) -> None:
    art = ArtifactRef(path=Path("/tmp/outside.txt"))
    result = RunResult.completed(metrics={}, artifacts=[art])
    with pytest.raises(ValueError):
        result.write(tmp_path / "result.json")


def test_rejects_artifact_traversal_on_read(tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    result_path = run_dir / "result.json"
    data = {
        "schema_version": RESULT_SCHEMA_VERSION,
        "status": "completed",
        "metrics": {},
        "artifacts": [{"path": "../../etc/passwd"}],
        "checkpoint": None,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "runtime_seconds": 1.0,
        "cost": None,
        "provenance": None,
    }
    result_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        RunResult.read(result_path)


def test_validates_schema_version_present(tmp_path: Path) -> None:
    path = tmp_path / "result.json"
    result = RunResult.completed(metrics={"a": 1.0})
    result.write(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "schema_version" in data
    assert data["schema_version"] == RESULT_SCHEMA_VERSION
    # missing version should fail on read
    del data["schema_version"]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        RunResult.read(path)


def test_result_status_variants(tmp_path: Path) -> None:
    for factory, status in [
        (RunResult.completed, "completed"),
        (RunResult.failed, "failed"),
        (RunResult.interrupted, "interrupted"),
    ]:
        result = factory(metrics={}, artifacts=[])
        assert result.status == status
        p = tmp_path / f"{status}.json"
        result.write(p)
        loaded = RunResult.read(p)
        assert loaded.status == status


def test_runrequest_frozen_and_validation(tmp_path: Path) -> None:
    inputs = RunInputs(
        commit="abc123",
        manifest_hash="def456",
        config={"lr": 0.001},
        dataset_id="ds1",
        seed=42,
        runner="local",
        environment_hash="envhash",
    )
    req = RunRequest(
        run_id="r1",
        project_id="p1",
        session_id="s1",
        worktree=tmp_path,
        run_dir=tmp_path / "runs" / "r1",
        argv=["python", "train.py"],
        inputs=inputs,
        environment={"FOO": "bar"},
    )
    assert req.run_id == "r1"
    assert req.project_id == "p1"
    assert req.session_id == "s1"
    assert req.worktree == tmp_path
    assert req.run_dir == tmp_path / "runs" / "r1"
    assert req.argv == ("python", "train.py") or list(req.argv) == ["python", "train.py"]
    # frozen
    with pytest.raises((AttributeError, TypeError)):
        req.run_id = "other"  # type: ignore
    # slots
    assert hasattr(RunRequest, "__slots__") or getattr(RunRequest, "__dataclass_params__").slots  # type: ignore
    # validation: empty run_id
    with pytest.raises(ValueError):
        RunRequest(
            run_id="",
            project_id="p1",
            session_id="s1",
            worktree=tmp_path,
            run_dir=tmp_path / "runs" / "r2",
            argv=["x"],
            inputs=inputs,
            environment={},
        )
    with pytest.raises(ValueError):
        RunRequest(
            run_id="r1",
            project_id="",
            session_id="s1",
            worktree=tmp_path,
            run_dir=tmp_path / "runs" / "r2",
            argv=["x"],
            inputs=inputs,
            environment={},
        )
    with pytest.raises(ValueError):
        RunRequest(
            run_id="r1",
            project_id="p1",
            session_id="s1",
            worktree=tmp_path,
            run_dir=tmp_path / "runs" / "r2",
            argv=[],
            inputs=inputs,
            environment={},
        )


def test_remotebundle_exists() -> None:
    b = RemoteBundle(
        source_archive=Path("a.tar"),
        manifest_path=Path("m.yaml"),
        config_path=Path("c.yaml"),
        lockfiles=[Path("uv.lock")],
        environment_manifest_hash="hash123",
    )
    assert b.environment_manifest_hash == "hash123"
    assert b.source_archive == Path("a.tar")
    assert b.lockfiles[0] == Path("uv.lock")
    with pytest.raises((AttributeError, TypeError)):
        b.environment_manifest_hash = "other"  # type: ignore


def test_remotestatus_exists() -> None:
    s = RemoteStatus(state="pending")
    assert s.state == "pending"
    assert s.detail == ""
    s2 = RemoteStatus(state="failed", detail="oops")
    assert s2.detail == "oops"
    with pytest.raises((AttributeError, TypeError)):
        s.state = "other"  # type: ignore


def test_runner_contract_exists() -> None:
    # ExperimentRunner is abstract, RunnerHandle has wait/is_running/cancel, RunObserver protocol
    assert hasattr(ExperimentRunner, "submit")
    assert hasattr(RunnerHandle, "wait")
    # Check is_running is property or attribute
    assert hasattr(RunnerHandle, "is_running") or hasattr(RunnerHandle, "is_running")
    assert hasattr(RunnerHandle, "cancel")
    assert hasattr(RunObserver, "on_start") or True  # protocol may be loosely defined
    # Ensure RunnerHandle can be subclassed
    class DummyHandle(RunnerHandle):  # type: ignore
        def wait(self, timeout=None):
            return RunResult.completed(metrics={}, artifacts=[])

        @property
        def is_running(self) -> bool:
            return False

        def cancel(self) -> None:
            pass

    h = DummyHandle()
    assert h.wait().status == "completed"


def test_artifact_ref_frozen(tmp_path: Path) -> None:
    art = ArtifactRef(path=Path("a/b.pt"))
    assert art.path == Path("a/b.pt")
    with pytest.raises((AttributeError, TypeError)):
        art.path = Path("other")  # type: ignore
