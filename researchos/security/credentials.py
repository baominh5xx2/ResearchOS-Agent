"""Secure credential boundaries — Plan08 Task1.

Defines CredentialRef, CredentialStore ABC, MemoryCredentialStore (test fake),
and OSCredentialStore (OS-specific production adapter using keyring or file).

Secrets never appear in manifests, DB events, Git, logs, or notifications;
all text persisted via `redact` is sanitized for registered secrets and
standard token patterns (hf_, sk-, secret, token) before persistence.
"""

from __future__ import annotations

import abc
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Tuple


@dataclass(frozen=True, slots=True)
class CredentialRef:
    """Reference to a stored credential."""

    provider: str
    key: str = "default"

    def __post_init__(self) -> None:
        if not isinstance(self.provider, str) or not self.provider.strip():
            raise ValueError("provider must be non-empty string")
        if not isinstance(self.key, str) or not self.key.strip():
            raise ValueError("key must be non-empty string")
        # normalize
        p = self.provider.strip()
        k = self.key.strip()
        if p != self.provider:
            object.__setattr__(self, "provider", p)
        if k != self.key:
            object.__setattr__(self, "key", k)


class CredentialStore(abc.ABC):
    """Abstract credential store."""

    @abc.abstractmethod
    def get(self, ref: CredentialRef) -> str:
        """Return secret for ref or raise KeyError."""
        raise NotImplementedError

    @abc.abstractmethod
    def set(self, ref: CredentialRef, secret: str) -> None:
        """Store secret for ref."""
        raise NotImplementedError

    @abc.abstractmethod
    def redact(self, text: str) -> str:
        """Return text with registered secrets and token patterns replaced by [REDACTED]."""
        raise NotImplementedError


def _redact_patterns(text: str, registered_secrets: list[str] | None = None) -> str:
    if not isinstance(text, str):
        text = str(text)
    # redact registered secrets longest first
    if registered_secrets:
        for secret in sorted(registered_secrets, key=len, reverse=True):
            if secret and secret in text:
                text = text.replace(secret, "[REDACTED]")
    # standard patterns — same as wandb/huggingface mirrors and readiness
    text = re.sub(r"hf_[A-Za-z0-9_\-]+", "[REDACTED]", text)
    text = re.sub(r"sk-[A-Za-z0-9_\-]+", "[REDACTED]", text)
    text = re.sub(r"[A-Za-z0-9_\-]*secret[A-Za-z0-9_\-]*", "[REDACTED]", text, flags=re.IGNORECASE)
    # any word containing token (case-insensitive) — but not bare word "token" itself
    # (bare "token" appears in static help text, e.g. "modal token new", and must not be redacted)
    def _token_repl(m: re.Match[str]) -> str:
        s = m.group(0)
        if s.lower() == "token":
            return s
        return "[REDACTED]"

    text = re.sub(r"[A-Za-z0-9_\-]*token[A-Za-z0-9_\-]*", _token_repl, text, flags=re.IGNORECASE)
    return text


class MemoryCredentialStore(CredentialStore):
    """In-memory credential store — test fake and fallback.

    Stores secrets in a dict and redacts them plus standard token patterns.
    """

    def __init__(self) -> None:
        self._store: Dict[Tuple[str, str], str] = {}

    def _norm_key(self, ref: CredentialRef) -> Tuple[str, str]:
        if not isinstance(ref, CredentialRef):
            raise ValueError("ref must be CredentialRef")
        return (ref.provider.strip().lower(), ref.key.strip())

    def get(self, ref: CredentialRef) -> str:
        key = self._norm_key(ref)
        if key not in self._store:
            raise KeyError(f"credential not found for {ref.provider}:{ref.key}")
        return self._store[key]

    def set(self, ref: CredentialRef, secret: str) -> None:
        if not isinstance(ref, CredentialRef):
            raise ValueError("ref must be CredentialRef")
        if not isinstance(secret, str) or not secret:
            raise ValueError("secret must be non-empty string")
        key = self._norm_key(ref)
        self._store[key] = secret

    def redact(self, text: str) -> str:
        secrets = list(self._store.values())
        return _redact_patterns(text, registered_secrets=secrets)


class OSCredentialStore(CredentialStore):
    """OS-specific production credential store.

    Tries keyring first (OS credential store), falls back to a file under
    get_hermes_home() or ~/.hermes. Secrets are never written to logs or DB
    — callers must redact text via `redact` before persistence.

    The file fallback stores JSON with restricted permissions (0o600 on POSIX).
    """

    def __init__(self, service_name: str = "hermes-researchos") -> None:
        self.service_name = service_name
        self._memory_fallback: Dict[Tuple[str, str], str] = {}
        # lazy keyring
        try:
            import keyring  # type: ignore

            self._keyring = keyring
            # probe
            try:
                self._keyring.get_password(service_name, "__probe__")
            except Exception:
                pass
        except Exception:
            self._keyring = None  # type: ignore[assignment]

        # file fallback path — profile-aware via get_hermes_home
        try:
            from hermes_constants import get_hermes_home

            base = get_hermes_home()
        except Exception:
            base = Path.home() / ".hermes"
        self._file_path = Path(base) / "researchos-credentials.json"
        self._file_cache: Dict[str, str] | None = None

    def _file_key(self, ref: CredentialRef) -> str:
        return f"{ref.provider.strip().lower()}:{ref.key.strip()}"

    def _load_file(self) -> Dict[str, str]:
        if self._file_cache is not None:
            return self._file_cache
        try:
            if self._file_path.is_file():
                data = json.loads(self._file_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    # ensure str values
                    out = {str(k): str(v) for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}
                    self._file_cache = out
                    return out
        except Exception:
            pass
        self._file_cache = {}
        return self._file_cache

    def _save_file(self) -> None:
        try:
            self._file_path.parent.mkdir(parents=True, exist_ok=True)
            data = self._load_file()
            # merge memory fallback into file cache before save
            for (prov, key), secret in self._memory_fallback.items():
                data[f"{prov}:{key}"] = secret
            self._file_path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
            # restrict permissions on POSIX
            try:
                import os

                os.chmod(self._file_path, 0o600)
            except Exception:
                pass
            self._file_cache = data
        except Exception:
            pass

    def _norm_ref(self, ref: CredentialRef) -> CredentialRef:
        if not isinstance(ref, CredentialRef):
            raise ValueError("ref must be CredentialRef")
        return ref

    def get(self, ref: CredentialRef) -> str:
        ref = self._norm_ref(ref)
        key = self._file_key(ref)
        # try keyring first
        if self._keyring is not None:
            try:
                val = self._keyring.get_password(self.service_name, key)
                if isinstance(val, str) and val:
                    return val
            except Exception:
                pass
        # try file
        try:
            data = self._load_file()
            if key in data:
                return data[key]
        except Exception:
            pass
        # memory fallback
        norm = (ref.provider.strip().lower(), ref.key.strip())
        if norm in self._memory_fallback:
            return self._memory_fallback[norm]
        raise KeyError(f"credential not found for {ref.provider}:{ref.key}")

    def set(self, ref: CredentialRef, secret: str) -> None:
        ref = self._norm_ref(ref)
        if not isinstance(secret, str) or not secret:
            raise ValueError("secret must be non-empty string")
        key = self._file_key(ref)
        norm = (ref.provider.strip().lower(), ref.key.strip())
        # try keyring
        stored = False
        if self._keyring is not None:
            try:
                self._keyring.set_password(self.service_name, key, secret)
                stored = True
            except Exception:
                stored = False
        if not stored:
            # file fallback
            try:
                data = self._load_file()
                data[key] = secret
                self._memory_fallback[norm] = secret
                self._save_file()
                stored = True
            except Exception:
                self._memory_fallback[norm] = secret
        if not stored:
            self._memory_fallback[norm] = secret

    def redact(self, text: str) -> str:
        # collect registered secrets from all backends for exact replacement
        secrets: list[str] = []
        # memory fallback
        secrets.extend(self._memory_fallback.values())
        # file cache
        try:
            data = self._load_file()
            secrets.extend(data.values())
        except Exception:
            pass
        # keyring is not enumerable reliably; we rely on pattern redaction for those
        # also include pattern redaction via helper
        return _redact_patterns(text, registered_secrets=secrets)


# Alias for production adapter selection
KeyringCredentialStore = OSCredentialStore
FileCredentialStore = OSCredentialStore

__all__ = [
    "CredentialRef",
    "CredentialStore",
    "MemoryCredentialStore",
    "OSCredentialStore",
    "KeyringCredentialStore",
    "FileCredentialStore",
]
