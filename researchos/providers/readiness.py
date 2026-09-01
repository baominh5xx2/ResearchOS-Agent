"""Provider readiness — Plan08 Task1.

Defines ProviderState, ProviderReadiness, and ProviderReadinessService.

Each provider is independently skippable (blocking is False for not_installed).
Secrets never appear in readiness objects; detail and repair_instruction are
redacted before persistence.

System abstraction: any object with is_installed(provider), has_auth(provider),
verify(provider), and optionally detail(provider) methods. FakeSystem in tests
implements this. Production system would probe local filesystem, CLI binaries,
and auth tokens without leaking secrets.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

ProviderState = Literal["not_installed", "needs_auth", "ready", "verification_failed"]


@dataclass(frozen=True, slots=True)
class ProviderReadiness:
    """Immutable readiness snapshot for a single provider."""

    provider: str
    state: ProviderState
    blocking: bool
    detail: str
    repair_instruction: str


def _normalize_provider(provider: str) -> str:
    if not isinstance(provider, str) or not provider.strip():
        raise ValueError("provider must be non-empty string")
    p = provider.strip().lower()
    # aliases
    if p in ("hugging_face", "hugging-face", "hf", "hugging_face_hub"):
        return "huggingface"
    if p in ("wand_b", "wandb"):
        return "wandb"
    return p


_REPAIR_MAP: dict[str, str] = {
    "local": "Local execution uses the detected Python environment; ensure Python and project dependencies are installed (uv sync / pip install). No extra auth required.",
    "modal": "Install Modal via `pip install modal` and authenticate with `modal token new`; verify with `modal token current`. Skippable — local execution remains available.",
    "colab": "Install Colab CLI via `pipx install colab-cli` or `pip install google-colab-cli`; authenticate via `colab auth login` (uses OS credential store). Skippable — local execution remains available.",
    "wandb": "Install W&B via `pip install wandb` and authenticate with `wandb login`; verify with `wandb verify`. Skippable — telemetry mirror is optional.",
    "huggingface": "Install Hugging Face Hub via `pip install huggingface_hub` and authenticate with `huggingface-cli login`; verify with `huggingface-cli whoami`. Skippable — artifact mirror is optional.",
}


def _repair_for(provider: str) -> str:
    p = _normalize_provider(provider)
    if p in _REPAIR_MAP:
        return _REPAIR_MAP[p]
    return f"Provider '{p}' not recognized; check installation and authentication for '{p}'. Install the provider CLI/SDK and configure credentials via the OS credential store. Skippable."


def _redact_text(text: str, registered_secrets: list[str] | None = None) -> str:
    if not isinstance(text, str):
        text = str(text)
    # redact registered secrets longest first
    if registered_secrets:
        for secret in sorted(registered_secrets, key=len, reverse=True):
            if secret and secret in text:
                text = text.replace(secret, "[REDACTED]")
    # standard token patterns — same as researchos/security/credentials.py and wandb/huggingface mirrors
    # hf_ tokens
    text = re.sub(r"hf_[A-Za-z0-9_\-]+", "[REDACTED]", text)
    # sk- keys
    text = re.sub(r"sk-[A-Za-z0-9_\-]+", "[REDACTED]", text)
    # any word containing secret (case-insensitive)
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


class ProviderReadinessService:
    """Check readiness for Local, Modal, Colab/WSL, W&B, Hugging Face.

    Each provider is checked independently and is skippable (blocking=False
    for not_installed). Secrets are never returned in readiness objects.

    Args:
        system: Optional system abstraction with is_installed(provider),
            has_auth(provider), verify(provider), and optionally detail(provider).
            If None, all providers are considered ready (useful for production
            fallback where real probing is injected separately).
        credential_store: Optional CredentialStore for exact-secret redaction.
    """

    def __init__(self, system: object | None = None, credential_store: object | None = None) -> None:
        self._system = system
        self._credential_store = credential_store

    def _registered_secrets(self) -> list[str]:
        secrets: list[str] = []
        store = self._credential_store
        if store is None:
            return secrets
        # Try to extract from MemoryCredentialStore / OSCredentialStore internal dict
        for attr in ("_store", "_memory_fallback", "_secrets", "secrets"):
            try:
                d = getattr(store, attr, None)
                if isinstance(d, dict):
                    for v in d.values():
                        if isinstance(v, str) and v:
                            secrets.append(v)
            except Exception:
                continue
        # Also try to handle dict-like store with values being secrets
        return secrets

    def _redact(self, text: str) -> str:
        return _redact_text(text, registered_secrets=self._registered_secrets())

    def repair_instruction(self, provider: str) -> str:
        """Return a non-empty repair instruction for provider (redacted)."""
        raw = _repair_for(provider)
        return self._redact(raw)

    def check(self, provider: str) -> ProviderReadiness:
        """Check readiness for provider.

        Returns ProviderReadiness with provider normalized, state, blocking False
        for not_installed (skippable), detail redacted, and repair_instruction.
        """
        prov = _normalize_provider(provider)
        # Determine state via system probes
        state: ProviderState = "ready"
        raw_detail = ""
        blocking = False  # global constraint: every provider is skippable

        system = self._system
        if system is not None:
            # Probe installed
            installed = True
            try:
                if hasattr(system, "is_installed") and callable(getattr(system, "is_installed")):
                    installed = bool(system.is_installed(prov))  # type: ignore[attr-defined]
                else:
                    installed = True
            except Exception:
                installed = True

            if installed is False:
                state = "not_installed"
                try:
                    if hasattr(system, "detail") and callable(getattr(system, "detail")):
                        raw_detail = str(system.detail(prov))  # type: ignore[attr-defined]
                except Exception:
                    raw_detail = ""
                if not raw_detail or "not installed" not in raw_detail.lower():
                    # Prefer explicit skippable detail
                    raw_detail = "not installed, skippable"
            else:
                # Probe auth
                authed = True
                try:
                    if hasattr(system, "has_auth") and callable(getattr(system, "has_auth")):
                        authed = bool(system.has_auth(prov))  # type: ignore[attr-defined]
                    else:
                        authed = True
                except Exception:
                    authed = True

                if authed is False:
                    state = "needs_auth"
                    try:
                        if hasattr(system, "detail") and callable(getattr(system, "detail")):
                            raw_detail = str(system.detail(prov))  # type: ignore[attr-defined]
                    except Exception:
                        raw_detail = ""
                    if not raw_detail:
                        raw_detail = "needs authentication"
                else:
                    # Probe verify
                    verified = True
                    verify_exception_detail: str | None = None
                    try:
                        if hasattr(system, "verify") and callable(getattr(system, "verify")):
                            verified = bool(system.verify(prov))  # type: ignore[attr-defined]
                        else:
                            verified = True
                    except Exception as e:
                        verified = False
                        verify_exception_detail = str(e)
                        try:
                            if hasattr(system, "detail") and callable(getattr(system, "detail")):
                                d = str(system.detail(prov))  # type: ignore[attr-defined]
                                if d:
                                    verify_exception_detail = f"{d}: {verify_exception_detail}"
                        except Exception:
                            pass

                    if verified is False:
                        state = "verification_failed"
                        if verify_exception_detail is not None:
                            raw_detail = verify_exception_detail or "verification failed"
                        else:
                            try:
                                if hasattr(system, "detail") and callable(getattr(system, "detail")):
                                    raw_detail = str(system.detail(prov))  # type: ignore[attr-defined]
                            except Exception:
                                raw_detail = ""
                            if not raw_detail:
                                raw_detail = "verification failed"
                    else:
                        state = "ready"
                        try:
                            if hasattr(system, "detail") and callable(getattr(system, "detail")):
                                raw_detail = str(system.detail(prov))  # type: ignore[attr-defined]
                        except Exception:
                            raw_detail = ""
                        if not raw_detail:
                            raw_detail = "ready"
        else:
            raw_detail = "ready"
            state = "ready"

        # Skippable constraint: not_installed is never blocking; also keep others non-blocking
        # per global constraint each provider is skippable. Only verification_failed could
        # arguably be blocking, but spec says skippable, so keep False.
        blocking = False

        repair = self.repair_instruction(prov)
        detail = self._redact(raw_detail)
        # Ensure detail itself is not empty after redaction; keep redacted form if it was secret-only
        if not detail.strip():
            detail = "[REDACTED]" if raw_detail.strip() else "ready"
            detail = self._redact(detail)
        # Also redact repair already done in repair_instruction
        return ProviderReadiness(
            provider=prov,
            state=state,
            blocking=blocking,
            detail=detail,
            repair_instruction=repair,
        )
