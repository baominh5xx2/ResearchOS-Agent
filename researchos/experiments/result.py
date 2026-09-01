"""Normalized runner result — Plan04 Task1.

Defines ArtifactRef and RunResult with strict JSON serialization.

Result JSON includes schema_version, status, metrics, artifacts, checkpoint,
timestamps, runtime_seconds, cost, provenance.

Validation:
- metrics values must be finite (reject inf/nan)
- artifact paths must be inside run_dir (reject absolute outside or traversal)
- schema_version must be present and equal to RESULT_SCHEMA_VERSION
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import MappingProxyType
from typing import Literal

RESULT_SCHEMA_VERSION: int = 1
# Alias for compatibility
SCHEMA_VERSION: int = RESULT_SCHEMA_VERSION

VALID_STATUSES = {"completed", "failed", "interrupted"}


def _validate_artifact_path(path_str: str, run_dir: Path) -> None:
    """Validate artifact path is inside run_dir.

    Rejects:
    - empty strings
    - absolute paths outside run_dir
    - relative paths containing parent traversal (..)
    """
    if not isinstance(path_str, str):
        raise ValueError("artifact path must be str")
    if not path_str.strip():
        raise ValueError("artifact path must be non-empty")
    p = Path(path_str)
    # Absolute path: must be inside run_dir
    if p.is_absolute():
        try:
            run_dir_res = run_dir.resolve()
        except Exception:
            run_dir_res = run_dir.absolute()
        try:
            cand = p.resolve()
        except Exception:
            cand = p.absolute()
        try:
            if not cand.is_relative_to(run_dir_res):
                raise ValueError(f"artifact path outside run_dir: {path_str}")
        except ValueError as ve:
            # is_relative_to can raise ValueError on different drives (Windows)
            raise ValueError(f"artifact path outside run_dir: {path_str}") from ve
        # absolute and inside is allowed
        return
    # Relative: reject any parent traversal
    if ".." in p.parts:
        raise ValueError(f"artifact path outside run_dir: {path_str} — contains parent traversal")
    # Also check resolved inside for cases like "a/b/../../outside"
    # Since ".." already rejected, the above check for ".." suffices,
    # but also do resolved check for completeness with normalization.
    try:
        run_dir_res = run_dir.resolve()
    except Exception:
        run_dir_res = run_dir.absolute()
    try:
        cand = (run_dir / p).resolve()
    except Exception:
        cand = (run_dir / p).absolute()
    try:
        if not cand.is_relative_to(run_dir_res):
            raise ValueError(f"artifact path outside run_dir: {path_str}")
    except ValueError as ve:
        raise ValueError(f"artifact path outside run_dir: {path_str}") from ve


@dataclass(frozen=True, slots=True)
class ArtifactRef:
    """Immutable reference to an artifact file.

    Attributes:
        path: Path to artifact, relative to run_dir.
    """

    path: Path

    def __post_init__(self) -> None:
        if not isinstance(self.path, Path):
            # Allow str for convenience
            object.__setattr__(self, "path", Path(str(self.path)))
        if not str(self.path).strip():
            raise ValueError("artifact path must be non-empty string")


@dataclass(frozen=True, slots=True)
class RunResult:
    """Immutable normalized run result.

    Attributes:
        status: completed/failed/interrupted
        metrics: mapping of metric name to finite float
        artifacts: sequence of artifact refs
        checkpoint: optional checkpoint path string
        started_at: UTC datetime
        finished_at: UTC datetime
        runtime_seconds: elapsed seconds
        cost: optional cost (finite if present)
        provenance: optional mapping of provenance metadata
        schema_version: must equal RESULT_SCHEMA_VERSION
    """

    status: Literal["completed", "failed", "interrupted"]
    metrics: Mapping[str, float]
    artifacts: tuple[ArtifactRef, ...]
    checkpoint: str | None
    started_at: datetime
    finished_at: datetime
    runtime_seconds: float
    cost: float | None = None
    provenance: Mapping[str, object] | None = None
    schema_version: int = RESULT_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.status not in VALID_STATUSES:
            raise ValueError(f"invalid status: {self.status}")
        # metrics
        if not isinstance(self.metrics, Mapping):
            raise ValueError("metrics must be mapping")
        metrics_copy: dict[str, float] = {}
        for k, v in self.metrics.items():
            if not isinstance(k, str):
                raise ValueError(f"metric key must be str, got {type(k)}")
            if not k.strip():
                raise ValueError("metric key must be non-empty")
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                raise ValueError(f"metric {k!r} must be number, got {type(v)}")
            fv = float(v)
            if not math.isfinite(fv):
                raise ValueError(f"metric {k!r} is non-finite: {v}")
            metrics_copy[k] = float(v)
        object.__setattr__(self, "metrics", MappingProxyType(metrics_copy))
        # artifacts
        if not isinstance(self.artifacts, (list, tuple)):
            raise ValueError("artifacts must be sequence")
        arts = tuple(self.artifacts)
        for a in arts:
            if not isinstance(a, ArtifactRef):
                raise ValueError(f"artifacts must be ArtifactRef, got {type(a)}")
        object.__setattr__(self, "artifacts", arts)
        # checkpoint
        if self.checkpoint is not None and not isinstance(self.checkpoint, str):
            raise ValueError("checkpoint must be str or None")
        # timestamps
        if not isinstance(self.started_at, datetime):
            raise ValueError("started_at must be datetime")
        if not isinstance(self.finished_at, datetime):
            raise ValueError("finished_at must be datetime")
        # runtime
        if not isinstance(self.runtime_seconds, (int, float)) or isinstance(self.runtime_seconds, bool):
            raise ValueError("runtime_seconds must be number")
        if not math.isfinite(float(self.runtime_seconds)):
            raise ValueError("runtime_seconds must be finite")
        if float(self.runtime_seconds) < 0:
            raise ValueError("runtime_seconds must be >=0")
        object.__setattr__(self, "runtime_seconds", float(self.runtime_seconds))
        # cost
        if self.cost is not None:
            if not isinstance(self.cost, (int, float)) or isinstance(self.cost, bool):
                raise ValueError("cost must be number or None")
            if not math.isfinite(float(self.cost)):
                raise ValueError(f"cost is non-finite: {self.cost}")
            object.__setattr__(self, "cost", float(self.cost))
        # provenance
        if self.provenance is not None:
            if not isinstance(self.provenance, Mapping):
                raise ValueError("provenance must be mapping or None")
            prov_copy = dict(self.provenance)
            object.__setattr__(self, "provenance", MappingProxyType(prov_copy))
        # schema_version
        if not isinstance(self.schema_version, int):
            raise ValueError("schema_version must be int")
        if self.schema_version != RESULT_SCHEMA_VERSION:
            raise ValueError(f"unsupported schema_version: {self.schema_version}")

    # --- Factory classmethods ---

    @classmethod
    def completed(
        cls,
        metrics: Mapping[str, float] | None = None,
        artifacts: Sequence[ArtifactRef] | None = None,
        checkpoint: str | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
        runtime_seconds: float | None = None,
        cost: float | None = None,
        provenance: Mapping[str, object] | None = None,
    ) -> RunResult:
        now = datetime.now(timezone.utc)
        if started_at is None:
            started_at = now
        if finished_at is None:
            finished_at = now
        if runtime_seconds is None:
            runtime_seconds = (finished_at - started_at).total_seconds()
            # ensure non-negative
            if runtime_seconds < 0:
                runtime_seconds = 0.0
        return cls(
            status="completed",
            metrics=dict(metrics) if metrics is not None else {},
            artifacts=tuple(artifacts) if artifacts is not None else (),
            checkpoint=checkpoint,
            started_at=started_at,
            finished_at=finished_at,
            runtime_seconds=float(runtime_seconds),
            cost=cost,
            provenance=dict(provenance) if provenance is not None else None,  # type: ignore[arg-type]
            schema_version=RESULT_SCHEMA_VERSION,
        )

    @classmethod
    def failed(
        cls,
        metrics: Mapping[str, float] | None = None,
        artifacts: Sequence[ArtifactRef] | None = None,
        checkpoint: str | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
        runtime_seconds: float | None = None,
        cost: float | None = None,
        provenance: Mapping[str, object] | None = None,
    ) -> RunResult:
        now = datetime.now(timezone.utc)
        if started_at is None:
            started_at = now
        if finished_at is None:
            finished_at = now
        if runtime_seconds is None:
            runtime_seconds = (finished_at - started_at).total_seconds()
            if runtime_seconds < 0:
                runtime_seconds = 0.0
        return cls(
            status="failed",
            metrics=dict(metrics) if metrics is not None else {},
            artifacts=tuple(artifacts) if artifacts is not None else (),
            checkpoint=checkpoint,
            started_at=started_at,
            finished_at=finished_at,
            runtime_seconds=float(runtime_seconds),
            cost=cost,
            provenance=dict(provenance) if provenance is not None else None,  # type: ignore[arg-type]
            schema_version=RESULT_SCHEMA_VERSION,
        )

    @classmethod
    def interrupted(
        cls,
        metrics: Mapping[str, float] | None = None,
        artifacts: Sequence[ArtifactRef] | None = None,
        checkpoint: str | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
        runtime_seconds: float | None = None,
        cost: float | None = None,
        provenance: Mapping[str, object] | None = None,
    ) -> RunResult:
        now = datetime.now(timezone.utc)
        if started_at is None:
            started_at = now
        if finished_at is None:
            finished_at = now
        if runtime_seconds is None:
            runtime_seconds = (finished_at - started_at).total_seconds()
            if runtime_seconds < 0:
                runtime_seconds = 0.0
        return cls(
            status="interrupted",
            metrics=dict(metrics) if metrics is not None else {},
            artifacts=tuple(artifacts) if artifacts is not None else (),
            checkpoint=checkpoint,
            started_at=started_at,
            finished_at=finished_at,
            runtime_seconds=float(runtime_seconds),
            cost=cost,
            provenance=dict(provenance) if provenance is not None else None,  # type: ignore[arg-type]
            schema_version=RESULT_SCHEMA_VERSION,
        )

    # --- Serialization ---

    def write(self, path: Path) -> None:
        """Serialize to JSON file at path.

        Validates metrics finite and artifact paths inside run_dir.
        """
        path = Path(path)
        run_dir = path.parent
        # validate metrics again (defense in depth, though __post_init__ already did)
        for k, v in self.metrics.items():
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                raise ValueError(f"metric {k!r} must be number")
            if not math.isfinite(float(v)):
                raise ValueError(f"metric {k!r} is non-finite: {v}")
        if self.cost is not None and not math.isfinite(float(self.cost)):
            raise ValueError(f"cost is non-finite: {self.cost}")
        if not math.isfinite(float(self.runtime_seconds)):
            raise ValueError("runtime_seconds is non-finite")
        # validate artifacts outside
        for art in self.artifacts:
            _validate_artifact_path(str(art.path), run_dir)
        # ensure parent exists
        path.parent.mkdir(parents=True, exist_ok=True)
        # ensure timestamps are timezone-aware
        started = self.started_at
        finished = self.finished_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=timezone.utc)
        if finished.tzinfo is None:
            finished = finished.replace(tzinfo=timezone.utc)
        data = {
            "artifacts": [{"path": str(a.path)} for a in self.artifacts],
            "checkpoint": self.checkpoint,
            "cost": self.cost,
            "finished_at": finished.isoformat(),
            "metrics": dict(self.metrics),
            "provenance": dict(self.provenance) if self.provenance is not None else None,
            "runtime_seconds": float(self.runtime_seconds),
            "schema_version": int(self.schema_version),
            "started_at": started.isoformat(),
            "status": self.status,
        }
        # Use allow_nan=False to ensure we don't silently write inf
        text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
        # atomic write via tmp
        tmp = path.with_suffix(path.suffix + ".tmp")
        # handle case where suffix is .json -> .json.tmp, good
        # If path has no suffix, with_suffix will add .tmp, handle differently
        if path.suffix == "":
            tmp = Path(str(path) + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        # replace
        tmp.replace(path)

    @classmethod
    def read(cls, path: Path) -> RunResult:
        """Deserialize from JSON file at path.

        Validates schema_version, metrics finite, artifact paths inside run_dir.
        """
        path = Path(path)
        run_dir = path.parent
        text = path.read_text(encoding="utf-8")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise ValueError(f"invalid json: {e}") from e
        if not isinstance(data, dict):
            raise ValueError("result json must be object")
        # schema_version
        if "schema_version" not in data:
            raise ValueError("missing schema_version")
        sv = data["schema_version"]
        if not isinstance(sv, int):
            raise ValueError("schema_version must be int")
        if sv != RESULT_SCHEMA_VERSION:
            raise ValueError(f"unsupported schema_version: {sv}")
        # status
        status = data.get("status")
        if status not in VALID_STATUSES:
            raise ValueError(f"invalid status: {status}")
        # metrics
        metrics = data.get("metrics", {})
        if not isinstance(metrics, dict):
            raise ValueError("metrics must be dict")
        for k, v in metrics.items():
            if not isinstance(k, str):
                raise ValueError("metric key must be str")
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                raise ValueError(f"metric {k!r} must be number")
            if not math.isfinite(float(v)):
                raise ValueError(f"metric {k!r} is non-finite: {v}")
        # artifacts
        artifacts_raw = data.get("artifacts", [])
        if not isinstance(artifacts_raw, list):
            raise ValueError("artifacts must be list")
        artifacts: list[ArtifactRef] = []
        for item in artifacts_raw:
            if not isinstance(item, dict):
                raise ValueError("artifact must be object")
            if "path" not in item:
                raise ValueError("artifact missing path")
            pstr = item["path"]
            if not isinstance(pstr, str):
                raise ValueError("artifact path must be str")
            _validate_artifact_path(pstr, run_dir)
            artifacts.append(ArtifactRef(path=Path(pstr)))
        # checkpoint
        checkpoint = data.get("checkpoint")
        if checkpoint is not None and not isinstance(checkpoint, str):
            raise ValueError("checkpoint must be str or None")
        # timestamps
        started_at_str = data.get("started_at")
        finished_at_str = data.get("finished_at")
        if not isinstance(started_at_str, str) or not isinstance(finished_at_str, str):
            raise ValueError("started_at and finished_at must be str")
        try:
            started_at = datetime.fromisoformat(started_at_str)
            finished_at = datetime.fromisoformat(finished_at_str)
        except Exception as e:
            raise ValueError(f"invalid timestamp: {e}") from e
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        if finished_at.tzinfo is None:
            finished_at = finished_at.replace(tzinfo=timezone.utc)
        # runtime
        runtime_seconds = data.get("runtime_seconds")
        if runtime_seconds is None:
            runtime_seconds = (finished_at - started_at).total_seconds()
            if runtime_seconds < 0:
                runtime_seconds = 0.0
        else:
            if not isinstance(runtime_seconds, (int, float)) or isinstance(runtime_seconds, bool):
                raise ValueError("runtime_seconds must be number")
            if not math.isfinite(float(runtime_seconds)):
                raise ValueError("runtime_seconds must be finite")
            runtime_seconds = float(runtime_seconds)
        # cost
        cost = data.get("cost")
        if cost is not None:
            if not isinstance(cost, (int, float)) or isinstance(cost, bool):
                raise ValueError("cost must be number or None")
            if not math.isfinite(float(cost)):
                raise ValueError(f"cost is non-finite: {cost}")
            cost = float(cost)
        # provenance
        provenance = data.get("provenance")
        if provenance is not None and not isinstance(provenance, dict):
            raise ValueError("provenance must be dict or None")
        return cls(
            status=status,  # type: ignore[arg-type]
            metrics=metrics,
            artifacts=tuple(artifacts),
            checkpoint=checkpoint,
            started_at=started_at,
            finished_at=finished_at,
            runtime_seconds=float(runtime_seconds),
            cost=cost,
            provenance=provenance,
            schema_version=sv,
        )
