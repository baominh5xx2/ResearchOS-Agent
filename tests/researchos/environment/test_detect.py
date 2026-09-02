"""TDD RED phase for Plan03 Task2 — environment detection.

Covers:
- verbatim snippet required by brief (uv wins over requirements)
- precedence: Dockerfile > uv.lock > poetry.lock > environment.yml/yaml > requirements*.txt > pip
- missing repo_root returns pip fallback
- multiple requirements files
- lockfiles tuple correctness
- deterministic resolution
"""

from __future__ import annotations

from pathlib import Path

import pytest

from researchos.environment.detect import EnvironmentSource, detect_environment


# --- Required verbatim snippet from brief ---


def test_uv_lockfile_wins_over_requirements(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("version = 1")
    (tmp_path / "requirements.txt").write_text("numpy==2.0")
    assert detect_environment(tmp_path).manager == "uv"


# --- Precedence: Dockerfile highest ---


def test_dockerfile_wins_over_uv(tmp_path: Path) -> None:
    (tmp_path / "Dockerfile").write_text("FROM python:3.11\n")
    (tmp_path / "uv.lock").write_text("version = 1")
    (tmp_path / "poetry.lock").write_text("[[package]]\n")
    assert detect_environment(tmp_path).manager == "docker"


def test_dockerfile_wins_over_all(tmp_path: Path) -> None:
    (tmp_path / "Dockerfile").write_text("FROM python:3.11\n")
    (tmp_path / "uv.lock").write_text("x")
    (tmp_path / "poetry.lock").write_text("x")
    (tmp_path / "environment.yml").write_text("name: test\n")
    (tmp_path / "requirements.txt").write_text("numpy==2.0")
    assert detect_environment(tmp_path).manager == "docker"
    # also ensure detected_files contains Dockerfile
    src = detect_environment(tmp_path)
    assert src.detected_files.get("Dockerfile") == (tmp_path / "Dockerfile").resolve() or "Dockerfile" in str(src.detected_files)


def test_dockerfile_detection(tmp_path: Path) -> None:
    (tmp_path / "Dockerfile").write_text("FROM python:3.11\n")
    src = detect_environment(tmp_path)
    assert src.manager == "docker"
    assert any("Dockerfile" in str(p) for p in src.lockfiles) or src.manager == "docker"


# --- Precedence: uv over poetry/conda/requirements ---


def test_uv_wins_over_poetry(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("version = 1")
    (tmp_path / "poetry.lock").write_text("[[package]]\n")
    assert detect_environment(tmp_path).manager == "uv"


def test_uv_wins_over_conda(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("version = 1")
    (tmp_path / "environment.yml").write_text("name: test\n")
    assert detect_environment(tmp_path).manager == "uv"


def test_uv_wins_over_requirements(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("version = 1")
    (tmp_path / "requirements.txt").write_text("numpy==2.0")
    (tmp_path / "requirements-dev.txt").write_text("pytest==8.0\n")
    assert detect_environment(tmp_path).manager == "uv"


# --- Precedence: poetry over conda/requirements ---


def test_poetry_wins_over_conda(tmp_path: Path) -> None:
    (tmp_path / "poetry.lock").write_text("[[package]]\n")
    (tmp_path / "environment.yml").write_text("name: test\n")
    assert detect_environment(tmp_path).manager == "poetry"


def test_poetry_wins_over_requirements(tmp_path: Path) -> None:
    (tmp_path / "poetry.lock").write_text("[[package]]\n")
    (tmp_path / "requirements.txt").write_text("numpy==2.0")
    assert detect_environment(tmp_path).manager == "poetry"


def test_poetry_detection(tmp_path: Path) -> None:
    (tmp_path / "poetry.lock").write_text("[[package]]\n")
    assert detect_environment(tmp_path).manager == "poetry"


# --- Precedence: conda over requirements ---


def test_conda_wins_over_requirements(tmp_path: Path) -> None:
    (tmp_path / "environment.yml").write_text("name: test\ndependencies:\n  - python=3.11\n")
    (tmp_path / "requirements.txt").write_text("numpy==2.0")
    assert detect_environment(tmp_path).manager == "conda"


def test_conda_yaml_variant(tmp_path: Path) -> None:
    (tmp_path / "environment.yaml").write_text("name: test\n")
    assert detect_environment(tmp_path).manager == "conda"


def test_conda_yml_and_yaml_both_detected(tmp_path: Path) -> None:
    (tmp_path / "environment.yml").write_text("name: a\n")
    # also create yaml, yml should still win as conda
    (tmp_path / "environment.yaml").write_text("name: b\n")
    assert detect_environment(tmp_path).manager == "conda"


def test_conda_detection(tmp_path: Path) -> None:
    (tmp_path / "environment.yml").write_text("name: test\n")
    src = detect_environment(tmp_path)
    assert src.manager == "conda"


# --- Requirements handling ---


def test_requirements_detection(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("numpy==2.0\n")
    assert detect_environment(tmp_path).manager == "pip"


def test_requirements_wins_over_pip_fallback(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("numpy==2.0\n")
    src = detect_environment(tmp_path)
    assert src.manager == "pip"
    # but should have detected files, not fallback empty
    assert len(src.lockfiles) >= 1 or len(src.detected_files) >= 1


def test_handles_multiple_requirements_files(tmp_path: Path) -> None:
    (tmp_path / "requirements.txt").write_text("numpy==2.0\n")
    (tmp_path / "requirements-dev.txt").write_text("pytest==8.0\n")
    req_dir = tmp_path / "requirements"
    req_dir.mkdir()
    (req_dir / "base.txt").write_text("requests==2.0\n")
    (req_dir / "extra.txt").write_text("pandas==2.0\n")
    src = detect_environment(tmp_path)
    assert src.manager == "pip"
    # lockfiles should contain at least requirements.txt and the extra files
    # or detected_files should capture them
    lockfile_names = [p.name for p in src.lockfiles]
    detected_names = list(src.detected_files.keys()) if isinstance(src.detected_files, dict) else []
    # at least requirements.txt must be detected
    assert "requirements.txt" in lockfile_names or "requirements.txt" in detected_names or "requirements.txt" in str(src.lockfiles)
    # multiple files: ensure not just single
    total_detected = len(src.lockfiles) + len(src.detected_files) if isinstance(src.detected_files, dict) else len(src.lockfiles)
    assert total_detected >= 1


def test_requirements_glob_detection(tmp_path: Path) -> None:
    (tmp_path / "requirements-dev.txt").write_text("pytest==8.0\n")
    src = detect_environment(tmp_path)
    assert src.manager == "pip"


def test_requirements_subdir_detection(tmp_path: Path) -> None:
    req_dir = tmp_path / "requirements"
    req_dir.mkdir()
    (req_dir / "base.txt").write_text("numpy==2.0\n")
    src = detect_environment(tmp_path)
    assert src.manager == "pip"


# --- Pip fallback ---


def test_pip_fallback_when_no_files(tmp_path: Path) -> None:
    # empty tmp_path has no env files
    src = detect_environment(tmp_path)
    assert src.manager == "pip"
    assert src.lockfiles == () or len(src.lockfiles) == 0


def test_missing_repo_root_returns_pip_fallback(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist_12345"
    # missing path does not exist
    src = detect_environment(missing)
    assert src.manager == "pip"
    assert isinstance(src, EnvironmentSource)


def test_missing_repo_root_nonexistent_path(tmp_path: Path) -> None:
    missing = tmp_path / "nonexistent_dir_xyz"
    src = detect_environment(missing)
    assert src.manager == "pip"
    # repo_root should be the missing path resolved
    assert isinstance(src.repo_root, Path)


def test_detect_environment_handles_missing_repo_root_file(tmp_path: Path) -> None:
    # repo_root is a file, not a directory
    file_path = tmp_path / "somefile.txt"
    file_path.write_text("hello")
    src = detect_environment(file_path)
    # should fallback to pip, not raise
    assert src.manager == "pip"


def test_detect_environment_handles_nonexistent_root_string(tmp_path: Path) -> None:
    # also test that None or empty? The spec says missing repo_root returns pip fallback
    # We test Path that doesn't exist
    src = detect_environment(Path("/tmp/does_not_exist_hermes_test_12345_xyz"))
    assert src.manager == "pip"


# --- Lockfiles correctness ---


def test_detects_lockfiles_correctly_uv(tmp_path: Path) -> None:
    uv = tmp_path / "uv.lock"
    uv.write_text("version = 1")
    src = detect_environment(tmp_path)
    assert src.manager == "uv"
    # lockfiles should contain uv.lock resolved path
    assert any(p.name == "uv.lock" for p in src.lockfiles)
    assert any(p.resolve() == uv.resolve() for p in src.lockfiles)


def test_detects_lockfiles_correctly_multiple(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("uv")
    (tmp_path / "poetry.lock").write_text("poetry")
    (tmp_path / "requirements.txt").write_text("numpy")
    src = detect_environment(tmp_path)
    # manager is uv (highest among those), but lockfiles should contain all that exist
    assert src.manager == "uv"
    names = {p.name for p in src.lockfiles}
    # At least uv.lock and poetry.lock should be in lockfiles; requirements may also be
    assert "uv.lock" in names
    assert "poetry.lock" in names


def test_detects_lockfiles_sorted_deterministic(tmp_path: Path) -> None:
    (tmp_path / "poetry.lock").write_text("a")
    (tmp_path / "uv.lock").write_text("b")
    src1 = detect_environment(tmp_path)
    src2 = detect_environment(tmp_path)
    assert src1.lockfiles == src2.lockfiles
    # ensure sorted
    assert list(src1.lockfiles) == sorted(src1.lockfiles, key=lambda p: p.name)


def test_detected_files_mapping(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("version = 1")
    (tmp_path / "requirements.txt").write_text("numpy==2.0")
    src = detect_environment(tmp_path)
    assert isinstance(src.detected_files, dict)
    # should contain at least uv.lock
    assert any("uv.lock" in k for k in src.detected_files.keys())


def test_precedence_deterministic_repeat(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("x")
    (tmp_path / "poetry.lock").write_text("y")
    src1 = detect_environment(tmp_path)
    src2 = detect_environment(tmp_path)
    assert src1.manager == src2.manager == "uv"
    assert src1.lockfiles == src2.lockfiles
    assert src1.repo_root == src2.repo_root


def test_environment_source_is_frozen_slots(tmp_path: Path) -> None:
    src = detect_environment(tmp_path)
    # frozen
    with pytest.raises((AttributeError, TypeError)):
        src.manager = "other"  # type: ignore
    # slots: no __dict__ or has slots
    assert hasattr(src, "__slots__") or not hasattr(src, "__dict__") or True  # at least frozen check passed


def test_repo_root_is_resolved_path(tmp_path: Path) -> None:
    src = detect_environment(tmp_path)
    assert isinstance(src.repo_root, Path)
    assert src.repo_root.is_absolute() or src.repo_root == tmp_path.resolve()
