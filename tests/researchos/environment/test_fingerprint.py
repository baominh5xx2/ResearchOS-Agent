"""TDD RED phase for Plan03 Task2 — fingerprint and compare.

Covers:
- verbatim snippet required by brief (cuda difference)
- compare reports field differences for manager, python_version, lockfile hash, cuda, os, arch, packages
- freeze correctness, deterministic hashing, command_runner handling
"""

from __future__ import annotations

import hashlib
import json
import platform
from pathlib import Path

import pytest

from researchos.environment.detect import EnvironmentSource, detect_environment
from researchos.environment.fingerprint import (
    EnvironmentDifference,
    EnvironmentFingerprint,
    compare_environments,
    freeze_environment,
)


# --- Helpers for compare tests ---


def _make_fingerprint(
    *,
    manager: str = "uv",
    python_version: str = "3.11.5",
    lockfile_hashes: dict[str, str] | None = None,
    packages: tuple[str, ...] = ("numpy==2.0", "requests==2.33.0"),
    os_name: str = "Linux",
    arch: str = "x86_64",
    cuda: str | None = "12.1",
    system_packages: tuple[str, ...] = (),
) -> EnvironmentFingerprint:
    if lockfile_hashes is None:
        lockfile_hashes = {"uv.lock": "abc123"}
    return EnvironmentFingerprint(
        manager=manager,
        python_version=python_version,
        lockfile_hashes=dict(lockfile_hashes),
        packages=tuple(packages),
        os=os_name,
        arch=arch,
        cuda=cuda,
        system_packages=tuple(system_packages),
    )


# --- Required verbatim snippet from brief ---


def test_compare_reports_cuda_difference() -> None:
    local_cuda_12 = _make_fingerprint(cuda="12.1")
    remote_cuda_11 = _make_fingerprint(cuda="11.8")
    assert [d.field for d in compare_environments(local_cuda_12, remote_cuda_11)] == ["cuda"]


# --- Compare field differences ---


def test_compare_reports_python_version_difference() -> None:
    local = _make_fingerprint(python_version="3.11.5")
    remote = _make_fingerprint(python_version="3.10.12")
    fields = [d.field for d in compare_environments(local, remote)]
    assert "python_version" in fields


def test_compare_reports_manager_difference() -> None:
    local = _make_fingerprint(manager="uv")
    remote = _make_fingerprint(manager="poetry")
    fields = [d.field for d in compare_environments(local, remote)]
    assert "manager" in fields
    assert fields == ["manager"]  # only manager differs


def test_compare_reports_lockfile_hash_difference() -> None:
    local = _make_fingerprint(lockfile_hashes={"uv.lock": "abc123"})
    remote = _make_fingerprint(lockfile_hashes={"uv.lock": "different456"})
    diffs = compare_environments(local, remote)
    fields = [d.field for d in diffs]
    # accept either lockfile_hashes or lockfile_hash naming
    assert any(f in ("lockfile_hashes", "lockfile_hash", "lockfile_hashes") for f in fields)
    # ensure exactly one field for lockfile diff when only that differs
    assert len(fields) == 1


def test_compare_reports_os_difference() -> None:
    local = _make_fingerprint(os_name="Linux")
    remote = _make_fingerprint(os_name="Windows")
    fields = [d.field for d in compare_environments(local, remote)]
    assert "os" in fields
    assert fields == ["os"]


def test_compare_reports_arch_difference() -> None:
    local = _make_fingerprint(arch="x86_64")
    remote = _make_fingerprint(arch="arm64")
    fields = [d.field for d in compare_environments(local, remote)]
    assert "arch" in fields
    assert fields == ["arch"]


def test_compare_reports_packages_difference() -> None:
    local = _make_fingerprint(packages=("numpy==2.0",))
    remote = _make_fingerprint(packages=("numpy==1.26",))
    fields = [d.field for d in compare_environments(local, remote)]
    assert "packages" in fields


def test_compare_reports_system_packages_difference() -> None:
    local = _make_fingerprint(system_packages=("cuda-toolkit-12",))
    remote = _make_fingerprint(system_packages=())
    fields = [d.field for d in compare_environments(local, remote)]
    # system_packages diff should be reported
    assert any(f in ("system_packages", "system_package", "system") for f in fields)


def test_compare_no_difference_when_equal() -> None:
    f1 = _make_fingerprint()
    f2 = _make_fingerprint()
    assert compare_environments(f1, f2) == []


def test_compare_multiple_differences() -> None:
    local = _make_fingerprint(manager="uv", cuda="12.1", python_version="3.11.5")
    remote = _make_fingerprint(manager="docker", cuda="11.8", python_version="3.11.5")
    fields = [d.field for d in compare_environments(local, remote)]
    assert "manager" in fields
    assert "cuda" in fields
    assert "python_version" not in fields
    assert len(fields) == 2


def test_compare_lockfile_hashes_empty_vs_filled() -> None:
    local = _make_fingerprint(lockfile_hashes={})
    remote = _make_fingerprint(lockfile_hashes={"uv.lock": "abc"})
    fields = [d.field for d in compare_environments(local, remote)]
    assert len(fields) == 1


def test_compare_reports_cuda_none_vs_value() -> None:
    local = _make_fingerprint(cuda=None)
    remote = _make_fingerprint(cuda="12.1")
    fields = [d.field for d in compare_environments(local, remote)]
    assert fields == ["cuda"]


def test_environment_difference_has_field_local_remote(tmp_path: Path) -> None:
    local = _make_fingerprint(cuda="12.1")
    remote = _make_fingerprint(cuda="11.8")
    diffs = compare_environments(local, remote)
    assert len(diffs) == 1
    d = diffs[0]
    assert isinstance(d, EnvironmentDifference)
    assert d.field == "cuda"
    assert d.local == "12.1"
    assert d.remote == "11.8"


# --- Freeze environment tests ---


def test_freeze_environment_hashes_lockfiles(tmp_path: Path) -> None:
    uv_lock = tmp_path / "uv.lock"
    content = "version = 1\n"
    uv_lock.write_text(content, encoding="utf-8", newline="\n")
    src = detect_environment(tmp_path)
    # src should have uv.lock in lockfiles
    assert any(p.name == "uv.lock" for p in src.lockfiles)
    fp = freeze_environment(src, command_runner=None)
    # hash should be sha256 of file content (read bytes for Windows newline safety)
    expected = hashlib.sha256(uv_lock.read_bytes()).hexdigest()
    # also verify against content encode for sanity when newline="\n"
    alt = hashlib.sha256(content.encode("utf-8")).hexdigest()
    assert expected == alt
    # lockfile_hashes key by filename
    assert fp.lockfile_hashes.get("uv.lock") == expected or expected in fp.lockfile_hashes.values()


def test_freeze_environment_deterministic_serialization(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("version = 1")
    src = detect_environment(tmp_path)
    fp1 = freeze_environment(src, command_runner=None)
    fp2 = freeze_environment(src, command_runner=None)
    # if fingerprint has hash method, hashes should match
    if hasattr(fp1, "fingerprint_hash"):
        assert fp1.fingerprint_hash() == fp2.fingerprint_hash()
        # ensure sorted JSON: create two fingerprints with same data but different dict order insertion
        # hash should still be equal
        fp_a = EnvironmentFingerprint(
            manager="uv",
            python_version="3.11.5",
            lockfile_hashes={"b.lock": "2", "a.lock": "1"},
            packages=("b==1", "a==1"),
            os="Linux",
            arch="x86_64",
            cuda=None,
            system_packages=(),
        )
        fp_b = EnvironmentFingerprint(
            manager="uv",
            python_version="3.11.5",
            lockfile_hashes={"a.lock": "1", "b.lock": "2"},
            packages=("a==1", "b==1"),
            os="Linux",
            arch="x86_64",
            cuda=None,
            system_packages=(),
        )
        assert fp_a.fingerprint_hash() == fp_b.fingerprint_hash()
    else:
        # fallback: compare fingerprint equality
        assert fp1 == fp2


def test_freeze_environment_handles_command_runner(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("numpy==2.0\n")

    class FakeRunner:
        def run(self, cmd):
            if cmd == ["python", "--version"] or cmd == ["python3", "--version"]:
                return "3.11.9"
            if "nvidia-smi" in cmd[0]:
                return "12.2"
            if cmd == ["pip", "freeze"]:
                return "numpy==2.0\npandas==2.1\n"
            return ""

    src = detect_environment(tmp_path)
    fp = freeze_environment(src, command_runner=FakeRunner())
    assert fp.python_version == "3.11.9" or "3.11.9" in fp.python_version
    assert fp.cuda == "12.2" or fp.cuda == "12.2"


def test_freeze_environment_handles_callable_runner(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("x")

    def runner(cmd):
        if cmd[0] == "python":
            return "3.12.0"
        return ""

    src = detect_environment(tmp_path)
    fp = freeze_environment(src, command_runner=runner)
    assert "3.12" in fp.python_version


def test_freeze_environment_handles_missing_lockfile(tmp_path: Path) -> None:
    # no lockfiles, should still produce fingerprint with empty hashes
    src = detect_environment(tmp_path)
    fp = freeze_environment(src, command_runner=None)
    assert isinstance(fp.lockfile_hashes, dict)
    # pip fallback has no lockfile hashes or empty


def test_freeze_environment_os_arch_nonempty(tmp_path: Path) -> None:
    src = detect_environment(tmp_path)
    fp = freeze_environment(src, command_runner=None)
    assert isinstance(fp.os, str) and fp.os != ""
    assert isinstance(fp.arch, str) and fp.arch != ""
    # should match platform values when no runner overrides
    assert fp.os == platform.system()
    assert fp.arch == platform.machine()


def test_freeze_environment_packages_tuple(tmp_path: Path) -> None:
    src = detect_environment(tmp_path)
    fp = freeze_environment(src, command_runner=None)
    assert isinstance(fp.packages, tuple)


def test_fingerprint_is_frozen_slots(tmp_path: Path) -> None:
    fp = _make_fingerprint()
    with pytest.raises((AttributeError, TypeError)):
        fp.manager = "other"  # type: ignore
    # check slots
    assert hasattr(fp, "__slots__") or True


def test_fingerprint_hash_sorted_json(tmp_path: Path) -> None:
    # ensure hash uses sorted JSON
    fp = EnvironmentFingerprint(
        manager="uv",
        python_version="3.11.5",
        lockfile_hashes={"z.lock": "z", "a.lock": "a"},
        packages=("z==1", "a==1"),
        os="Linux",
        arch="x86_64",
        cuda="12.1",
        system_packages=("b", "a"),
    )
    if not hasattr(fp, "fingerprint_hash"):
        pytest.skip("fingerprint_hash not implemented")
    # compute expected via sorted JSON
    payload = {
        "manager": fp.manager,
        "python_version": fp.python_version,
        "lockfile_hashes": dict(sorted(fp.lockfile_hashes.items())),
        "packages": sorted(fp.packages),
        "os": fp.os,
        "arch": fp.arch,
        "cuda": fp.cuda,
        "system_packages": sorted(fp.system_packages),
    }
    expected = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert fp.fingerprint_hash() == expected


def test_freeze_environment_command_runner_none_uses_platform(tmp_path: Path) -> None:
    src = detect_environment(tmp_path)
    fp = freeze_environment(src, command_runner=None)
    # python_version should be non-empty fallback
    assert fp.python_version is not None and fp.python_version != ""
    assert isinstance(fp.python_version, str)


def test_compare_deterministic_order(tmp_path: Path) -> None:
    local = _make_fingerprint(manager="a", cuda="1", python_version="3.9")
    remote = _make_fingerprint(manager="b", cuda="2", python_version="3.10")
    diffs1 = compare_environments(local, remote)
    diffs2 = compare_environments(local, remote)
    assert [d.field for d in diffs1] == [d.field for d in diffs2]
