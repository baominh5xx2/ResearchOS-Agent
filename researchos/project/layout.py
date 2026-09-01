"""Safe .researchos layout creation and .gitignore entries for Plan 01 Task 3.

Spec: initialize_project_layout(repo_root) must:
- require repo_root/.git to exist
- create only .researchos children
- append exact ignore lines for research.db, runs/, artifacts/ without
  removing user ignore rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ResearchPaths:
    """Paths for a research project.

    Attributes:
        root: .researchos directory
        manifest: .researchos/project.yaml (committed)
        database: .researchos/research.db (gitignored)
        records: .researchos/records/ (committed)
        library: .researchos/library/ (committed subset)
        runs: .researchos/runs/ (gitignored)
        artifacts: .researchos/artifacts/ (gitignored)
    """

    root: Path
    manifest: Path
    database: Path
    records: Path
    library: Path
    runs: Path
    artifacts: Path


# Exact lines to be appended to .gitignore — must match test expectations
_GITIGNORE_LINES = [
    ".researchos/research.db",
    ".researchos/runs/",
    ".researchos/artifacts/",
]


def initialize_project_layout(repo_root: Path) -> ResearchPaths:
    """Initialize .researchos layout under repo_root.

    Args:
        repo_root: path to git repository root (must contain .git)

    Returns:
        ResearchPaths with all relevant paths.

    Raises:
        ValueError if .git does not exist.
    """
    repo_root = Path(repo_root).resolve()
    git_dir = repo_root / ".git"
    if not git_dir.exists():
        raise ValueError(f"repo_root must be a git repository (missing .git): {repo_root}")

    research_root = repo_root / ".researchos"
    records = research_root / "records"
    library = research_root / "library"
    runs = research_root / "runs"
    artifacts = research_root / "artifacts"
    manifest = research_root / "project.yaml"
    database = research_root / "research.db"

    # Only create .researchos children — never touch repo_root directly except .gitignore
    for p in [research_root, records, library, runs, artifacts]:
        p.mkdir(parents=True, exist_ok=True)

    # Handle .gitignore: append exact lines if missing, preserve user rules
    gitignore_path = repo_root / ".gitignore"
    existing_lines: list[str] = []
    existing_content = ""
    if gitignore_path.exists():
        try:
            existing_content = gitignore_path.read_text(encoding="utf-8")
            existing_lines = [line.rstrip("\n") for line in existing_content.splitlines()]
        except Exception:
            existing_lines = []
            existing_content = ""

    # Determine which lines are missing (exact match, not substring)
    # We treat lines as stripped but preserve original file content
    existing_set = {line.strip() for line in existing_lines if line.strip() != ""}
    missing = [line for line in _GITIGNORE_LINES if line not in existing_set]

    if missing:
        # Append missing lines, ensuring file ends with newline
        to_append = ""
        if existing_content and not existing_content.endswith("\n"):
            to_append += "\n"
        for line in missing:
            to_append += line + "\n"
        # Use append mode to preserve user content
        with gitignore_path.open("a", encoding="utf-8") as f:
            f.write(to_append)
    else:
        # If file didn't exist at all, we already created parent dirs, but need to ensure file exists if we didn't append?
        # The above block would have created file via append. If file existed and no missing lines, do nothing.
        # If file didn't exist and we had no missing (impossible since missing would be all), we need to create it.
        if not gitignore_path.exists():
            gitignore_path.write_text("\n".join(_GITIGNORE_LINES) + "\n", encoding="utf-8")

    return ResearchPaths(
        root=research_root,
        manifest=manifest,
        database=database,
        records=records,
        library=library,
        runs=runs,
        artifacts=artifacts,
    )
