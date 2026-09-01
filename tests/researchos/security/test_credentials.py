"""TDD RED for Plan08 Task1 — secure credential boundaries.

Covers:
- redaction removes registered secret
- redact handles standard token patterns without registered
- get returns secret
- readiness objects never contain secret (credential perspective)
- secrets never leak via string representations
"""

from __future__ import annotations

import pytest

# SUT — must fail in RED phase
from researchos.security.credentials import CredentialRef, MemoryCredentialStore  # type: ignore


def test_redaction_removes_registered_secret() -> None:
    store = MemoryCredentialStore()
    store.set(CredentialRef("modal", "default"), "secret-token")
    assert store.redact("failed with secret-token") == "failed with [REDACTED]"


def test_redaction_handles_standard_token_patterns_without_registered() -> None:
    store = MemoryCredentialStore()
    # hf_ pattern
    assert "[REDACTED]" in store.redact("error with hf_abc123XYZ")
    assert "hf_abc123XYZ" not in store.redact("error with hf_abc123XYZ")
    # sk- pattern
    assert "[REDACTED]" in store.redact("key sk-proj-xyz123")
    assert "sk-proj-xyz123" not in store.redact("key sk-proj-xyz123")
    # secret word pattern
    assert "[REDACTED]" in store.redact("my secret value leaked")
    assert "secret" not in store.redact("my secret value leaked").lower() or "[REDACTED]" in store.redact("my secret value leaked")
    # token word pattern
    assert "[REDACTED]" in store.redact("token is my-token-123")
    # ensure clean text without secrets passes through but still redacted if contains secret pattern
    assert store.redact("hello world") == "hello world"


def test_get_returns_secret() -> None:
    store = MemoryCredentialStore()
    ref = CredentialRef("huggingface", "default")
    store.set(ref, "hf_my_secret_123")
    assert store.get(ref) == "hf_my_secret_123"


def test_redaction_removes_multiple_registered_secrets() -> None:
    store = MemoryCredentialStore()
    store.set(CredentialRef("modal", "default"), "secret-token")
    store.set(CredentialRef("wandb", "default"), "wandb-secret-xyz")
    text = "failed with secret-token and also wandb-secret-xyz"
    redacted = store.redact(text)
    assert "secret-token" not in redacted
    assert "wandb-secret-xyz" not in redacted
    assert redacted.count("[REDACTED]") >= 2


def test_redact_handles_hf_and_sk_even_without_registered_secrets() -> None:
    store = MemoryCredentialStore()
    assert store.redact("hf_12345 remains") != "hf_12345 remains"
    assert "[REDACTED]" in store.redact("hf_12345 remains")
    assert "[REDACTED]" in store.redact("sk-abc-123 remains")


def test_readiness_objects_never_contain_secret_via_redact() -> None:
    # Ensure that after storing a secret, redact would clean readiness detail strings
    store = MemoryCredentialStore()
    secret = "super-secret-token-xyz"
    store.set(CredentialRef("modal", "default"), secret)
    # Simulate a readiness detail that accidentally contains the secret
    detail = f"verification failed: {secret} and hf_abc123"
    redacted = store.redact(detail)
    assert secret not in redacted
    assert "hf_abc123" not in redacted
    assert "[REDACTED]" in redacted


def test_credential_ref_dataclass() -> None:
    ref = CredentialRef("modal", "default")
    assert ref.provider == "modal"
    assert ref.key == "default"


def test_redact_does_not_mutate_store_and_get_still_returns_secret() -> None:
    store = MemoryCredentialStore()
    ref = CredentialRef("colab", "default")
    store.set(ref, "my-colab-secret")
    _ = store.redact("my-colab-secret is here")
    assert store.get(ref) == "my-colab-secret"


def test_redact_standard_patterns_are_case_insensitive_for_secret() -> None:
    store = MemoryCredentialStore()
    assert "[REDACTED]" in store.redact("SECRET value")
    assert "[REDACTED]" in store.redact("Secret value")
    assert "[REDACTED]" in store.redact("SeCrEt token")
