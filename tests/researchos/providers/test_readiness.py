"""TDD RED for Plan08 Task1 — provider readiness.

Covers:
- Missing colab CLI is skippable not fatal
- Each provider across states with blocking False for not_installed
- repair_instruction returns string per provider
- readiness objects never contain secret
"""

from __future__ import annotations

import pytest

# SUT — will not exist in RED phase, must fail with ModuleNotFoundError
from researchos.providers.readiness import ProviderReadinessService, ProviderReadiness  # type: ignore


class FakeSystem:
    """Fake system abstraction for readiness checks.

    Maps provider -> desired ProviderState.
    Implements is_installed, has_auth, verify, and detail.
    """

    def __init__(self, states: dict[str, str] | None = None) -> None:
        self._states = states or {}

    def is_installed(self, provider: str) -> bool:
        state = self._states.get(provider)
        if state is None:
            # Default for test_missing_colab_cli case: colab not_installed
            if provider == "colab":
                return False
            return True
        return state != "not_installed"

    def has_auth(self, provider: str) -> bool:
        state = self._states.get(provider)
        if state is None:
            return True
        if state == "needs_auth":
            return False
        return True

    def verify(self, provider: str) -> bool:
        state = self._states.get(provider)
        if state is None:
            return True
        if state == "verification_failed":
            return False
        return True

    def detail(self, provider: str) -> str:
        # Allow per-provider detail override via states dict with tuple? Keep simple.
        return f"{provider} detail"


def test_missing_colab_cli_is_skippable_not_fatal() -> None:
    readiness = ProviderReadinessService(FakeSystem()).check("colab")
    assert readiness.state == "not_installed"
    assert readiness.blocking is False


def test_local_not_installed_is_skippable() -> None:
    svc = ProviderReadinessService(FakeSystem({"local": "not_installed"}))
    r = svc.check("local")
    assert r.state == "not_installed"
    assert r.blocking is False
    assert isinstance(r.repair_instruction, str) and r.repair_instruction.strip() != ""


def test_readiness_for_each_provider_with_different_states() -> None:
    providers = ["local", "modal", "colab", "wandb", "huggingface"]
    states = ["not_installed", "needs_auth", "ready", "verification_failed"]
    for provider in providers:
        for state in states:
            svc = ProviderReadinessService(FakeSystem({provider: state}))
            r = svc.check(provider)
            assert r.state == state, f"{provider} expected {state} got {r.state}"
            assert r.provider == provider
            # not_installed must always be non-blocking (skippable)
            if state == "not_installed":
                assert r.blocking is False, f"{provider} not_installed should be non-blocking"
            # repair_instruction must be non-empty string for every provider/state
            instr = svc.repair_instruction(provider)
            assert isinstance(instr, str) and instr.strip() != "", f"repair_instruction empty for {provider}"
            # also readiness object carries repair_instruction
            assert isinstance(r.repair_instruction, str) and r.repair_instruction.strip() != ""
            assert isinstance(r.detail, str)


def test_repair_instruction_returns_string_for_each_provider() -> None:
    svc = ProviderReadinessService(FakeSystem())
    for provider in ["local", "modal", "colab", "wandb", "huggingface"]:
        instr = svc.repair_instruction(provider)
        assert isinstance(instr, str)
        assert len(instr.strip()) > 0
        # provider name or hint should appear
        # at least ensure it's not empty and is string


def test_readiness_objects_never_contain_secret() -> None:
    class SecretSystem(FakeSystem):
        def is_installed(self, provider: str) -> bool:
            return True

        def has_auth(self, provider: str) -> bool:
            return True

        def verify(self, provider: str) -> bool:
            # force verification_failed with secret in detail
            return False

        def detail(self, provider: str) -> str:
            return "failed with secret-token hf_abc123 sk-proj-xyz my-secret-value"

    svc = ProviderReadinessService(SecretSystem())
    for provider in ["local", "modal", "colab", "wandb", "huggingface"]:
        r = svc.check(provider)
        combined = f"{r.detail} {r.repair_instruction}"
        assert "secret-token" not in combined
        assert "hf_abc123" not in combined
        assert "sk-proj-xyz" not in combined
        # ensure redacted marker present
        assert "[REDACTED]" in r.detail or "[REDACTED]" in combined


def test_provider_state_literal_values() -> None:
    svc = ProviderReadinessService(FakeSystem({"modal": "needs_auth"}))
    r = svc.check("modal")
    assert r.state == "needs_auth"
    svc2 = ProviderReadinessService(FakeSystem({"wandb": "ready"}))
    assert svc2.check("wandb").state == "ready"
    svc3 = ProviderReadinessService(FakeSystem({"huggingface": "verification_failed"}))
    assert svc3.check("huggingface").state == "verification_failed"


def test_blocking_is_false_for_not_installed_all_providers() -> None:
    for provider in ["local", "modal", "colab", "wandb", "huggingface"]:
        svc = ProviderReadinessService(FakeSystem({provider: "not_installed"}))
        r = svc.check(provider)
        assert r.blocking is False, f"{provider} should be skippable (blocking False)"


def test_readiness_redacts_registered_secret_without_pattern() -> None:
    # Secret without standard pattern must still be redacted when credential store is injected
    from researchos.security.credentials import CredentialRef, MemoryCredentialStore

    store = MemoryCredentialStore()
    secret = "abc123xyz-random-nopattern"
    store.set(CredentialRef("modal", "default"), secret)

    class SecretSystem(FakeSystem):
        def is_installed(self, provider: str) -> bool:
            return True

        def has_auth(self, provider: str) -> bool:
            return True

        def verify(self, provider: str) -> bool:
            return False

        def detail(self, provider: str) -> str:
            return f"failed with {secret} and also some detail"

    svc = ProviderReadinessService(SecretSystem(), credential_store=store)
    r = svc.check("modal")
    assert secret not in r.detail
    assert secret not in r.repair_instruction
    assert "[REDACTED]" in r.detail
    # ensure string representation also redacted
    assert secret not in repr(r)
    assert secret not in str(r)


def test_readiness_with_unknown_provider_returns_string() -> None:
    svc = ProviderReadinessService(FakeSystem())
    r = svc.check("custom_provider_xyz")
    assert isinstance(r.repair_instruction, str) and r.repair_instruction.strip() != ""
    assert isinstance(r.detail, str)
