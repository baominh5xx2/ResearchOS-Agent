"""Environment detection — Plan03 Task2.

Detects project environment manager and lockfiles with deterministic precedence.

Precedence (highest to lowest):
  Dockerfile (docker) > uv.lock (uv) > poetry.lock (poetry) > environment.yml/yaml (conda) > requirements*.txt (pip) > pip fallback

Collects lockfiles as tuple of resolved Paths that exist, sorted for determinism.
Detected files mapping includes all recognized env files for debugging.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class EnvironmentSource:
    """Immutable description of detected project environment.

    Attributes:
        manager: canonical manager name (docker|uv|poetry|conda|pip)
        lockfiles: tuple of resolved Paths for lockfiles that exist, sorted
        repo_root: resolved absolute Path to repository root (or fallback cwd)
        detected_files: mapping from filename key to resolved Path for all env files found
    """

    manager: str
    lockfiles: tuple[Path, ...]
    repo_root: Path
    detected_files: dict[str, Path]


def _safe_resolve(p: Path) -> Path:
    try:
        return p.resolve()
    except Exception:
        return p


def detect_environment(repo_root: Path) -> EnvironmentSource:
    """Detect environment manager for repo_root with deterministic precedence.

    Args:
        repo_root: Path to repository root. If missing, not a directory, or otherwise
            invalid, returns pip fallback without raising.

    Returns:
        EnvironmentSource with manager, lockfiles, repo_root, detected_files
    """
    # Normalize repo_root input
    try:
        if repo_root is None:
            raise ValueError("repo_root is None")
        raw = Path(repo_root)
    except Exception:
        # fallback to cwd
        cwd = Path.cwd().resolve()
        return EnvironmentSource(manager="pip", lockfiles=(), repo_root=cwd, detected_files={})

    try:
        resolved_root = raw.resolve()
    except Exception:
        cwd = Path.cwd().resolve()
        return EnvironmentSource(manager="pip", lockfiles=(), repo_root=cwd, detected_files={})

    # If not exists or not a directory (file), fallback to pip
    try:
        if not resolved_root.exists() or not resolved_root.is_dir():
            return EnvironmentSource(manager="pip", lockfiles=(), repo_root=resolved_root, detected_files={})
    except Exception:
        return EnvironmentSource(manager="pip", lockfiles=(), repo_root=resolved_root, detected_files={})

    # Known file paths
    dockerfile = resolved_root / "Dockerfile"
    uv_lock = resolved_root / "uv.lock"
    poetry_lock = resolved_root / "poetry.lock"
    env_yml = resolved_root / "environment.yml"
    env_yaml = resolved_root / "environment.yaml"
    req_txt = resolved_root / "requirements.txt"
    pipfile = resolved_root / "Pipfile"
    pipfile_lock = resolved_root / "Pipfile.lock"
    pyproject = resolved_root / "pyproject.toml"

    # Glob patterns for requirements*.txt at root
    req_glob_root: list[Path] = []
    try:
        req_glob_root = [p for p in resolved_root.glob("requirements*.txt") if p.is_file()]
    except Exception:
        req_glob_root = []

    # requirements/*.txt
    req_subdir_glob: list[Path] = []
    req_dir = resolved_root / "requirements"
    try:
        if req_dir.is_dir():
            req_subdir_glob = [p for p in req_dir.glob("*.txt") if p.is_file()]
    except Exception:
        req_subdir_glob = []

    # Collect existence flags
    has_dockerfile = dockerfile.is_file()
    has_uv = uv_lock.is_file()
    has_poetry = poetry_lock.is_file()
    has_env_yml = env_yml.is_file()
    has_env_yaml = env_yaml.is_file()
    has_conda = has_env_yml or has_env_yaml
    # any requirements file
    has_req_txt = req_txt.is_file()
    has_req_glob = len(req_glob_root) > 0
    has_req_subdir = len(req_subdir_glob) > 0
    has_requirements = has_req_txt or has_req_glob or has_req_subdir
    has_pipfile = pipfile.is_file()

    # Determine manager by precedence
    if has_dockerfile:
        manager = "docker"
    elif has_uv:
        manager = "uv"
    elif has_poetry:
        manager = "poetry"
    elif has_conda:
        manager = "conda"
    elif has_requirements:
        manager = "pip"
    elif has_pipfile:
        manager = "pip"
    else:
        manager = "pip"

    # Collect lockfiles: all lock-like files that exist, sorted by name for determinism
    # Include: uv.lock, poetry.lock, environment.yml/yaml, requirements*.txt, requirements/*.txt, Pipfile.lock, Pipfile, pyproject.toml? But only those that exist and are relevant for hashing.
    # For determinism and test expectations, include at least: uv.lock, poetry.lock, environment files, requirements files, Pipfile.lock, Dockerfile
    candidates: list[Path] = []
    for p in [dockerfile, uv_lock, poetry_lock, env_yml, env_yaml, req_txt, pipfile, pipfile_lock, pyproject]:
        try:
            if p.is_file():
                candidates.append(_safe_resolve(p))
        except Exception:
            pass
    for p in req_glob_root:
        try:
            rp = _safe_resolve(p)
            if rp not in candidates:
                candidates.append(rp)
        except Exception:
            pass
    for p in req_subdir_glob:
        try:
            rp = _safe_resolve(p)
            if rp not in candidates:
                candidates.append(rp)
        except Exception:
            pass

    # Sort lockfiles by file name then full path for determinism
    # Filter to only include files that are considered lockfiles for fingerprint hashing?
    # Keep all candidates as lockfiles for maximal information; tests expect uv.lock etc. present.
    # But for manager pip, we should still include requirements files.
    # Sorting ensures deterministic tuple.
    try:
        candidates_sorted = tuple(sorted(candidates, key=lambda x: (x.name, x.as_posix())))
    except Exception:
        candidates_sorted = tuple(candidates)

    # Build detected_files dict: key is file name or relative identifier, value is resolved Path
    detected: dict[str, Path] = {}
    for p in candidates:
        # Use name as key; if duplicate names (e.g., requirements/*.txt has same name as root?), disambiguate
        key = p.name
        # Ensure uniqueness: if duplicate name, use relative posix
        if key in detected:
            try:
                rel = p.relative_to(resolved_root).as_posix()
                key = rel
            except Exception:
                key = p.as_posix()
        detected[key] = p
        # Also store relative key for Dockerfile etc. to satisfy test that checks "Dockerfile" key
        # Already handled

    # For additional robustness, also ensure Dockerfile key is exactly "Dockerfile" if present
    if has_dockerfile:
        detected["Dockerfile"] = _safe_resolve(dockerfile)
    if has_uv:
        detected["uv.lock"] = _safe_resolve(uv_lock)
    if has_poetry:
        detected["poetry.lock"] = _safe_resolve(poetry_lock)
    if has_env_yml:
        detected["environment.yml"] = _safe_resolve(env_yml)
    if has_env_yaml:
        detected["environment.yaml"] = _safe_resolve(env_yaml)
    if has_req_txt:
        detected["requirements.txt"] = _safe_resolve(req_txt)
    if has_pipfile:
        detected["Pipfile"] = _safe_resolve(pipfile)
    if pipfile_lock.is_file():
        detected["Pipfile.lock"] = _safe_resolve(pipfile_lock)

    # Add globbed requirement files with their name or relative path
    for p in req_glob_root:
        rp = _safe_resolve(p)
        key = p.name
        if key not in detected:
            detected[key] = rp
    for p in req_subdir_glob:
        rp = _safe_resolve(p)
        try:
            rel = p.relative_to(resolved_root).as_posix()
        except Exception:
            rel = p.name
        if rel not in detected and rp.name not in detected:
            detected[rel] = rp
        elif rel not in detected:
            detected[rel] = rp

    return EnvironmentSource(
        manager=manager,
        lockfiles=candidates_sorted,
        repo_root=resolved_root,
        detected_files=dict(detected),
    )
