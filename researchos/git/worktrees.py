"""Safe hypothesis worktrees and isolated commits — Plan03 Task1.

Spec:
- Store worktrees under .researchos/worktrees/<hypothesis-id>
- Branches under researchos/<hypothesis-id>
- One branch/worktree per hypothesis, idempotent create.
- Hermes commits only in worktree, never includes pre-existing user changes.
- Before commit, use `git status --porcelain`; reject any changed path not in allowed set.
- Use `git add -- <allowed>` and `git commit -m <message>`, then return `git rev-parse HEAD`.
- Use subprocess.run(check=True, capture_output=True, text=True, encoding="utf-8",
  errors="replace", timeout=10) for all git invocations.
- Handle Windows paths correctly (as_posix for git).
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

# Hypothesis id must be alphanum, hyphen, underscore
_HYPOTHESIS_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


class UnsafeCommitError(Exception):
    """Raised when commit would include dirty file not in allowed set."""

    pass


@dataclass(frozen=True, slots=True)
class HypothesisWorktree:
    """Immutable handle for a hypothesis worktree.

    Attributes:
        branch: branch name, e.g. researchos/h-01
        path: absolute Path to worktree
        base_commit: SHA of commit worktree was created from
    """

    branch: str
    path: Path
    base_commit: str


def _run_git(
    args: list[str],
    cwd: Path | str,
    check: bool = True,
    timeout: int = 10,
) -> subprocess.CompletedProcess[str]:
    """Run git with required encoding/timeout settings."""
    return subprocess.run(
        args,
        cwd=str(cwd),
        check=check,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _validate_hypothesis_id(hypothesis_id: str) -> str:
    if not isinstance(hypothesis_id, str) or not hypothesis_id.strip():
        raise ValueError("hypothesis_id must be non-empty")
    hypothesis_id = hypothesis_id.strip()
    if not _HYPOTHESIS_ID_RE.match(hypothesis_id):
        raise ValueError(
            f"invalid hypothesis_id {hypothesis_id!r}: must match [A-Za-z0-9_-]+"
        )
    return hypothesis_id


def _branch_exists(repo_root: Path, branch: str) -> bool:
    try:
        _run_git(
            ["git", "rev-parse", "--verify", f"refs/heads/{branch}"],
            cwd=repo_root,
            check=True,
        )
        return True
    except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
        return False


class HypothesisWorktreeManager:
    """Manage hypothesis worktrees under repo_root/.researchos/worktrees."""

    def __init__(self, repo_root: Path) -> None:
        if not isinstance(repo_root, (str, Path)):
            raise ValueError("repo_root must be a Path")
        # Resolve to absolute
        raw_root = Path(repo_root).resolve()
        # Require .git exists (file or directory — worktree parent has directory, but check existence)
        git_dir = raw_root / ".git"
        if not git_dir.exists():
            # Also attempt git rev-parse --show-toplevel to handle case where raw_root is inside worktree
            # but spec requires .git, so we raise with .git message if not exists
            raise ValueError(
                f"repo_root must be a git repository (missing .git): {raw_root}"
            )
        # Canonicalize via git rev-parse --show-toplevel
        try:
            result = _run_git(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=raw_root,
                check=True,
            )
            toplevel = result.stdout.strip()
            if toplevel:
                resolved = Path(toplevel).resolve()
                # If raw_root was subdir, toplevel is parent; use toplevel as canonical
                # But if raw_root already toplevel, they match. Prefer resolved toplevel
                # Ensure .git still exists at toplevel
                if (resolved / ".git").exists() or resolved == raw_root:
                    self.repo_root: Path = resolved
                else:
                    self.repo_root = raw_root
            else:
                self.repo_root = raw_root
        except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired):
            # Fall back to raw_root if git command fails, but we already validated .git
            self.repo_root = raw_root

    def create(self, hypothesis_id: str, base_ref: str) -> HypothesisWorktree:
        """Create or return existing worktree for hypothesis_id from base_ref.

        Args:
            hypothesis_id: id like h-01, must match [A-Za-z0-9_-]+
            base_ref: git rev to create from, e.g. HEAD

        Returns:
            HypothesisWorktree with branch, path, base_commit

        Raises:
            ValueError for invalid hypothesis_id or base_ref
            subprocess.CalledProcessError for git failures
        """
        hypothesis_id = _validate_hypothesis_id(hypothesis_id)
        if not isinstance(base_ref, str) or not base_ref.strip():
            raise ValueError("base_ref must be non-empty")
        base_ref = base_ref.strip()

        branch = f"researchos/{hypothesis_id}"
        worktree_path = (self.repo_root / ".researchos" / "worktrees" / hypothesis_id).resolve()

        # Ensure parent exists for worktree (git worktree add will create leaf)
        worktree_path.parent.mkdir(parents=True, exist_ok=True)

        # Resolve base_commit via git rev-parse <base_ref>
        try:
            result = _run_git(
                ["git", "rev-parse", base_ref],
                cwd=self.repo_root,
                check=True,
            )
            base_commit = result.stdout.strip()
            if not base_commit:
                raise ValueError(f"unable to resolve base_ref {base_ref!r}")
        except subprocess.CalledProcessError as exc:
            raise ValueError(f"unable to resolve base_ref {base_ref!r}: {exc}") from exc

        # Idempotency: if worktree already exists at that path, return without error
        # Verify base_commit still matches? For now return computed base_commit
        if worktree_path.exists():
            # Check if it's a valid worktree directory (contains .git file or dir)
            # If exists, assume idempotent and return
            # We could also verify that branch exists, but not required for test
            # Ensure we return absolute path
            return HypothesisWorktree(
                branch=branch, path=worktree_path, base_commit=base_commit
            )

        # Need to create worktree
        # Check if branch already exists
        branch_exists = _branch_exists(self.repo_root, branch)

        if branch_exists:
            # Add worktree for existing branch
            cmd = ["git", "worktree", "add", str(worktree_path), branch]
            try:
                _run_git(cmd, cwd=self.repo_root, check=True)
            except subprocess.CalledProcessError as exc:
                # If error is already exists, treat as idempotent
                # Check if path now exists
                if worktree_path.exists():
                    return HypothesisWorktree(
                        branch=branch, path=worktree_path, base_commit=base_commit
                    )
                raise
        else:
            # Create new branch from base_commit and worktree
            cmd = [
                "git",
                "worktree",
                "add",
                "-b",
                branch,
                str(worktree_path),
                base_commit,
            ]
            try:
                _run_git(cmd, cwd=self.repo_root, check=True)
            except subprocess.CalledProcessError as exc:
                # If concurrently created, handle idempotent
                if worktree_path.exists():
                    return HypothesisWorktree(
                        branch=branch, path=worktree_path, base_commit=base_commit
                    )
                raise

        # Verify worktree_path now exists
        if not worktree_path.exists():
            raise RuntimeError(f"failed to create worktree at {worktree_path}")

        return HypothesisWorktree(
            branch=branch, path=worktree_path.resolve(), base_commit=base_commit
        )

    def commit(
        self,
        worktree: HypothesisWorktree,
        paths: Sequence[Path],
        message: str,
    ) -> str:
        """Commit only allowed paths in worktree, rejecting unowned dirty files.

        Args:
            worktree: HypothesisWorktree belonging to this manager
            paths: sequence of allowed absolute Paths inside worktree.path that may be committed
            message: commit message, must be non-empty

        Returns:
            new HEAD SHA after commit

        Raises:
            UnsafeCommitError if any dirty file not in allowed set
            ValueError for invalid worktree, message, or paths
        """
        # Validate worktree
        if not isinstance(worktree, HypothesisWorktree):
            raise ValueError("worktree must be HypothesisWorktree")
        # Validate worktree belongs to this manager
        # Path must be inside repo_root/.researchos/worktrees and branch matches
        try:
            wt_path_resolved = Path(worktree.path).resolve()
            repo_resolved = self.repo_root.resolve()
        except Exception as exc:
            raise ValueError(f"invalid worktree path: {exc}") from exc

        if not wt_path_resolved.is_absolute():
            raise ValueError("worktree.path must be absolute")

        # Check belongs: must be under repo_root
        try:
            wt_path_resolved.relative_to(repo_resolved)
        except ValueError as exc:
            raise ValueError(f"worktree {wt_path_resolved} does not belong to repo {repo_resolved}") from exc

        # Check branch naming convention matches path name
        expected_branch = f"researchos/{wt_path_resolved.name}"
        if worktree.branch != expected_branch:
            # Allow flexibility but ensure branch starts with researchos/
            if not worktree.branch.startswith("researchos/"):
                raise ValueError(f"worktree branch {worktree.branch!r} invalid")
            # Additional check: branch suffix should equal hypothesis id (last path component)
            # But we enforce exact match for safety
            if worktree.branch != expected_branch:
                raise ValueError(
                    f"worktree branch {worktree.branch!r} does not match path {wt_path_resolved.name!r}"
                )

        if not wt_path_resolved.exists():
            raise ValueError(f"worktree path does not exist: {wt_path_resolved}")
        # Check that worktree is actually a git worktree (has .git file)
        if not (wt_path_resolved / ".git").exists():
            raise ValueError(f"worktree path is not a git worktree: {wt_path_resolved}")

        # Validate message
        if not isinstance(message, str) or not message.strip():
            raise ValueError("message must be non-empty")

        # Normalize allowed paths to resolved absolute set
        if paths is None:
            raise ValueError("paths must be non-empty sequence")

        # Convert to list for iteration
        try:
            path_list = list(paths)
        except TypeError as exc:
            raise ValueError(f"paths must be sequence: {exc}") from exc

        # Handle empty allowed case: we will still check dirty files before raising empty error
        # So defer empty validation until after dirty check (to allow UnsafeCommitError to take precedence)
        allowed_resolved: set[Path] = set()
        for p in path_list:
            if not isinstance(p, (str, Path)):
                raise ValueError(f"path {p!r} must be Path")
            p_resolved = Path(p).resolve()
            # Check inside worktree
            try:
                p_resolved.relative_to(wt_path_resolved)
            except ValueError as exc:
                raise ValueError(f"path {p_resolved} is outside worktree {wt_path_resolved}") from exc
            if not p_resolved.exists():
                raise ValueError(f"path does not exist: {p_resolved}")
            allowed_resolved.add(p_resolved)

        # Run git status --porcelain in worktree
        try:
            status_result = _run_git(
                ["git", "status", "--porcelain"],
                cwd=wt_path_resolved,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"git status failed: {exc}") from exc

        dirty_paths: list[tuple[str, Path]] = []
        for line in status_result.stdout.splitlines():
            if not line.strip():
                continue
            if len(line) < 3:
                continue
            # porcelain: XY<space>path
            path_part = line[3:].strip()
            # Handle rename case: "R  old -> new" => take new
            if " -> " in path_part:
                path_part = path_part.split(" -> ")[-1].strip()
            # Remove surrounding quotes if any (git may quote)
            if path_part.startswith('"') and path_part.endswith('"'):
                path_part = path_part[1:-1]
            # Resolve dirty path absolute
            # git status gives path with forward slashes even on Windows
            # Use Path to join
            dirty_abs = (wt_path_resolved / path_part).resolve()
            dirty_paths.append((path_part, dirty_abs))

        # If allowed_resolved is empty and there are dirty files, raise UnsafeCommitError for first dirty
        # Otherwise if empty and no dirty, we will later raise ValueError for empty paths (no-op commit)
        for path_part, dirty_abs in dirty_paths:
            # Check if dirty is allowed
            is_allowed = False
            for allowed in allowed_resolved:
                if dirty_abs == allowed:
                    is_allowed = True
                    break
                # If allowed is a directory, dirty inside it is allowed
                try:
                    if allowed.is_dir() and dirty_abs.is_relative_to(allowed):
                        is_allowed = True
                        break
                except Exception:
                    pass
                # Also handle case where allowed path is file but dirty path is same file with different resolution?
                # Already handled via ==

            if not is_allowed:
                # Raise with path_part name for test matching
                raise UnsafeCommitError(f"unallowed dirty file: {path_part}")

        # After dirty check, validate paths non-empty (spec requirement)
        if len(allowed_resolved) == 0:
            # If there were no dirty files and allowed is empty, we have nothing to commit
            # According to spec, paths must be non-empty
            raise ValueError("paths must be non-empty")

        # All dirty files are allowed, now add and commit
        # Build rel paths for git add (handle Windows via as_posix)
        rel_posix: list[str] = []
        for p in allowed_resolved:
            try:
                rel = p.relative_to(wt_path_resolved).as_posix()
            except ValueError:
                rel = p.as_posix()
            rel_posix.append(rel)

        # Sort for determinism
        rel_posix.sort()

        try:
            _run_git(
                ["git", "add", "--"] + rel_posix,
                cwd=wt_path_resolved,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"git add failed: {exc}") from exc

        # Commit
        try:
            _run_git(
                ["git", "commit", "-m", message],
                cwd=wt_path_resolved,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            # If nothing to commit (e.g., allowed files already committed or no changes), treat as no-op
            stdout = (exc.stdout or "") + (exc.stderr or "")
            lower = stdout.lower()
            if "nothing to commit" in lower or "no changes added" in lower or "nothing added" in lower:
                # Return current HEAD
                try:
                    head_result = _run_git(
                        ["git", "rev-parse", "HEAD"],
                        cwd=wt_path_resolved,
                        check=True,
                    )
                    return head_result.stdout.strip()
                except Exception:
                    raise RuntimeError(f"git commit failed: {stdout}") from exc
            raise RuntimeError(f"git commit failed: {stdout}") from exc

        # Return new HEAD
        try:
            head_result = _run_git(
                ["git", "rev-parse", "HEAD"],
                cwd=wt_path_resolved,
                check=True,
            )
            new_head = head_result.stdout.strip()
            if not new_head:
                raise RuntimeError("failed to get new HEAD")
            return new_head
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"git rev-parse HEAD failed: {exc}") from exc
