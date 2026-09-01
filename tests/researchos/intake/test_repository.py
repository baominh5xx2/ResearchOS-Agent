"""Tests for read-only repository inspection — Plan02 Task1 TDD RED phase.

Covers:
- uv detection and read-only guarantee (verbatim snippet required)
- each manager detection (uv, poetry, conda, pip, docker)
- candidate_commands extraction
- missing .git handling
- head_commit resolution
- lockfiles as Paths
- git_root resolution
- read-only porcelain unchanged for multiple managers
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from researchos.intake.repository import RepositoryFacts


def init_git_repo(root: Path, files: dict[str, str]) -> None:
    """Create files and initialize a git repo with one commit."""
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    subprocess.run(
        ["git", "init"],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    subprocess.run(
        ["git", "add", "."],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )


def git_status_porcelain(repo: Path) -> str:
    result = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=str(repo),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    return result.stdout


def git_rev_parse_head(repo: Path) -> str:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(repo),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=5,
    )
    return result.stdout.strip()


# --- Required verbatim snippet ---

def test_inspect_detects_uv_and_never_changes_repository(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"pyproject.toml": "[project]\nname='demo'", "uv.lock": "version = 1"})
    before = git_status_porcelain(tmp_path)
    facts = RepositoryFacts.inspect(tmp_path)
    assert "uv" in facts.detected_managers
    assert git_status_porcelain(tmp_path) == before


# --- Additional edge cases ---

def test_inspect_detects_poetry_lock(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"poetry.lock": "[[package]]\nname='x'", "pyproject.toml": "[tool.poetry]\nname='x'"})
    before = git_status_porcelain(tmp_path)
    facts = RepositoryFacts.inspect(tmp_path)
    assert "poetry" in facts.detected_managers
    assert any(p.name == "poetry.lock" for p in facts.lockfiles)
    assert git_status_porcelain(tmp_path) == before


def test_inspect_detects_conda_environment_yml(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"environment.yml": "name: test\ndependencies:\n  - python=3.11"})
    facts = RepositoryFacts.inspect(tmp_path)
    assert "conda" in facts.detected_managers
    assert any(p.name == "environment.yml" for p in facts.lockfiles)


def test_inspect_detects_pip_requirements_txt(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"requirements.txt": "requests==2.33.0\n"})
    facts = RepositoryFacts.inspect(tmp_path)
    assert "pip" in facts.detected_managers
    assert any(p.name == "requirements.txt" for p in facts.lockfiles)


def test_inspect_detects_pip_requirements_dir(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"requirements/base.txt": "rich==14.0.0\n", "requirements/dev.txt": "pytest==9.1.1\n"})
    facts = RepositoryFacts.inspect(tmp_path)
    assert "pip" in facts.detected_managers
    # should collect both files under requirements/*.txt
    names = {p.name for p in facts.lockfiles}
    assert "base.txt" in names
    assert "dev.txt" in names


def test_inspect_detects_dockerfile(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"Dockerfile": "FROM python:3.11\n"})
    facts = RepositoryFacts.inspect(tmp_path)
    assert "docker" in facts.detected_managers


def test_inspect_detects_multiple_managers(tmp_path: Path) -> None:
    init_git_repo(
        tmp_path,
        {
            "uv.lock": "version=1",
            "requirements.txt": "rich==14.0.0\n",
            "Dockerfile": "FROM python:3.11\n",
        },
    )
    facts = RepositoryFacts.inspect(tmp_path)
    assert "uv" in facts.detected_managers
    assert "pip" in facts.detected_managers
    assert "docker" in facts.detected_managers
    # lockfiles should include uv.lock and requirements.txt
    lock_names = {p.name for p in facts.lockfiles}
    assert "uv.lock" in lock_names
    assert "requirements.txt" in lock_names


def test_inspect_head_commit_resolution(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"README.md": "# hello"})
    expected = git_rev_parse_head(tmp_path)
    facts = RepositoryFacts.inspect(tmp_path)
    assert facts.head_commit == expected
    assert len(facts.head_commit) == 40
    assert all(c in "0123456789abcdef" for c in facts.head_commit)


def test_inspect_git_root_is_resolved(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"README.md": "# hi"})
    facts = RepositoryFacts.inspect(tmp_path)
    assert facts.git_root == tmp_path.resolve()
    assert (facts.git_root / ".git").exists()


def test_inspect_candidate_commands_from_pyproject(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"pyproject.toml": "[project]\nname='demo'\n"})
    facts = RepositoryFacts.inspect(tmp_path)
    # Minimal heuristic: pyproject.toml should produce a train candidate
    assert isinstance(facts.candidate_commands, dict) or hasattr(facts.candidate_commands, "__getitem__")
    assert "train" in facts.candidate_commands
    assert "python" in facts.candidate_commands["train"] or "train" in facts.candidate_commands["train"]


def test_inspect_candidate_commands_from_makefile(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"Makefile": "train:\n\tpython train.py\n\nevaluate:\n\tpython eval.py\n"})
    facts = RepositoryFacts.inspect(tmp_path)
    assert "train" in facts.candidate_commands
    assert "evaluate" in facts.candidate_commands
    assert facts.candidate_commands["train"] == "make train"


def test_inspect_missing_git_raises(tmp_path: Path) -> None:
    # No git init — should raise ValueError
    (tmp_path / "README.md").write_text("# no git", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.git|not a git"):
        RepositoryFacts.inspect(tmp_path)


def test_inspect_lockfiles_are_paths(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"uv.lock": "v1", "poetry.lock": "v1"})
    facts = RepositoryFacts.inspect(tmp_path)
    assert isinstance(facts.lockfiles, tuple)
    for p in facts.lockfiles:
        assert isinstance(p, Path)
    assert isinstance(facts.detected_managers, tuple)


def test_inspect_read_only_guarantee_with_multiple_files(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"uv.lock": "v1", "requirements.txt": "a==1\n"})
    before = git_status_porcelain(tmp_path)
    # Ensure before is clean
    assert before == ""
    facts = RepositoryFacts.inspect(tmp_path)
    after = git_status_porcelain(tmp_path)
    assert after == before
    # Ensure inspect did not create any new files
    assert not (tmp_path / ".researchos").exists()
    assert "uv" in facts.detected_managers


def test_inspect_frozen_dataclass(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"README.md": "# hi"})
    facts = RepositoryFacts.inspect(tmp_path)
    with pytest.raises(Exception):
        facts.head_commit = "bad"  # type: ignore[misc]
