"""Read-only repository inspection for ResearchOS intake.

Spec: Plan02 Task1 requires RepositoryFacts.inspect(repo_root: Path) to use only
read-only git commands (rev-parse --show-toplevel, rev-parse HEAD, status
--porcelain) via subprocess.run(check=True, capture_output=True, text=True)
with utf-8 encoding, errors replace, timeout 5s. Must never mutate the
repository (no git add/commit). Detection is deterministic: uv.lock=>uv,
poetry.lock=>poetry, environment.yml=>conda, requirements.txt/requirements/*.txt=>pip,
Dockerfile=>docker. Collect lockfiles as Paths. Candidate commands scanned from
pyproject.toml, Makefile, package.json etc with minimal heuristics.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True, slots=True)
class RepositoryFacts:
    """Immutable facts about a local Git repository.

    Attributes:
        git_root: absolute Path to the git top-level directory
        head_commit: 40-char SHA of HEAD
        detected_managers: tuple of detected environment managers (uv, poetry, conda, pip, docker)
        lockfiles: tuple of Paths to lock/manifest files that were present
        candidate_commands: mapping of task name -> shell command heuristic
    """

    git_root: Path
    head_commit: str
    detected_managers: tuple[str, ...]
    lockfiles: tuple[Path, ...]
    candidate_commands: Mapping[str, str]

    @classmethod
    def inspect(cls, repo_root: Path) -> RepositoryFacts:
        """Inspect repo_root in a read-only manner and return facts.

        Args:
            repo_root: path to repository (or subdirectory within it). Must be a git repo.

        Returns:
            RepositoryFacts with git_root, head_commit, managers, lockfiles, commands.

        Raises:
            ValueError if repo_root is not a git repository or HEAD cannot be resolved.
            ValueError message contains ".git" for missing-repo cases (test contract).
        """
        repo_root = Path(repo_root).resolve()

        # --- Read-only git commands (never writes) ---
        # 1. git rev-parse --show-toplevel => git_root
        try:
            result_toplevel = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=str(repo_root),
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            git_root_str = result_toplevel.stdout.strip()
            if not git_root_str:
                raise ValueError(f"not a git repository (missing .git): {repo_root}")
            git_root = Path(git_root_str).resolve()
        except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f"not a git repository (missing .git): {repo_root}") from exc

        # 2. git rev-parse HEAD => head_commit
        try:
            result_head = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=str(repo_root),
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            head_commit = result_head.stdout.strip()
            if not head_commit:
                raise ValueError(f"unable to resolve HEAD: {repo_root}")
        except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f"unable to resolve HEAD: {repo_root}") from exc

        # 3. git status --porcelain => read-only check, never writes
        try:
            subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=str(repo_root),
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
        except (subprocess.CalledProcessError, FileNotFoundError, subprocess.TimeoutExpired) as exc:
            raise ValueError(f"git status failed: {repo_root}") from exc

        # --- Detection (deterministic, stdlib only, no writes) ---
        detected: list[str] = []
        lockfiles: list[Path] = []

        # uv.lock => uv
        uv_lock = git_root / "uv.lock"
        if uv_lock.exists():
            detected.append("uv")
            lockfiles.append(uv_lock)

        # poetry.lock => poetry
        poetry_lock = git_root / "poetry.lock"
        if poetry_lock.exists():
            detected.append("poetry")
            lockfiles.append(poetry_lock)

        # environment.yml / environment.yaml => conda
        env_yml = git_root / "environment.yml"
        env_yaml = git_root / "environment.yaml"
        if env_yml.exists():
            detected.append("conda")
            lockfiles.append(env_yml)
        elif env_yaml.exists():
            detected.append("conda")
            lockfiles.append(env_yaml)

        # requirements.txt / requirements/*.txt / requirements*.txt => pip
        # We collect lockfiles and mark pip once if any found.
        pip_lockfiles: list[Path] = []
        req_txt = git_root / "requirements.txt"
        if req_txt.exists():
            pip_lockfiles.append(req_txt)
        # requirements/*.txt
        req_dir = git_root / "requirements"
        if req_dir.is_dir():
            try:
                for p in sorted(req_dir.glob("*.txt")):
                    pip_lockfiles.append(p)
            except Exception:
                pass
        # requirements*.txt at root (e.g., requirements-dev.txt)
        # Avoid duplicating req_txt already added; use glob and deduplicate
        try:
            for p in sorted(git_root.glob("requirements*.txt")):
                if p not in pip_lockfiles:
                    # p may be requirements.txt already handled, but we deduplicate
                    if p.exists():
                        pip_lockfiles.append(p)
        except Exception:
            pass

        if pip_lockfiles:
            if "pip" not in detected:
                detected.append("pip")
            # Deduplicate while preserving order, sorted for determinism where possible
            seen: set[Path] = set()
            for p in pip_lockfiles:
                rp = p.resolve()
                # Use resolved path for dedup check but keep original Path for output
                if rp not in seen:
                    seen.add(rp)
                    # Ensure we use git_root-anchored path (resolved)
                    lockfiles.append(p)

        # Dockerfile => docker (no lockfile entry, manager only)
        dockerfile = git_root / "Dockerfile"
        if dockerfile.exists():
            if "docker" not in detected:
                detected.append("docker")

        # --- Candidate commands heuristic (read-only file reads) ---
        candidates: dict[str, str] = {}

        # pyproject.toml => minimal train candidate
        pyproject = git_root / "pyproject.toml"
        if pyproject.exists():
            candidates["train"] = "python train.py"
            # Attempt to parse with tomllib if available (Python 3.11+), but do not fail
            try:
                import tomllib  # type: ignore[import-not-found]

                with open(pyproject, "rb") as f:
                    data = tomllib.load(f)
                # If pyproject defines scripts, we could add them, but keep minimal
                # Ensure candidate remains if parsing succeeds
                _ = data  # suppress unused
            except Exception:
                pass

        # Makefile / makefile / GNUmakefile => targets
        makefile_path: Path | None = None
        for name in ("Makefile", "makefile", "GNUmakefile"):
            p = git_root / name
            if p.exists():
                makefile_path = p
                break
        if makefile_path is not None:
            try:
                text = makefile_path.read_text(encoding="utf-8", errors="replace")
                for line in text.splitlines():
                    # Match make target at start of line: "target:"  (ignore recipes and variables)
                    m = re.match(r"^([a-zA-Z0-9_.\-]+)\s*:", line)
                    if m:
                        target = m.group(1)
                        if target.startswith("."):
                            continue
                        if target not in candidates:
                            candidates[target] = f"make {target}"
            except Exception:
                pass

        # package.json => scripts
        pkg_json = git_root / "package.json"
        if pkg_json.exists():
            try:
                raw = pkg_json.read_text(encoding="utf-8", errors="replace")
                data = json.loads(raw)
                scripts = data.get("scripts")
                if isinstance(scripts, dict):
                    for name, _cmd in scripts.items():
                        if isinstance(name, str) and name not in candidates:
                            # Use npm run prefix; candidates are heuristic
                            candidates[name] = f"npm run {name}"
            except Exception:
                pass

        # Freeze candidate_commands as MappingProxyType for immutability
        # Keep type as Mapping[str,str] — caller sees read-only view
        frozen_candidates: Mapping[str, str] = MappingProxyType(dict(candidates))

        # Ensure detected_managers and lockfiles are tuples (immutable)
        return cls(
            git_root=git_root,
            head_commit=head_commit,
            detected_managers=tuple(detected),
            lockfiles=tuple(lockfiles),
            candidate_commands=frozen_candidates,
        )
