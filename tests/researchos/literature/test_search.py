"""TDD RED phase for Plan06 Task1 — federated search.

Covers brief verbatim plus additional edges:
- partial failure returns successes + failures
- all sources failing
- no adapters
- DOI/arXiv normalization through search
- deduplication across sources
"""

from __future__ import annotations

from typing import Sequence

import pytest

from researchos.literature.models import DocumentCandidate, ReadDepth
from researchos.literature.search import FederatedSearch


def _candidate(
    *,
    title: str = "Gated Models",
    authors: tuple[str, ...] = ("Alice",),
    doi: str | None = None,
    arxiv_id: str | None = None,
    source: str = "arxiv",
    read_depth: ReadDepth = ReadDepth.ABSTRACT,
) -> DocumentCandidate:
    return DocumentCandidate(
        title=title,
        authors=authors,
        doi=doi,
        arxiv_id=arxiv_id,
        source=source,
        read_depth=read_depth,
    )


class StaticSource:
    """Returns a fixed list of candidates."""

    def __init__(self, source: str, candidates: Sequence[DocumentCandidate] | None = None) -> None:
        self.source = source
        self._candidates = list(candidates) if candidates is not None else [_candidate(source=source)]

    def search(self, query: str) -> Sequence[DocumentCandidate]:
        _ = query
        return self._candidates


class FailingSource:
    """Always raises."""

    def __init__(self, source: str, exc: Exception | None = None) -> None:
        self.source = source
        self._exc = exc or RuntimeError(f"source {source} failed")

    def search(self, query: str) -> Sequence[DocumentCandidate]:
        _ = query
        raise self._exc


# --- Verbatim snippet from brief ---


def test_search_returns_successes_when_one_source_fails() -> None:
    report = FederatedSearch([StaticSource("arxiv"), FailingSource("crossref")]).search("gating")
    assert [d.source for d in report.documents] == ["arxiv"]
    assert report.failures[0].source == "crossref"


# --- Additional edges ---


def test_search_all_sources_failing_returns_empty_documents_and_failures_for_each() -> None:
    report = FederatedSearch([FailingSource("arxiv"), FailingSource("crossref")]).search("gating")
    assert report.documents == []
    assert len(report.failures) == 2
    sources = {f.source for f in report.failures}
    assert sources == {"arxiv", "crossref"}


def test_search_with_no_adapters_returns_empty() -> None:
    report = FederatedSearch([]).search("anything")
    assert report.documents == []
    assert report.failures == []


def test_search_deduplicates_across_sources_via_doi() -> None:
    a = StaticSource("arxiv", [_candidate(doi="10.1/x", title="Gated Models", source="arxiv")])
    b = StaticSource("crossref", [_candidate(doi="10.1/X", title="Gated models revised", source="crossref")])
    report = FederatedSearch([a, b]).search("gating")
    assert len(report.documents) == 1
    # first occurrence wins
    assert report.documents[0].source == "arxiv"
    assert report.failures == []


def test_search_deduplicates_across_sources_via_arxiv() -> None:
    a = StaticSource("arxiv", [_candidate(arxiv_id="arxiv:1234.5678v2", title="Title A", source="arxiv")])
    b = StaticSource("openalex", [_candidate(arxiv_id="1234.5678", title="Title B", source="openalex")])
    report = FederatedSearch([a, b]).search("gating")
    assert len(report.documents) == 1
    assert report.documents[0].source == "arxiv"


def test_search_normalizes_doi_url_prefix_across_sources() -> None:
    a = StaticSource("arxiv", [_candidate(doi="https://doi.org/10.1/x", source="arxiv")])
    b = StaticSource("crossref", [_candidate(doi="10.1/x", source="crossref")])
    report = FederatedSearch([a, b]).search("q")
    assert len(report.documents) == 1


def test_search_normalizes_arxiv_version_across_sources() -> None:
    a = StaticSource("arxiv", [_candidate(arxiv_id="arxiv:1234.5678v2", source="arxiv")])
    b = StaticSource("semantic_scholar", [_candidate(arxiv_id="arxiv:1234.5678", source="semantic_scholar")])
    report = FederatedSearch([a, b]).search("q")
    assert len(report.documents) == 1


def test_search_partial_failure_does_not_abort_other_sources() -> None:
    # One success, one failure, one more success
    s1 = StaticSource("arxiv", [_candidate(title="Paper A", source="arxiv")])
    f = FailingSource("pubmed")
    s2 = StaticSource("dblp", [_candidate(title="Paper B", source="dblp")])
    report = FederatedSearch([s1, f, s2]).search("q")
    assert len(report.documents) == 2
    assert len(report.failures) == 1
    assert report.failures[0].source == "pubmed"
    sources = {d.source for d in report.documents}
    assert sources == {"arxiv", "dblp"}


def test_search_single_source_success() -> None:
    s = StaticSource("arxiv", [_candidate(title="Solo", source="arxiv")])
    report = FederatedSearch([s]).search("q")
    assert len(report.documents) == 1
    assert report.documents[0].title == "Solo"
    assert report.failures == []


def test_search_multiple_candidates_from_one_source() -> None:
    cands = [
        _candidate(title="A", source="arxiv", doi="10.1/a"),
        _candidate(title="B", source="arxiv", doi="10.1/b"),
    ]
    s = StaticSource("arxiv", cands)
    report = FederatedSearch([s]).search("q")
    assert len(report.documents) == 2


def test_search_failure_contains_error_info() -> None:
    err = ValueError("boom")
    report = FederatedSearch([FailingSource("core", err)]).search("q")
    assert len(report.failures) == 1
    assert report.failures[0].source == "core"
    # error string should contain message
    assert "boom" in report.failures[0].error.lower() or "boom" in str(report.failures[0].error)


def test_search_deduplicates_title_author_when_no_identifiers() -> None:
    # Both sources return same title+author with no DOI/arxiv -> dedup
    a = StaticSource(
        "arxiv",
        [_candidate(title="Deep Learning", authors=("Alice",), doi=None, arxiv_id=None, source="arxiv")],
    )
    b = StaticSource(
        "openalex",
        [_candidate(title="deep learning.", authors=("Alice",), doi=None, arxiv_id=None, source="openalex")],
    )
    report = FederatedSearch([a, b]).search("q")
    assert len(report.documents) == 1
    assert report.failures == []
