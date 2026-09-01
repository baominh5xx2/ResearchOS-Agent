"""Immutable launch identity — Plan03 Task3.

Run identity freezes commit, manifest hash, config, dataset, seed, runner,
and environment hash. Identical completed runs are reused rather than
submitted again (reuse logic lives in scheduler, not here).

Canonical identity: JSON envelope of all RunInputs fields with config deep-sorted,
serialized via json.dumps(sort_keys=True, ensure_ascii=False, separators=(",", ":")),
then SHA-256 hexdigest.

Validation: commit, manifest_hash, dataset_id, runner, environment_hash must be
non-empty strings; seed must be int; config must be a mapping.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any


def _deep_freeze_config(obj: object) -> object:
    """Recursively freeze config for immutability.

    Mirrors researchos.domain.events._deep_freeze:
    - dict/Mapping -> MappingProxyType
    - list/tuple -> tuple
    - set/frozenset -> frozenset
    """
    if isinstance(obj, dict):
        return MappingProxyType({k: _deep_freeze_config(v) for k, v in obj.items()})
    if isinstance(obj, list):
        return tuple(_deep_freeze_config(v) for v in obj)  # type: ignore[return-value]
    if isinstance(obj, tuple):
        return tuple(_deep_freeze_config(v) for v in obj)  # type: ignore[return-value]
    if isinstance(obj, set):
        return frozenset(_deep_freeze_config(v) for v in obj)  # type: ignore[return-value]
    if isinstance(obj, frozenset):
        return frozenset(_deep_freeze_config(v) for v in obj)  # type: ignore[return-value]
    if isinstance(obj, Mapping):
        # MappingProxyType, OrderedDict, etc.
        return MappingProxyType({k: _deep_freeze_config(v) for k, v in obj.items()})
    return obj


def _deep_canonicalize(obj: Any) -> Any:
    """Recursively sort dict keys deterministically; preserve list order.

    - dict/MappingProxyType/Mapping -> new dict with sorted keys and canonicalized values
    - list/tuple -> list with canonicalized elements (order preserved)
    - set/frozenset -> sorted list with canonicalized elements
    - other -> unchanged
    """
    if isinstance(obj, dict):
        # sort keys by string representation for determinism
        return {k: _deep_canonicalize(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (list, tuple)):
        return [_deep_canonicalize(x) for x in obj]
    if isinstance(obj, (set, frozenset)):
        # sort by repr for determinism; canonicalize elements first
        try:
            return sorted((_deep_canonicalize(x) for x in obj), key=lambda x: repr(x))
        except TypeError:
            return [_deep_canonicalize(x) for x in sorted(obj, key=lambda x: str(x))]
    # Mapping but not dict (e.g., OrderedDict, MappingProxyType) — treat as dict
    if isinstance(obj, Mapping):
        return {k: _deep_canonicalize(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    return obj


@dataclass(frozen=True, slots=True)
class RunInputs:
    """Immutable run inputs for reproducible experiment identity.

    Attributes:
        commit: Git commit SHA
        manifest_hash: hash of project.yaml manifest
        config: experiment config mapping (must be mapping)
        dataset_id: dataset identity string
        seed: integer seed
        runner: runner name (local/modal/colab)
        environment_hash: hash of environment fingerprint
    """

    commit: str
    manifest_hash: str
    config: Mapping[str, object]
    dataset_id: str
    seed: int
    runner: str
    environment_hash: str

    def __post_init__(self) -> None:
        # Validate commit
        if not isinstance(self.commit, str) or not self.commit.strip():
            raise ValueError("commit must be non-empty string")
        if not isinstance(self.manifest_hash, str) or not self.manifest_hash.strip():
            raise ValueError("manifest_hash must be non-empty string")
        if not isinstance(self.dataset_id, str) or not self.dataset_id.strip():
            raise ValueError("dataset_id must be non-empty string")
        if not isinstance(self.runner, str) or not self.runner.strip():
            raise ValueError("runner must be non-empty string")
        if not isinstance(self.environment_hash, str) or not self.environment_hash.strip():
            raise ValueError("environment_hash must be non-empty string")
        # seed must be int but not bool
        if not isinstance(self.seed, int) or isinstance(self.seed, bool):
            raise ValueError("seed must be int")
        # config must be mapping
        if not isinstance(self.config, Mapping):
            raise ValueError("config must be a mapping")
        # also reject None config already covered; ensure not empty type check handled
        # config may be empty dict — allowed (still a mapping)
        # Freeze config for immutability — deep copy then deep freeze nested structures
        try:
            config_copy = copy.deepcopy(dict(self.config))
        except Exception as exc:
            raise ValueError(f"config is not deep-copyable: {exc}") from exc
        frozen = _deep_freeze_config(config_copy)
        # _deep_freeze_config returns MappingProxyType for dict/Mapping inputs
        assert isinstance(frozen, MappingProxyType)
        object.__setattr__(self, "config", frozen)  # type: ignore[assignment]

    def identity(self) -> str:
        """Canonical SHA-256 hex digest of all RunInputs fields.

        Envelope:
            {
              "commit": ...,
              "manifest_hash": ...,
              "config": <deep sorted config>,
              "dataset_id": ...,
              "seed": ...,
              "runner": ...,
              "environment_hash": ...
            }

        Returns:
            64-char lowercase hex SHA-256 digest.
        """
        canonical_config = _deep_canonicalize(dict(self.config) if isinstance(self.config, Mapping) else self.config)
        # For config that was Mapping but not dict, ensure dict conversion; _deep_canonicalize handles it
        # If config is dict, canonical_config is dict with sorted keys already; json will sort again
        envelope = {
            "commit": self.commit,
            "config": canonical_config,
            "dataset_id": self.dataset_id,
            "environment_hash": self.environment_hash,
            "manifest_hash": self.manifest_hash,
            "runner": self.runner,
            "seed": self.seed,
        }
        # Use sort_keys=True + compact separators for determinism; ensure_ascii=False per spec
        serialized = json.dumps(envelope, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def same_execution(self, other: RunInputs) -> bool:
        """Return True if other RunInputs has identical identity.

        Args:
            other: another RunInputs to compare

        Returns:
            True if identities match
        """
        if not isinstance(other, RunInputs):
            return False
        return self.identity() == other.identity()
