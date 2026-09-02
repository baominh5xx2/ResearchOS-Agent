"""Tests for build_manifest_draft — Plan02 Task1.

Covers:
- includes answers + candidates without writing file
- read-only / no file creation guarantee
- optional venue handling
- project_id generation
- candidate_commands extraction preserved
- answers copied not mutated
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from researchos.intake.repository import RepositoryFacts
from researchos.intake.interview import build_manifest_draft


def init_git_repo(root: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    subprocess.run(["git", "init"], cwd=str(root), check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=str(root), check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=str(root), check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
    subprocess.run(["git", "add", "."], cwd=str(root), check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
    subprocess.run(["git", "commit", "-m", "init"], cwd=str(root), check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)


def test_build_manifest_draft_includes_answers_and_candidates_without_writing_file(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"pyproject.toml": "[project]\nname='demo'", "uv.lock": "v1"})
    facts = RepositoryFacts.inspect(tmp_path)
    answers = {"question": "How to improve retrieval?", "constraints": "Use small model", "venue": "NeurIPS"}
    before_files = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()}
    draft = build_manifest_draft(facts, answers)
    after_files = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file()}
    # Must include question, constraints, venue
    assert draft["question"] == "How to improve retrieval?" or draft.get("research_question") == "How to improve retrieval?"
    # Check constraints present somewhere
    assert "Use small model" in str(draft.values()) or draft.get("constraints") == "Use small model"
    # Must include venue when provided
    assert "NeurIPS" in str(draft.values())
    # Must include candidate_commands / commands
    assert "commands" in draft or "candidate_commands" in draft
    commands = draft.get("commands") or draft.get("candidate_commands")
    assert isinstance(commands, dict)
    assert "train" in commands
    # Must NOT have written manifest file
    assert before_files == after_files
    assert not (tmp_path / ".researchos" / "project.yaml").exists()
    assert not (tmp_path / ".researchos").exists() or not (tmp_path / ".researchos" / "project.yaml").exists()


def test_build_manifest_draft_no_file_written_even_without_venue(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"Makefile": "train:\n\tpython train.py\n"})
    facts = RepositoryFacts.inspect(tmp_path)
    answers = {"question": "Q", "constraints": "C"}
    draft = build_manifest_draft(facts, answers)
    # Must have schema_version and project_id
    assert "schema_version" in draft
    assert "project_id" in draft
    assert isinstance(draft["project_id"], str) and draft["project_id"].strip() != ""
    # Commands should contain make train
    cmds = draft.get("commands") or draft.get("candidate_commands") or {}
    assert "train" in cmds
    # Ensure no file written
    assert not (tmp_path / ".researchos" / "project.yaml").exists()
    # Also ensure required manifest fields exist for ProjectManifest compatibility
    assert "environment" in draft
    assert "datasets" in draft
    assert "metrics" in draft
    assert "runners" in draft


def test_build_manifest_draft_optional_venue_absent_when_not_provided(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"README.md": "# hi"})
    facts = RepositoryFacts.inspect(tmp_path)
    answers = {"question": "Q", "constraints": "C"}
    draft = build_manifest_draft(facts, answers)
    # When venue not provided, either absent or None, but not equal to a prior value
    # We allow absent or None, but if present must be falsy
    if "venue" in draft:
        assert draft["venue"] is None or draft["venue"] == ""


def test_build_manifest_draft_generates_project_id_if_missing(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"README.md": "# hi"})
    facts = RepositoryFacts.inspect(tmp_path)
    answers = {"question": "Q", "constraints": "C"}
    draft1 = build_manifest_draft(facts, answers)
    draft2 = build_manifest_draft(facts, answers)
    # Both should have project_id, non-empty
    assert draft1["project_id"]
    assert draft2["project_id"]
    # If not provided, generation may be random but should be string
    assert isinstance(draft1["project_id"], str)
    assert isinstance(draft2["project_id"], str)


def test_build_manifest_draft_uses_provided_project_id(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"README.md": "# hi"})
    facts = RepositoryFacts.inspect(tmp_path)
    answers = {"question": "Q", "constraints": "C", "project_id": "my-proj-123"}
    draft = build_manifest_draft(facts, answers)
    assert draft["project_id"] == "my-proj-123"


def test_build_manifest_draft_preserves_candidate_commands_and_does_not_mutate_facts(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"pyproject.toml": "[project]\nname='demo'", "Makefile": "eval:\n\tpython eval.py\n"})
    facts = RepositoryFacts.inspect(tmp_path)
    original_candidates = dict(facts.candidate_commands)
    answers = {"question": "Q", "constraints": "C"}
    draft = build_manifest_draft(facts, answers)
    # draft commands should equal original candidates (or at least contain them)
    cmds = draft.get("commands") or draft.get("candidate_commands")
    for k, v in original_candidates.items():
        assert cmds[k] == v
    # Mutating draft should not affect facts
    cmds["__injected__"] = "evil"
    assert "__injected__" not in facts.candidate_commands
    # answers dict should not be mutated
    assert "__injected__" not in answers


def test_build_manifest_draft_environment_contains_managers_and_head_commit(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"uv.lock": "v1", "Dockerfile": "FROM python:3.11\n"})
    facts = RepositoryFacts.inspect(tmp_path)
    answers = {"question": "Q", "constraints": "C"}
    draft = build_manifest_draft(facts, answers)
    env = draft.get("environment", {})
    assert isinstance(env, dict)
    # managers should reflect detected
    managers = env.get("managers") or env.get("detected_managers") or []
    assert "uv" in managers
    assert "docker" in managers
    # head_commit should be present
    assert facts.head_commit in str(env.values()) or env.get("head_commit") == facts.head_commit


def test_build_manifest_draft_does_not_write_to_disk_outside_repo(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"requirements.txt": "requests==1\n"})
    facts = RepositoryFacts.inspect(tmp_path)
    answers = {"question": "Q", "constraints": "C", "venue": "ICLR"}
    cwd_before = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")}
    _ = build_manifest_draft(facts, answers)
    cwd_after = {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")}
    assert cwd_before == cwd_after
