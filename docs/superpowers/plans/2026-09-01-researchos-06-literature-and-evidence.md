# ResearchOS 06: Literature and Evidence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build federated literature retrieval with provenance, content-addressed caching, claim/evidence links, and user-controlled validation.

**Architecture:** Source adapters return a common document-candidate format and fail independently. A deduplicator produces canonical documents, while cache references are global hashes and project pinning creates explicit local copies. Evidence is traceable to a passage/read depth and is never promoted to validated without a user decision.

**Tech Stack:** Python, HTTP clients already used by Hermes, SHA-256, SQLite projections, pytest.

**Spec:** `docs/superpowers/specs/2026-09-01-researchos-hermes-design.md`

## Global Constraints

- Search sources include arXiv, OpenAlex, Semantic Scholar, Crossref, PubMed, DBLP, CORE, DOAJ, Unpaywall, Papers With Code, web/GitHub, browser-based Scholar, and user documents where available.
- Source failure returns partial results with provenance gaps rather than failing the search.
- Deduplicate DOI first, arXiv ID second, normalized title/authors third.
- Snippets, abstracts, and full text are distinct read-depth values.
- Only the user can validate evidence; cached/provider data is never canonical by itself.

---

## File structure

| Path | Responsibility |
| --- | --- |
| `researchos/literature/models.py` | Candidate/document/passage/value types. |
| `researchos/literature/search.py` | Parallel source orchestration and partial-result report. |
| `researchos/literature/dedup.py` | DOI/arXiv/title-author deduplication. |
| `researchos/literature/cache.py` | Global content-addressed cache and project pinning. |
| `researchos/evidence/service.py` | Claim/evidence creation and validation events. |

### Task 1: Normalize and deduplicate federated search candidates

**Files:**
- Create: `researchos/literature/__init__.py`
- Create: `researchos/literature/models.py`
- Create: `researchos/literature/dedup.py`
- Create: `researchos/literature/search.py`
- Test: `tests/researchos/literature/test_dedup.py`
- Test: `tests/researchos/literature/test_search.py`

**Interfaces:**
- Produces `DocumentCandidate(title: str, authors: tuple[str, ...], doi: str | None, arxiv_id: str | None, source: str, read_depth: ReadDepth)`.
- Produces `deduplicate(candidates: Sequence[DocumentCandidate]) -> list[CanonicalDocument]`.
- Produces `FederatedSearch(adapters: Sequence[LiteratureSource]).search(query: str) -> SearchReport`.

- [ ] **Step 1: Write failing dedup and partial-failure tests**

```python
def test_deduplicate_prefers_doi_over_title_variation() -> None:
    docs = deduplicate([candidate(doi="10.1/x", title="Gated Models"), candidate(doi="10.1/X", title="Gated models: revised")])
    assert len(docs) == 1

def test_search_returns_successes_when_one_source_fails() -> None:
    report = FederatedSearch([StaticSource("arxiv"), FailingSource("crossref")]).search("gating")
    assert [d.source for d in report.documents] == ["arxiv"]
    assert report.failures[0].source == "crossref"
```

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/researchos/literature/test_dedup.py tests/researchos/literature/test_search.py -q`

Expected: FAIL because literature modules do not exist.

- [ ] **Step 3: Implement adapters and deterministic merge**

Define `LiteratureSource.search(query: str) -> Sequence[DocumentCandidate]`. Execute source calls concurrently with bounded timeouts, capture source-specific exceptions in `SearchFailure`, then deduplicate successful candidates. Normalize DOI case and URL prefixes, normalize arXiv versions, and compare title plus author overlap only when durable identifiers are absent.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/literature/test_dedup.py tests/researchos/literature/test_search.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/literature tests/researchos/literature
git commit -m "feat(researchos): federate and deduplicate literature search"
```

### Task 2: Implement content-addressed cache and project pinning

**Files:**
- Create: `researchos/literature/cache.py`
- Test: `tests/researchos/literature/test_cache.py`

**Interfaces:**
- Produces `DocumentCache(root: Path)` with `put(content: bytes, metadata: DocumentMetadata) -> CachedDocument`, `get(content_hash: str) -> CachedDocument`, and `pin(content_hash: str, project_library: Path) -> Path`.

- [ ] **Step 1: Write a failing hash/pin test**

```python
def test_cache_deduplicates_content_and_pins_an_explicit_project_copy(tmp_path: Path) -> None:
    cache = DocumentCache(tmp_path / "cache")
    first = cache.put(b"paper", metadata("a.pdf"))
    second = cache.put(b"paper", metadata("b.pdf"))
    pinned = cache.pin(first.content_hash, tmp_path / "repo/.researchos/library")
    assert first.content_hash == second.content_hash
    assert pinned.read_bytes() == b"paper"
```

- [ ] **Step 2: Run the test to verify failure**

Run: `uv run pytest tests/researchos/literature/test_cache.py -q`

Expected: FAIL because `DocumentCache` does not exist.

- [ ] **Step 3: Implement cache and safe pinning**

Address blobs by SHA-256 under a global configurable cache root. Keep source metadata separate from blob bytes. `pin()` must create a copy or hard link only inside the supplied `.researchos/library` directory, use a stable filename derived from document title/hash, and preserve licensing metadata.

- [ ] **Step 4: Run test**

Run: `uv run pytest tests/researchos/literature/test_cache.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/literature/cache.py tests/researchos/literature/test_cache.py
git commit -m "feat(researchos): cache and pin research documents"
```

### Task 3: Add evidence/claim traceability and user validation

**Files:**
- Create: `researchos/evidence/__init__.py`
- Create: `researchos/evidence/service.py`
- Test: `tests/researchos/evidence/test_service.py`

**Interfaces:**
- Produces `EvidenceService(repository: ResearchRepository)` with `record_claim(...) -> str`, `attach_evidence(claim_id: str, document_id: str, passage: str, read_depth: ReadDepth, actor: ActorRef) -> str`, and `validate(evidence_id: str, actor: ActorRef) -> None`.

- [ ] **Step 1: Write failing validation authority test**

```python
def test_validation_requires_user_confirmation(service: EvidenceService) -> None:
    evidence_id = service.attach_evidence("claim-1", "doc-1", "reported +1.1 F1", ReadDepth.ABSTRACT, AGENT)
    with pytest.raises(ValidationAuthorityError):
        service.validate(evidence_id, AGENT)
    service.validate(evidence_id, DESKTOP_OWNER)
```

- [ ] **Step 2: Run test to verify failure**

Run: `uv run pytest tests/researchos/evidence/test_service.py -q`

Expected: FAIL because `EvidenceService` does not exist.

- [ ] **Step 3: Implement event-backed claims and validation**

Persist `claim.recorded`, `evidence.attached`, `evidence.validation_proposed`, and `evidence.validated` events. Store document ID, exact passage, read depth, and confidence/caveat supplied by Hermes. Permit validation only for a configured user/reviewer actor after the decision service has recorded confirmation.

- [ ] **Step 4: Run test**

Run: `uv run pytest tests/researchos/evidence/test_service.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/evidence tests/researchos/evidence/test_service.py
git commit -m "feat(researchos): trace and validate research evidence"
```
