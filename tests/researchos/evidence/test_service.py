"""TDD RED phase for Plan06 Task3 — evidence/claim traceability and user validation.

Covers brief verbatim plus additional edges:
- validation requires user confirmation (agent cannot validate)
- record_claim creates claim with ID and persists claim.recorded
- attach_evidence stores document_id, passage, read_depth and persists evidence.attached
- validate persists evidence.validated only for authorized actor
- handles multiple claims/evidences
- read_depth distinct values (SNIPPET, ABSTRACT, FULL_TEXT)
- evidence cannot be validated without user confirmation (actor kind check)
"""

from __future__ import annotations

import pytest
from pathlib import Path

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent
from researchos.evidence import EvidenceService, ReadDepth, ValidationAuthorityError

AGENT = ActorRef(kind="agent", id="agent-1")
DESKTOP_OWNER = ActorRef(kind="desktop", id="owner")
REVIEWER = ActorRef(kind="reviewer", id="reviewer-1")
USER = ActorRef(kind="user", id="user-1")


@pytest.fixture
def repo(tmp_path: Path) -> ResearchRepository:
    r = ResearchRepository(tmp_path / "research.db")
    r.initialize()
    r.append(
        ResearchEvent.create(
            "p-1", "project.created", {"question": "Q", "primary_session_id": "primary"}, DESKTOP_OWNER
        )
    )
    return r


@pytest.fixture
def service(repo: ResearchRepository) -> EvidenceService:
    return EvidenceService(repo)


# --- Verbatim snippet from brief ---


def test_validation_requires_user_confirmation(service: EvidenceService) -> None:
    evidence_id = service.attach_evidence("claim-1", "doc-1", "reported +1.1 F1", ReadDepth.ABSTRACT, AGENT)
    with pytest.raises(ValidationAuthorityError):
        service.validate(evidence_id, AGENT)
    service.validate(evidence_id, DESKTOP_OWNER)


# --- Additional edges ---


def test_record_claim_creates_claim_with_id_and_persists_event(repo: ResearchRepository, service: EvidenceService) -> None:
    claim_id = service.record_claim("p-1", "Transformers generalize better", DESKTOP_OWNER)
    assert isinstance(claim_id, str)
    assert claim_id.strip() != ""
    # should persist claim.recorded event in repo for project p-1
    events = repo.events("p-1")
    # find claim.recorded with claim_id
    rec = [e for e in events if e.event_type == "claim.recorded"]
    assert len(rec) >= 1
    # last recorded should have claim_id matching
    found = any(e.payload.get("claim_id") == claim_id for e in rec)  # type: ignore[attr-defined]
    assert found, f"claim.recorded event with claim_id {claim_id} not found"
    # statement should be stored
    payload = next(e.payload for e in rec if e.payload.get("claim_id") == claim_id)  # type: ignore[attr-defined]
    assert payload.get("statement") == "Transformers generalize better"


def test_attach_evidence_stores_document_id_passage_read_depth_and_persists(repo: ResearchRepository, service: EvidenceService) -> None:
    claim_id = service.record_claim("p-1", "Claim A", DESKTOP_OWNER)
    evidence_id = service.attach_evidence(claim_id, "doc-42", "exact passage text", ReadDepth.FULL_TEXT, DESKTOP_OWNER)
    assert isinstance(evidence_id, str)
    assert evidence_id.strip() != ""
    events = repo.events("p-1")
    attached = [e for e in events if e.event_type == "evidence.attached"]
    assert len(attached) >= 1
    ev = next(e for e in attached if e.payload.get("evidence_id") == evidence_id)  # type: ignore[attr-defined]
    assert ev.payload.get("document_id") == "doc-42"  # type: ignore[attr-defined]
    assert ev.payload.get("passage") == "exact passage text"  # type: ignore[attr-defined]
    # read_depth distinct value stored as string/value
    rd = ev.payload.get("read_depth")  # type: ignore[attr-defined]
    assert rd == ReadDepth.FULL_TEXT.value or rd == ReadDepth.FULL_TEXT or rd == "full_text"
    assert ev.payload.get("claim_id") == claim_id  # type: ignore[attr-defined]


def test_validate_persists_evidence_validated_only_for_authorized_actor(repo: ResearchRepository, service: EvidenceService) -> None:
    claim_id = service.record_claim("p-1", "Claim B", DESKTOP_OWNER)
    evidence_id = service.attach_evidence(claim_id, "doc-1", "passage", ReadDepth.ABSTRACT, AGENT)
    # before validation, no validated event for this evidence
    before = [e for e in repo.events("p-1") if e.event_type == "evidence.validated" and e.payload.get("evidence_id") == evidence_id]  # type: ignore[attr-defined]
    assert len(before) == 0
    # agent cannot validate
    with pytest.raises(ValidationAuthorityError):
        service.validate(evidence_id, AGENT)
    # still no validated event after failed attempt
    after_fail = [e for e in repo.events("p-1") if e.event_type == "evidence.validated" and e.payload.get("evidence_id") == evidence_id]  # type: ignore[attr-defined]
    assert len(after_fail) == 0
    # desktop owner can validate
    service.validate(evidence_id, DESKTOP_OWNER)
    after_ok = [e for e in repo.events("p-1") if e.event_type == "evidence.validated" and e.payload.get("evidence_id") == evidence_id]  # type: ignore[attr-defined]
    assert len(after_ok) == 1
    assert after_ok[0].payload.get("evidence_id") == evidence_id  # type: ignore[attr-defined]


def test_handles_multiple_claims_evidences(repo: ResearchRepository, service: EvidenceService) -> None:
    c1 = service.record_claim("p-1", "Claim 1", DESKTOP_OWNER)
    c2 = service.record_claim("p-1", "Claim 2", DESKTOP_OWNER)
    assert c1 != c2
    e1 = service.attach_evidence(c1, "doc-1", "passage 1", ReadDepth.SNIPPET, DESKTOP_OWNER)
    e2 = service.attach_evidence(c1, "doc-2", "passage 2", ReadDepth.ABSTRACT, DESKTOP_OWNER)
    e3 = service.attach_evidence(c2, "doc-3", "passage 3", ReadDepth.FULL_TEXT, DESKTOP_OWNER)
    assert len({e1, e2, e3}) == 3
    # each evidence attached correctly
    events = repo.events("p-1")
    attached = [e for e in events if e.event_type == "evidence.attached"]
    assert len(attached) >= 3
    # validate each with owner should succeed
    service.validate(e1, DESKTOP_OWNER)
    service.validate(e2, USER)
    service.validate(e3, REVIEWER)
    validated = [e for e in repo.events("p-1") if e.event_type == "evidence.validated"]
    assert len([e for e in validated if e.payload.get("evidence_id") in (e1, e2, e3)]) == 3  # type: ignore[attr-defined]


def test_read_depth_distinct_values() -> None:
    assert ReadDepth.SNIPPET != ReadDepth.ABSTRACT
    assert ReadDepth.ABSTRACT != ReadDepth.FULL_TEXT
    assert ReadDepth.SNIPPET != ReadDepth.FULL_TEXT
    # values distinct strings
    assert ReadDepth.SNIPPET.value != ReadDepth.ABSTRACT.value
    assert ReadDepth.ABSTRACT.value != ReadDepth.FULL_TEXT.value
    # all three are string-like
    for rd in (ReadDepth.SNIPPET, ReadDepth.ABSTRACT, ReadDepth.FULL_TEXT):
        assert isinstance(rd.value, str)


def test_attach_evidence_with_each_read_depth(service: EvidenceService, repo: ResearchRepository) -> None:
    claim_id = service.record_claim("p-1", "Claim RD", DESKTOP_OWNER)
    for depth in (ReadDepth.SNIPPET, ReadDepth.ABSTRACT, ReadDepth.FULL_TEXT):
        eid = service.attach_evidence(claim_id, f"doc-{depth.value}", f"passage {depth.value}", depth, DESKTOP_OWNER)
        # ensure stored correctly
        ev = next(e for e in repo.events("p-1") if e.event_type == "evidence.attached" and e.payload.get("evidence_id") == eid)  # type: ignore[attr-defined]
        stored = ev.payload.get("read_depth")  # type: ignore[attr-defined]
        assert stored == depth.value or stored == depth or stored == depth.name


def test_evidence_cannot_be_validated_without_user_confirmation_via_actor_kind(service: EvidenceService) -> None:
    # agent attaches evidence, agent validation must fail, only desktop/owner/reviewer/user succeeds
    claim_id = service.record_claim("p-1", "Claim auth", DESKTOP_OWNER)
    evidence_id = service.attach_evidence(claim_id, "doc-1", "passage", ReadDepth.ABSTRACT, AGENT)
    # agent fails
    with pytest.raises(ValidationAuthorityError):
        service.validate(evidence_id, AGENT)
    # system/mirror also fails (not user)
    for bad_kind in ("system", "mirror", "hermes"):
        bad = ActorRef(kind=bad_kind, id="x")
        with pytest.raises(ValidationAuthorityError):
            service.validate(evidence_id, bad)
    # good kinds succeed
    for good in (DESKTOP_OWNER, REVIEWER, USER, ActorRef(kind="owner", id="o2")):
        # need fresh evidence per good actor because after validated, further validates may be allowed but we test fresh
        eid = service.attach_evidence(claim_id, "doc-1", "passage", ReadDepth.SNIPPET, DESKTOP_OWNER)
        service.validate(eid, good)  # should not raise


def test_validation_persists_evidence_validated_event_with_correct_project(repo: ResearchRepository, service: EvidenceService) -> None:
    claim_id = service.record_claim("p-1", "Claim for validation trace", DESKTOP_OWNER)
    evidence_id = service.attach_evidence(claim_id, "doc-1", "reported +1.1 F1", ReadDepth.ABSTRACT, DESKTOP_OWNER)
    service.validate(evidence_id, DESKTOP_OWNER)
    events = repo.events("p-1")
    # should have at least claim.recorded, evidence.attached, evidence.validated
    types = [e.event_type for e in events]
    assert "claim.recorded" in types
    assert "evidence.attached" in types
    assert "evidence.validated" in types
    # validated event payload should reference evidence_id
    validated = [e for e in events if e.event_type == "evidence.validated"]
    assert any(e.payload.get("evidence_id") == evidence_id for e in validated)  # type: ignore[attr-defined]


def test_attach_evidence_with_arbitrary_claim_id_fallback(service: EvidenceService, repo: ResearchRepository) -> None:
    # brief snippet uses "claim-1" without prior record_claim — must still persist under p-1
    eid = service.attach_evidence("claim-1", "doc-1", "reported +1.1 F1", ReadDepth.ABSTRACT, AGENT)
    events = repo.events("p-1")
    assert any(e.event_type == "evidence.attached" and e.payload.get("evidence_id") == eid for e in events)  # type: ignore[attr-defined]
    # and validate should work with owner
    service.validate(eid, DESKTOP_OWNER)
    assert any(e.event_type == "evidence.validated" and e.payload.get("evidence_id") == eid for e in repo.events("p-1"))  # type: ignore[attr-defined]
