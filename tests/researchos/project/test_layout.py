from pathlib import Path

import pytest

from researchos.project.layout import ResearchPaths, initialize_project_layout


def test_layout_ignores_runtime_data_but_not_manifest(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    paths = initialize_project_layout(tmp_path)
    ignored = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert paths.manifest.name == "project.yaml"
    assert ".researchos/research.db" in ignored
    assert ".researchos/runs/" in ignored
    assert ".researchos/artifacts/" in ignored
    assert ".researchos/project.yaml" not in ignored
    # Check ResearchPaths fields
    assert paths.database.name == "research.db"
    assert paths.records.name == "records"
    assert paths.library.name == "library"
    assert paths.runs.name == "runs"
    assert paths.artifacts.name == "artifacts"


def test_layout_requires_git_repo(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"\.git"):
        initialize_project_layout(tmp_path)


def test_layout_preserves_user_gitignore(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    initialize_project_layout(tmp_path)
    content = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    assert "node_modules/" in content
    assert ".researchos/research.db" in content


def test_layout_idempotent(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    p1 = initialize_project_layout(tmp_path)
    p2 = initialize_project_layout(tmp_path)
    assert p1.manifest == p2.manifest
    ignored = (tmp_path / ".gitignore").read_text(encoding="utf-8")
    # Should not duplicate lines
    assert ignored.count(".researchos/research.db") == 1


def test_layout_creates_directories(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    paths = initialize_project_layout(tmp_path)
    assert paths.root.exists()
    assert paths.records.exists()
    assert paths.library.exists()
    assert paths.runs.exists()
    assert paths.artifacts.exists()
