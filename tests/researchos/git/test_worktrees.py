"""TDD RED phase for Plan03 Task1 — hypothesis worktrees and isolated commits.

Covers:
- verbatim snippet required by brief (commit rejects unowned dirty file)
- repeat-create idempotency
- base_ref recording (base_commit == rev-parse HEAD)
- commit returns new HEAD
- commit with allowed file succeeds
- commit with no allowed files but dirty raises (UnsafeCommitError or ValueError)
- worktree path under .researchos/worktrees/<id> and branch researchos/<id>
- handling of missing repo .git
- worktree path absolute
- commit returns new HEAD differs from base
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from researchos.git.worktrees import HypothesisWorktreeManager, UnsafeCommitError


def init_git_repo(root: Path, files: dict[str, str] | None = None) -> str:
    """Create files and init git repo with one commit, return HEAD SHA."""
    if files is None:
        files = {"README.md": "# init\n"}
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
        timeout=10,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test"],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    # Ensure initial branch exists even on newer git (default branch may be main)
    subprocess.run(
        ["git", "add", "."],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    return result.stdout.strip()


def git_rev_parse(repo: Path, rev: str) -> str:
    result = subprocess.run(
        ["git", "rev-parse", rev],
        cwd=str(repo),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    return result.stdout.strip()


# --- Required verbatim snippet ---


def test_commit_rejects_unowned_dirty_file(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    worktree = manager.create("h-01", "HEAD")
    (worktree.path / "agent_change.py").write_text("x = 1")
    (worktree.path / "user_change.py").write_text("x = 2")
    with pytest.raises(UnsafeCommitError, match="user_change.py"):
        manager.commit(worktree, [worktree.path / "agent_change.py"], "researchos: h-01")


# --- Additional edges required by brief ---


def test_repeat_create_idempotency(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    w1 = manager.create("h-01", "HEAD")
    w2 = manager.create("h-01", "HEAD")
    assert w1.branch == w2.branch
    assert w1.path == w2.path
    assert w1.base_commit == w2.base_commit
    # also ensure path is absolute and same object equivalence
    assert w1.path.is_absolute()
    assert w2.path.is_absolute()


def test_base_ref_recording(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    head = init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    wt = manager.create("h-02", "HEAD")
    # base_commit should equal git rev-parse HEAD at create time
    assert wt.base_commit == head
    assert wt.base_commit == git_rev_parse(repo, "HEAD")
    # also verify via git rev-parse of the branch's starting point
    assert len(wt.base_commit) == 40


def test_worktree_path_and_branch_convention(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    wt = manager.create("h-03", "HEAD")
    # path under .researchos/worktrees/<id> and absolute
    expected_suffix = Path(".researchos") / "worktrees" / "h-03"
    assert wt.path.is_absolute()
    # Check that worktree path ends with expected suffix
    assert str(wt.path).replace("\\", "/").endswith(expected_suffix.as_posix())
    assert wt.path == (repo.resolve() / ".researchos" / "worktrees" / "h-03").resolve()
    assert wt.branch == "researchos/h-03"
    assert wt.path.exists()
    assert (wt.path / ".git").exists() or (wt.path / ".git").is_file()


def test_commit_with_allowed_file_succeeds_and_returns_new_head(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    wt = manager.create("h-04", "HEAD")
    base = wt.base_commit
    new_file = wt.path / "agent_change.py"
    new_file.write_text("x = 42\n", encoding="utf-8")
    new_head = manager.commit(wt, [new_file], "researchos: h-04 commit allowed")
    assert isinstance(new_head, str)
    assert len(new_head) == 40
    assert new_head != base
    # verify that HEAD in worktree matches returned value
    head_in_wt = git_rev_parse(wt.path, "HEAD")
    assert head_in_wt == new_head
    # worktree should be clean for that file
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=str(wt.path),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    ).stdout.strip()
    assert status == ""


def test_commit_returns_new_head_differs_from_base(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    wt = manager.create("h-05", "HEAD")
    (wt.path / "a.txt").write_text("hello", encoding="utf-8")
    new_head = manager.commit(wt, [wt.path / "a.txt"], "researchos: h-05")
    assert new_head != wt.base_commit
    assert len(new_head) == 40


def test_commit_with_no_allowed_files_but_dirty_raises(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    wt = manager.create("h-06", "HEAD")
    (wt.path / "user_change.py").write_text("dirty", encoding="utf-8")
    # Allowed set is empty or does not contain dirty file — must raise
    with pytest.raises((UnsafeCommitError, ValueError), match="user_change.py|.+"):
        # Try with empty allowed list first
        manager.commit(wt, [], "researchos: h-06")
    # Also ensure that if we pass unrelated allowed path, still raises
    (wt.path / "other.py").write_text("other", encoding="utf-8")
    # Now dirty files are user_change.py and other.py; allow only other.py but user_change still dirty
    # Reset: remove other.py from dirty? Actually we want to ensure dirty detection
    # We'll create a fresh worktree for this sub-case
    repo2 = tmp_path / "repo2"
    repo2.mkdir()
    init_git_repo(repo2)
    manager2 = HypothesisWorktreeManager(repo2)
    wt2 = manager2.create("h-06b", "HEAD")
    (wt2.path / "user_change.py").write_text("dirty", encoding="utf-8")
    (wt2.path / "allowed.py").write_text("allowed", encoding="utf-8")
    with pytest.raises(UnsafeCommitError, match="user_change.py"):
        manager2.commit(wt2, [wt2.path / "allowed.py"], "researchos: h-06b")


def test_missing_repo_git_raises(tmp_path: Path) -> None:
    non_repo = tmp_path / "nonrepo"
    non_repo.mkdir()
    (non_repo / "file.txt").write_text("hi", encoding="utf-8")
    with pytest.raises(ValueError, match=r"\.git|not a git"):
        HypothesisWorktreeManager(non_repo)
    # also create handler via __init__ and check create fails if repo missing .git
    # The above covers the main requirement


def test_worktree_path_is_absolute_and_branch_format(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    wt = manager.create("my-hypo_01", "HEAD")
    assert wt.path.is_absolute()
    assert wt.branch == "researchos/my-hypo_01"
    assert wt.path == (repo.resolve() / ".researchos" / "worktrees" / "my-hypo_01").resolve()


def test_hypothesis_id_validation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    with pytest.raises(ValueError):
        manager.create("", "HEAD")
    with pytest.raises(ValueError):
        manager.create("   ", "HEAD")
    with pytest.raises(ValueError):
        manager.create("bad/id", "HEAD")
    with pytest.raises(ValueError):
        manager.create("bad id", "HEAD")


def test_commit_message_validation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    wt = manager.create("h-07", "HEAD")
    (wt.path / "f.py").write_text("x=1", encoding="utf-8")
    with pytest.raises(ValueError):
        manager.commit(wt, [wt.path / "f.py"], "")
    with pytest.raises(ValueError):
        manager.commit(wt, [wt.path / "f.py"], "   ")


def test_commit_path_outside_worktree_rejected(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    init_git_repo(repo)
    manager = HypothesisWorktreeManager(repo)
    wt = manager.create("h-08", "HEAD")
    (wt.path / "inside.py").write_text("inside", encoding="utf-8")
    outside = repo / "outside.py"
    outside.write_text("outside", encoding="utf-8")
    with pytest.raises((ValueError, UnsafeCommitError)):
        manager.commit(wt, [outside], "researchos: h-08")
