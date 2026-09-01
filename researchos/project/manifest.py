"""Typed manifest parsing, canonical serialization, and SHA-256 hash for Plan 01 Task 3.

Spec: ProjectManifest must require schema_version, project_id, commands,
environment, datasets, metrics, runners. Canonical YAML serialization sorts
mapping keys before SHA-256 hashing.
"""

from __future__ import annotations

import hashlib
import copy
from dataclasses import dataclass
from typing import Any, Mapping

import yaml


_REQUIRED_FIELDS = [
    "schema_version",
    "project_id",
    "commands",
    "environment",
    "datasets",
    "metrics",
    "runners",
]


def _deep_sort(value: Any) -> Any:
    """Recursively sort mapping keys for canonicalization.

    For dicts, return new dict with sorted keys and deep-sorted values.
    For lists, deep-sort each element (but preserve order — lists are ordered).
    For other types, return as-is.
    """
    if isinstance(value, dict):
        return {k: _deep_sort(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, list):
        return [_deep_sort(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_deep_sort(v) for v in value)
    return value


@dataclass(frozen=True, slots=True)
class ProjectManifest:
    """Typed wrapper around raw manifest dict.

    Stores a deep-copied, validated dict. Provides canonical YAML and hash.
    """

    _data: Mapping[str, Any]

    def __init__(self, data: Mapping[str, Any]) -> None:
        # Use object.__setattr__ because frozen
        # Deep copy to isolate from caller
        copied = copy.deepcopy(dict(data))
        object.__setattr__(self, "_data", copied)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ProjectManifest:
        """Validate and create manifest.

        Raises ValueError if required fields missing.
        """
        if not isinstance(data, Mapping):
            raise ValueError("manifest must be a mapping")
        for field in _REQUIRED_FIELDS:
            if field not in data:
                raise ValueError(f"manifest missing required field: {field}")
        # Additional shallow validation: ensure non-empty where applicable
        if not isinstance(data["project_id"], str) or not str(data["project_id"]).strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(data["schema_version"], int):
            # Allow int-like? spec says schema_version required, expect int
            raise ValueError("schema_version must be int")
        # Return instance (deep copy happens in __init__)
        return cls(data)

    def to_dict(self) -> dict[str, Any]:
        """Return deep copy of internal dict."""
        return copy.deepcopy(dict(self._data))

    def to_yaml(self) -> str:
        """Canonical YAML serialization with sorted keys.

        Uses yaml.safe_dump with sort_keys=True for determinism.
        """
        # Deep-sort before dump to ensure nested dicts also sorted
        canonical = _deep_sort(dict(self._data))
        # Use safe_dump with sort_keys=True, default_flow_style=False for readability
        # Ensure we produce consistent output across PyYAML versions
        return yaml.safe_dump(canonical, sort_keys=True, allow_unicode=True)

    def fingerprint(self) -> str:
        """SHA-256 hex digest of canonical YAML bytes.

        Stable for mapping order per spec test.
        """
        yaml_str = self.to_yaml()
        # Encode as utf-8 before hashing
        return hashlib.sha256(yaml_str.encode("utf-8")).hexdigest()

    # Convenience accessors for common fields
    @property
    def project_id(self) -> str:
        return str(self._data["project_id"])

    @property
    def schema_version(self) -> int:
        return int(self._data["schema_version"])

    @property
    def raw(self) -> Mapping[str, Any]:
        return copy.deepcopy(dict(self._data))
