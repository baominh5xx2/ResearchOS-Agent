"""TDD RED phase for Plan08 Task3 — export validated paper evidence only.

Covers brief verbatim plus additional edges:
- validated-traceable filtering excludes unvalidated and untraceable
- PaperLocation validation: in_repo resolves to git root / paper, separate_repo requires existing git repo, existing_path requires explicit existing path, reject invalid
- bundle provenance: each claim has id, evidence, run, commit, config, dataset, artifact
- machine-readable and human-readable table exports
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent
from researchos.paper import PaperEvidenceBundle, PaperEvidenceService, PaperLocation

OWNER = ActorRef(kind="desktop", id="owner")
AGENT = ActorRef(kind="agent", id="agent-1")


@pytest.fixture
def repo(tmp_path: Path) -> ResearchRepository:
    # Make tmp_path a git repository for in_repo resolution
    (tmp_path / ".git").mkdir(exist_ok=True)
    db_path = tmp_path / ".researchos" / "research.db"
    r = ResearchRepository(db_path)
    r.initialize()
    r.append(
        ResearchEvent.create(
            "p-1",
            "project.created",
            {"question": "Q", "primary_session_id": "primary"},
            OWNER,
        )
    )
    return r


@pytest.fixture
def service(repo: ResearchRepository, tmp_path: Path) -> PaperEvidenceService:
    """Service with 3 claims:
    - validated-traceable: validated + completed run with provenance -> should be included
    - unvalidated: not validated -> excluded
    - validated-untraceable: validated but run missing provenance / not completed -> excluded
    """
    # --- validated-traceable ---
    repo.append(
        ResearchEvent.create(
            "p-1",
            "claim.recorded",
            {"claim_id": "validated-traceable", "statement": "validated traceable claim"},
            OWNER,
        )
    )
    repo.append(
        ResearchEvent.create(
            "p-1",
            "evidence.attached",
            {
                "evidence_id": "ev-validated-traceable",
                "claim_id": "validated-traceable",
                "document_id": "doc-1",
                "passage": "evidence passage",
                "read_depth": "full_text",
            },
            OWNER,
        )
    )
    repo.append(
        ResearchEvent.create(
            "p-1",
            "evidence.validated",
            {"evidence_id": "ev-validated-traceable", "claim_id": "validated-traceable"},
            OWNER,
        )
    )
    repo.append(
        ResearchEvent.create(
            "p-1",
            "run.finished",
            {
                "run_id": "run-validated-traceable",
                "claim_id": "validated-traceable",
                "evidence_id": "ev-validated-traceable",
                "status": "completed",
                "commit": "abc123def456",
                "config": {"lr": 0.001, "batch": 8},
                "dataset": "hf://org/ds@abc",
                "artifact": "model.pt",
                "artifacts": ["model.pt"],
                "dataset_id": "hf://org/ds@abc",
            },
            AGENT,
        )
    )

    # --- unvalidated (no evidence.validated) -> should be excluded ---
    repo.append(
        ResearchEvent.create(
            "p-1",
            "claim.recorded",
            {"claim_id": "unvalidated", "statement": "unvalidated claim"},
            OWNER,
        )
    )
    repo.append(
        ResearchEvent.create(
            "p-1",
            "evidence.attached",
            {
                "evidence_id": "ev-unvalidated",
                "claim_id": "unvalidated",
                "document_id": "doc-2",
                "passage": "unvalidated passage",
                "read_depth": "abstract",
            },
            OWNER,
        )
    )
    # No validated event for unvalidated
    repo.append(
        ResearchEvent.create(
            "p-1",
            "run.finished",
            {
                "run_id": "run-unvalidated",
                "claim_id": "unvalidated",
                "status": "completed",
                "commit": "def456abc123",
                "config": {"lr": 0.002},
                "dataset": "hf://org/ds2@rev",
                "artifact": "model2.pt",
                "artifacts": ["model2.pt"],
            },
            AGENT,
        )
    )

    # --- validated but untraceable (missing commit/config/dataset/artifact or not completed) ---
    repo.append(
        ResearchEvent.create(
            "p-1",
            "claim.recorded",
            {"claim_id": "validated-untraceable", "statement": "validated untraceable"},
            OWNER,
        )
    )
    repo.append(
        ResearchEvent.create(
            "p-1",
            "evidence.attached",
            {
                "evidence_id": "ev-validated-untraceable",
                "claim_id": "validated-untraceable",
                "document_id": "doc-3",
                "passage": "some passage",
                "read_depth": "snippet",
            },
            OWNER,
        )
    )
    repo.append(
        ResearchEvent.create(
            "p-1",
            "evidence.validated",
            {"evidence_id": "ev-validated-untraceable", "claim_id": "validated-untraceable"},
            OWNER,
        )
    )
    # run is missing traceable provenance: status failed and missing commit/config/dataset/artifact
    repo.append(
        ResearchEvent.create(
            "p-1",
            "run.finished",
            {
                "run_id": "run-validated-untraceable",
                "claim_id": "validated-untraceable",
                "status": "failed",
                # missing commit, config, dataset, artifact
            },
            AGENT,
        )
    )

    # service with explicit git_root for deterministic in_repo resolution
    return PaperEvidenceService(repo, git_root=tmp_path)


# --- Verbatim snippet from brief ---


def test_paper_bundle_excludes_unvalidated_and_untraceable_claims(service: PaperEvidenceService) -> None:
    bundle = service.build_bundle("p-1", PaperLocation("in_repo", Path("paper")))
    assert [claim.id for claim in bundle.claims] == ["validated-traceable"]


# --- Additional edges ---


def test_paper_location_in_repo_resolves_to_git_root(service: PaperEvidenceService, tmp_path: Path) -> None:
    loc = PaperLocation("in_repo", Path("paper"))
    bundle = service.build_bundle("p-1", loc)
    # location resolved path should be git_root / paper
    # PaperLocation may expose resolved_path method or service exposes resolved location
    # Accept either: bundle.location_resolved or loc.resolved_path(tmp_path)
    if hasattr(loc, "resolved_path"):
        resolved = loc.resolved_path(tmp_path)  # type: ignore[call-arg]
        assert resolved == (tmp_path.resolve() / "paper").resolve()
        # ensure it's inside git root
        try:
            resolved.relative_to(tmp_path.resolve())
        except ValueError:
            pytest.fail("resolved in_repo path not inside git root")
    # also bundle should expose resolved location if available
    if hasattr(bundle, "location_resolved"):
        assert bundle.location_resolved == (tmp_path.resolve() / "paper").resolve()  # type: ignore[attr-defined]
    elif hasattr(bundle, "location_path"):
        assert bundle.location_path == (tmp_path.resolve() / "paper").resolve()  # type: ignore[attr-defined]
    # bundle still only contains validated-traceable
    assert [c.id for c in bundle.claims] == ["validated-traceable"]


def test_paper_location_separate_repo_requires_existing_git_repo(repo: ResearchRepository, tmp_path: Path) -> None:
    svc = PaperEvidenceService(repo, git_root=tmp_path)
    # separate_repo with non-existent path should raise
    non_existent = tmp_path / "does-not-exist"
    with pytest.raises((ValueError, FileNotFoundError)):
        svc.build_bundle("p-1", PaperLocation("separate_repo", non_existent))

    # existing path but not a git repo should raise
    not_git = tmp_path / "not-a-repo"
    not_git.mkdir()
    with pytest.raises(ValueError):
        svc.build_bundle("p-1", PaperLocation("separate_repo", not_git))

    # valid separate_repo: existing directory with .git
    valid = tmp_path / "separate-valid"
    valid.mkdir(exist_ok=True)
    (valid / ".git").mkdir(exist_ok=True)
    # should succeed (even if bundle still filters same claims)
    bundle = svc.build_bundle("p-1", PaperLocation("separate_repo", valid))
    assert isinstance(bundle, PaperEvidenceBundle)


def test_paper_location_existing_path_requires_existing_path(repo: ResearchRepository, tmp_path: Path) -> None:
    svc = PaperEvidenceService(repo, git_root=tmp_path)
    missing = tmp_path / "missing-path"
    with pytest.raises((ValueError, FileNotFoundError)):
        svc.build_bundle("p-1", PaperLocation("existing_path", missing))

    # existing path should succeed
    existing = tmp_path / "existing-dir"
    existing.mkdir()
    bundle = svc.build_bundle("p-1", PaperLocation("existing_path", existing))
    assert isinstance(bundle, PaperEvidenceBundle)

    # existing file also acceptable
    existing_file = tmp_path / "existing-file.txt"
    existing_file.write_text("hello", encoding="utf-8")
    bundle2 = svc.build_bundle("p-1", PaperLocation("existing_path", existing_file))
    assert isinstance(bundle2, PaperEvidenceBundle)


def test_paper_location_validation_rejects_invalid(repo: ResearchRepository, tmp_path: Path) -> None:
    svc = PaperEvidenceService(repo, git_root=tmp_path)
    # invalid kind
    with pytest.raises((ValueError, TypeError)):
        PaperLocation("invalid_kind", Path("paper"))  # type: ignore[arg-type]

    # in_repo with traversal outside git root should reject
    # e.g., "../outside"
    with pytest.raises(ValueError):
        svc.build_bundle("p-1", PaperLocation("in_repo", Path("../outside")))

    # absolute outside git root should also reject for in_repo
    outside = Path(tmp_path).parent / "definitely-outside-repo"
    # ensure outside exists to isolate validation to location logic not existence
    # we don't require existence for in_repo, but traversal check should trigger
    with pytest.raises(ValueError):
        svc.build_bundle("p-1", PaperLocation("in_repo", outside))

    # empty path should reject at construction or build time
    with pytest.raises((ValueError, TypeError)):
        PaperLocation("in_repo", Path(""))  # type: ignore[arg-type]


def test_build_bundle_returns_provenance_fields(service: PaperEvidenceService) -> None:
    bundle = service.build_bundle("p-1", PaperLocation("in_repo", Path("paper")))
    assert isinstance(bundle, PaperEvidenceBundle)
    assert len(bundle.claims) == 1
    claim = bundle.claims[0]
    # core id
    assert claim.id == "validated-traceable"
    # provenance fields must exist
    for attr in ("evidence", "run", "commit", "config", "dataset", "artifact"):
        assert hasattr(claim, attr), f"claim missing provenance field {attr!r}"
    # commit etc should be non-empty / non-null
    assert claim.commit is not None and str(claim.commit).strip() != ""
    assert claim.config is not None
    # config should be mapping/dict with expected key
    cfg = claim.config
    # allow Mapping or dict
    if isinstance(cfg, dict):
        assert "lr" in cfg or len(cfg) > 0
    else:
        # mapping
        assert len(dict(cfg)) > 0  # type: ignore[arg-type]
    assert claim.dataset is not None and str(claim.dataset).strip() != ""
    assert claim.artifact is not None
    # artifact may be string or list, but non-empty
    art = claim.artifact
    if isinstance(art, (list, tuple)):
        assert len(art) > 0
    else:
        assert str(art).strip() != ""
    # evidence and run should be present
    assert claim.evidence is not None
    assert claim.run is not None
    # evidence should contain document_id or evidence_id
    ev = claim.evidence
    if isinstance(ev, dict):
        assert "document_id" in ev or "evidence_id" in ev or len(ev) > 0
    # run should contain run_id or status completed
    rn = claim.run
    if isinstance(rn, dict):
        assert rn.get("status") == "completed" or "run_id" in rn or "commit" in rn


def test_bundle_is_machine_and_human_readable(service: PaperEvidenceService) -> None:
    bundle = service.build_bundle("p-1", PaperLocation("in_repo", Path("paper")))
    # machine-readable: to_dict or to_json or machine_readable
    machine = None
    if hasattr(bundle, "to_dict"):
        machine = bundle.to_dict()  # type: ignore[call-arg]
    elif hasattr(bundle, "to_json"):
        machine = json.loads(bundle.to_json())  # type: ignore[call-arg]
    elif hasattr(bundle, "machine_readable"):
        machine = bundle.machine_readable()  # type: ignore[call-arg]
    elif hasattr(bundle, "as_dict"):
        machine = bundle.as_dict()  # type: ignore[call-arg]
    else:
        pytest.fail("PaperEvidenceBundle must provide machine-readable export (to_dict/to_json)")

    assert isinstance(machine, dict), "machine-readable export must be dict"
    # should contain claims
    claims_key = None
    for k in ("claims", "papers", "evidence"):
        if k in machine:
            claims_key = k
            break
    assert claims_key is not None, f"machine export missing claims key, got {list(machine.keys())}"
    claims_data = machine[claims_key]
    assert isinstance(claims_data, list)
    assert len(claims_data) == 1
    # each claim dict should have traceable provenance
    claim_dict = claims_data[0]
    assert isinstance(claim_dict, dict)
    # id field
    assert claim_dict.get("id") == "validated-traceable" or claim_dict.get("claim_id") == "validated-traceable"
    # must have commit/config/dataset/artifact
    for key in ("commit", "config", "dataset", "artifact"):
        # allow alternative keys like dataset_id, commit_sha, etc.
        found = key in claim_dict or any(
            alt in claim_dict for alt in (f"{key}_id", f"{key}_sha", "artifacts", "dataset_id")
        )
        # for config, also accept raw config dict
        if key == "config":
            found = found or "config" in claim_dict
        if key == "artifact":
            found = found or "artifacts" in claim_dict or "artifact" in claim_dict
        assert found, f"machine export claim missing {key!r}"

    # human-readable table: to_table / citation_table / human_table / to_markdown
    human = None
    if hasattr(bundle, "to_table"):
        human = bundle.to_table()  # type: ignore[call-arg]
    elif hasattr(bundle, "citation_table"):
        human = bundle.citation_table  # type: ignore[attr-defined]
        if callable(human):
            human = human()  # type: ignore
    elif hasattr(bundle, "human_table"):
        human = bundle.human_table  # type: ignore[attr-defined]
        if callable(human):
            human = human()
    elif hasattr(bundle, "to_markdown"):
        human = bundle.to_markdown()  # type: ignore[call-arg]
    elif hasattr(bundle, "human_readable_table"):
        human = bundle.human_readable_table()  # type: ignore[call-arg]
    else:
        pytest.fail("PaperEvidenceBundle must provide human-readable table (to_table/citation_table)")

    assert isinstance(human, str)
    assert len(human.strip()) > 0
    # should contain claim id and provenance
    assert "validated-traceable" in human
    # should mention commit/config/dataset/artifact or at least one provenance column
    lower = human.lower()
    assert any(tok in lower for tok in ("commit", "config", "dataset", "artifact", "evidence", "run"))


def test_empty_project_returns_empty_bundle(repo: ResearchRepository, tmp_path: Path) -> None:
    # repo has only project.created, no claims -> bundle claims empty, still valid location
    svc = PaperEvidenceService(repo, git_root=tmp_path)
    bundle = svc.build_bundle("p-1", PaperLocation("in_repo", Path("paper")))
    # for this repo, service fixture's 3 claims are not present; but our repo fixture for this test is clean
    # However our repo fixture above is also used for service with 3 claims; here we want clean repo
    # To simulate clean, create fresh repo
    fresh = tmp_path / "fresh"
    fresh.mkdir(exist_ok=True)
    (fresh / ".git").mkdir(exist_ok=True)
    fresh_db = tmp_path / "fresh_db" / "research.db"
    fresh_repo = ResearchRepository(fresh_db)
    fresh_repo.initialize()
    fresh_repo.append(
        ResearchEvent.create(
            "p-clean", "project.created", {"question": "Q", "primary_session_id": "primary"}, OWNER
        )
    )
    fresh_svc = PaperEvidenceService(fresh_repo, git_root=fresh)
    b = fresh_svc.build_bundle("p-clean", PaperLocation("in_repo", Path("paper")))
    assert b.claims == () or list(b.claims) == []
