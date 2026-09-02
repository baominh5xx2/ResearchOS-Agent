"""TDD RED phase for Plan03 Task3 — immutable launch identity.

Covers brief verbatim snippet plus additional edges:
- deterministic, different commit/seed/dataset, missing required fields,
  same_execution, SHA256 hex 64, includes all fields, config key order stability,
  deep sorted config.
"""

from __future__ import annotations

import pytest

from researchos.experiments.identity import RunInputs

INPUTS = {
    "commit": "abc123",
    "manifest_hash": "def456",
    "config": {"lr": 1e-3},
    "dataset_id": "ds1",
    "seed": 42,
    "runner": "local",
    "environment_hash": "envhash",
}


# --- Required verbatim snippet from brief ---


def test_identity_is_stable_for_config_key_order() -> None:
    # verbatim intent from brief: same INPUTS base but config key order different -> equal
    # Note: Python disallows RunInputs(**INPUTS, config=...) when INPUTS already has config,
    # so we use merged dict to express the same intent legally.
    assert RunInputs(**{**INPUTS, "config": {"lr": 1e-3, "batch": 8}}).identity() == RunInputs(
        **{**INPUTS, "config": {"batch": 8, "lr": 1e-3}}
    ).identity()


# --- Deterministic ---


def test_identity_is_deterministic() -> None:
    a = RunInputs(**INPUTS)
    b = RunInputs(**INPUTS)
    assert a.identity() == b.identity()


def test_identity_different_commit() -> None:
    a = RunInputs(**INPUTS)
    b = RunInputs(**{**INPUTS, "commit": "different"})
    assert a.identity() != b.identity()


def test_identity_different_seed() -> None:
    a = RunInputs(**INPUTS)
    b = RunInputs(**{**INPUTS, "seed": 43})
    assert a.identity() != b.identity()


def test_identity_different_dataset_id() -> None:
    a = RunInputs(**INPUTS)
    b = RunInputs(**{**INPUTS, "dataset_id": "ds2"})
    assert a.identity() != b.identity()


def test_identity_different_manifest_hash() -> None:
    a = RunInputs(**INPUTS)
    b = RunInputs(**{**INPUTS, "manifest_hash": "otherhash"})
    assert a.identity() != b.identity()


def test_identity_different_runner() -> None:
    a = RunInputs(**INPUTS)
    b = RunInputs(**{**INPUTS, "runner": "modal"})
    assert a.identity() != b.identity()


def test_identity_different_environment_hash() -> None:
    a = RunInputs(**INPUTS)
    b = RunInputs(**{**INPUTS, "environment_hash": "otherenv"})
    assert a.identity() != b.identity()


def test_identity_different_config() -> None:
    a = RunInputs(**{**INPUTS, "config": {"lr": 1e-3}})
    b = RunInputs(**{**INPUTS, "config": {"lr": 2e-3}})
    assert a.identity() != b.identity()


def test_fingerprint_is_sha256_hex_64() -> None:
    ident = RunInputs(**INPUTS).identity()
    assert isinstance(ident, str)
    assert len(ident) == 64
    # hex chars only
    assert all(c in "0123456789abcdef" for c in ident)


def test_identity_includes_all_fields() -> None:
    # changing any single field must change identity; also test that identity
    # envelope includes every required field (by mutating each)
    base = RunInputs(**INPUTS).identity()
    # config already tested, test remaining fields individually
    for key, alt in [
        ("commit", "zzz"),
        ("manifest_hash", "zzz"),
        ("dataset_id", "zzz"),
        ("seed", 999),
        ("runner", "colab"),
        ("environment_hash", "zzz"),
    ]:
        mutated = dict(INPUTS)
        mutated[key] = alt
        assert RunInputs(**mutated).identity() != base, f"field {key} should affect identity"
    # also config mutation with same keys different order should NOT change (stability)
    # but different values should
    assert RunInputs(**{**INPUTS, "config": {"lr": 1e-3}}).identity() != RunInputs(
        **{**INPUTS, "config": {"lr": 1e-4}}
    ).identity()


def test_same_execution_identical_true() -> None:
    a = RunInputs(**INPUTS)
    b = RunInputs(**INPUTS)
    assert a.same_execution(b) is True
    assert b.same_execution(a) is True


def test_same_execution_different_config_false() -> None:
    a = RunInputs(**{**INPUTS, "config": {"lr": 1e-3}})
    b = RunInputs(**{**INPUTS, "config": {"lr": 9e-3}})
    assert a.same_execution(b) is False
    assert b.same_execution(a) is False


def test_same_execution_different_commit_false() -> None:
    a = RunInputs(**INPUTS)
    b = RunInputs(**{**INPUTS, "commit": "other"})
    assert a.same_execution(b) is False


# --- Missing required fields raise ValueError ---


def test_missing_commit_raises() -> None:
    with pytest.raises(ValueError):
        RunInputs(**{**INPUTS, "commit": ""})
    with pytest.raises((ValueError, TypeError)):
        # missing key entirely
        d = dict(INPUTS)
        del d["commit"]
        RunInputs(**d)  # type: ignore[arg-type]


def test_missing_manifest_hash_raises() -> None:
    with pytest.raises(ValueError):
        RunInputs(**{**INPUTS, "manifest_hash": ""})
    with pytest.raises((ValueError, TypeError)):
        d = dict(INPUTS)
        del d["manifest_hash"]
        RunInputs(**d)  # type: ignore[arg-type]


def test_missing_dataset_id_raises() -> None:
    with pytest.raises(ValueError):
        RunInputs(**{**INPUTS, "dataset_id": ""})
    with pytest.raises((ValueError, TypeError)):
        d = dict(INPUTS)
        del d["dataset_id"]
        RunInputs(**d)  # type: ignore[arg-type]


def test_missing_runner_raises() -> None:
    with pytest.raises(ValueError):
        RunInputs(**{**INPUTS, "runner": ""})
    with pytest.raises((ValueError, TypeError)):
        d = dict(INPUTS)
        del d["runner"]
        RunInputs(**d)  # type: ignore[arg-type]


def test_missing_environment_hash_raises() -> None:
    with pytest.raises(ValueError):
        RunInputs(**{**INPUTS, "environment_hash": ""})
    with pytest.raises((ValueError, TypeError)):
        d = dict(INPUTS)
        del d["environment_hash"]
        RunInputs(**d)  # type: ignore[arg-type]


def test_empty_required_fields_raise() -> None:
    for field in ("commit", "manifest_hash", "dataset_id", "runner", "environment_hash"):
        with pytest.raises(ValueError):
            RunInputs(**{**INPUTS, field: ""})
        with pytest.raises(ValueError):
            RunInputs(**{**INPUTS, field: "   "})


# --- Deep sorted config stability ---


def test_nested_config_key_order_stable() -> None:
    cfg_a = {"outer": {"b": 2, "a": 1}, "lr": 1e-3}
    cfg_b = {"lr": 1e-3, "outer": {"a": 1, "b": 2}}
    assert RunInputs(**{**INPUTS, "config": cfg_a}).identity() == RunInputs(
        **{**INPUTS, "config": cfg_b}
    ).identity()


def test_config_with_nested_dict_different_value_changes_identity() -> None:
    cfg_a = {"outer": {"a": 1}}
    cfg_b = {"outer": {"a": 2}}
    assert RunInputs(**{**INPUTS, "config": cfg_a}).identity() != RunInputs(
        **{**INPUTS, "config": cfg_b}
    ).identity()


def test_frozen_slots() -> None:
    r = RunInputs(**INPUTS)
    with pytest.raises((AttributeError, TypeError)):
        r.commit = "other"  # type: ignore
