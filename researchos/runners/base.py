"""Runner contract — Plan04 Task1.

Defines RunRequest, RemoteBundle, RemoteStatus, RunObserver, RunnerHandle, ExperimentRunner.

RunRequest is immutable and validated. RemoteBundle/RemoteStatus are for Plan05.
RunnerHandle and ExperimentRunner are abstract bases.
"""

from __future__ import annotations

import abc
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

from researchos.experiments.identity import RunInputs

# Prevent circular import of RunResult at runtime for type hints
try:
    from researchos.experiments.result import RunResult
except Exception:  # pragma: no cover - during import ordering
    RunResult = object  # type: ignore


@dataclass(frozen=True, slots=True)
class RunRequest:
    """Immutable request to run an experiment.

    Attributes:
        run_id: unique run identifier
        project_id: owning project
        session_id: gateway session
        worktree: hypothesis worktree path (immutable commit)
        run_dir: .researchos/runs/<run_id> directory
        argv: command to execute (e.g., ["python", "train.py"])
        inputs: frozen RunInputs for identity
        environment: env mapping (str->str)
    """

    run_id: str
    project_id: str
    session_id: str
    worktree: Path
    run_dir: Path
    argv: tuple[str, ...]
    inputs: RunInputs
    environment: Mapping[str, str]

    def __post_init__(self) -> None:
        if not isinstance(self.run_id, str) or not self.run_id.strip():
            raise ValueError("run_id must be non-empty string")
        if not isinstance(self.project_id, str) or not self.project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(self.session_id, str) or not self.session_id.strip():
            raise ValueError("session_id must be non-empty string")
        # worktree
        if not isinstance(self.worktree, Path):
            # allow str convertible
            try:
                p = Path(str(self.worktree))
                object.__setattr__(self, "worktree", p)
            except Exception as e:
                raise ValueError(f"worktree must be Path: {e}") from e
        if not str(self.worktree).strip():
            raise ValueError("worktree must be non-empty path")
        # run_dir
        if not isinstance(self.run_dir, Path):
            try:
                p = Path(str(self.run_dir))
                object.__setattr__(self, "run_dir", p)
            except Exception as e:
                raise ValueError(f"run_dir must be Path: {e}") from e
        if not str(self.run_dir).strip():
            raise ValueError("run_dir must be non-empty path")
        # argv
        if not isinstance(self.argv, (list, tuple)):
            raise ValueError("argv must be sequence of str")
        argv_tuple = tuple(self.argv)
        if len(argv_tuple) == 0:
            raise ValueError("argv must be non-empty")
        for item in argv_tuple:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"argv entries must be non-empty str, got {item!r}")
        object.__setattr__(self, "argv", argv_tuple)
        # inputs
        if not isinstance(self.inputs, RunInputs):
            raise ValueError("inputs must be RunInputs")
        # environment
        if not isinstance(self.environment, Mapping):
            raise ValueError("environment must be mapping")
        env_copy: dict[str, str] = {}
        for k, v in self.environment.items():
            if not isinstance(k, str):
                raise ValueError(f"environment key must be str, got {type(k)}")
            if not isinstance(v, str):
                raise ValueError(f"environment value for {k!r} must be str, got {type(v)}")
            env_copy[k] = v
        object.__setattr__(self, "environment", MappingProxyType(env_copy))


@dataclass(frozen=True, slots=True)
class RemoteBundle:
    """Bundle for remote runners (Plan05).

    Attributes:
        source_archive: path to source tar/zip
        manifest_path: path to project.yaml
        config_path: path to experiment config
        lockfiles: sequence of lockfiles
        environment_manifest_hash: hash of environment manifest
    """

    source_archive: Path
    manifest_path: Path
    config_path: Path
    lockfiles: tuple[Path, ...]
    environment_manifest_hash: str

    def __post_init__(self) -> None:
        # source_archive
        if not isinstance(self.source_archive, Path):
            object.__setattr__(self, "source_archive", Path(str(self.source_archive)))
        if not str(self.source_archive).strip():
            raise ValueError("source_archive must be non-empty path")
        # manifest_path
        if not isinstance(self.manifest_path, Path):
            object.__setattr__(self, "manifest_path", Path(str(self.manifest_path)))
        if not str(self.manifest_path).strip():
            raise ValueError("manifest_path must be non-empty path")
        # config_path
        if not isinstance(self.config_path, Path):
            object.__setattr__(self, "config_path", Path(str(self.config_path)))
        if not str(self.config_path).strip():
            raise ValueError("config_path must be non-empty path")
        # lockfiles
        if not isinstance(self.lockfiles, (list, tuple)):
            raise ValueError("lockfiles must be sequence")
        lf_tuple = tuple(Path(str(p)) if not isinstance(p, Path) else p for p in self.lockfiles)
        object.__setattr__(self, "lockfiles", lf_tuple)
        # hash
        if not isinstance(self.environment_manifest_hash, str) or not self.environment_manifest_hash.strip():
            raise ValueError("environment_manifest_hash must be non-empty string")


@dataclass(frozen=True, slots=True)
class RemoteStatus:
    """Status for remote runners (Plan05).

    Attributes:
        state: e.g., pending/running/completed/failed
        detail: optional detail string
    """

    state: str
    detail: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.state, str) or not self.state.strip():
            raise ValueError("state must be non-empty string")
        if not isinstance(self.detail, str):
            raise ValueError("detail must be str")


class RunObserver(Protocol):
    """Observer for runner events."""

    def on_start(self, request: RunRequest) -> None:
        ...

    def on_progress(self, request: RunRequest, message: str) -> None:
        ...

    def on_complete(self, request: RunRequest, result: object) -> None:
        ...


class RunnerHandle(abc.ABC):
    """Handle for a submitted run."""

    @abc.abstractmethod
    def wait(self, timeout: float | None = None) -> RunResult:  # type: ignore[valid-type]
        """Wait for completion and return RunResult."""
        raise NotImplementedError

    @property
    @abc.abstractmethod
    def is_running(self) -> bool:
        raise NotImplementedError

    @abc.abstractmethod
    def cancel(self) -> None:
        raise NotImplementedError


class ExperimentRunner(abc.ABC):
    """Abstract runner contract."""

    @abc.abstractmethod
    def submit(self, request: RunRequest, observer: RunObserver) -> RunnerHandle:  # type: ignore[valid-type]
        raise NotImplementedError
