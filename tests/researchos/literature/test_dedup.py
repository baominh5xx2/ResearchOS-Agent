"""TDD RED phase for Plan06 Task1 — deduplication.

Covers brief verbatim plus additional edges:
- deduplicate prefers DOI over title variation
- deduplicate prefers arxiv over title
- deduplicate title+author overlap when no DOI/arxiv
- normalize DOI case and URL prefix
- normalize arXiv version and prefix
- deterministic first-wins and distinct read_depth
"""

from __future__ import annotations

import pytest

from researchos.literature.dedup import deduplicate
from researchos.literature.models import CanonicalDocument, DocumentCandidate, ReadDepth


def candidate(
    *,
    title: str = "Gated Models",
    authors: tuple[str, ...] = ("Alice", "Bob"),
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


# --- Verbatim snippet from brief ---


def test_deduplicate_prefers_doi_over_title_variation() -> None:
    docs = deduplicate(
        [
            candidate(doi="10.1/x", title="Gated Models"),
            candidate(doi="10.1/X", title="Gated models: revised"),
        ]
    )
    assert len(docs) == 1


# --- Additional edges required by brief ---


def test_deduplicate_prefers_arxiv_over_title() -> None:
    docs = deduplicate(
        [
            candidate(arxiv_id="arxiv:1234.5678", title="Gated Models"),
            candidate(arxiv_id="1234.5678", title="Gated models: revised completely"),
        ]
    )
    assert len(docs) == 1


def test_deduplicate_title_author_overlap() -> None:
    # When no DOI/arxiv, title normalized + author overlap -> dedup
    docs = deduplicate(
        [
            candidate(title="Deep Learning", authors=("Alice Smith", "Bob Jones"), doi=None, arxiv_id=None),
            candidate(title="deep learning.", authors=("Alice Smith", "Carol Dan"), doi=None, arxiv_id=None),
        ]
    )
    assert len(docs) == 1


# --- DOI normalization ---


def test_normalize_doi_case() -> None:
    docs = deduplicate(
        [
            candidate(doi="10.1000/ABC", title="Title A"),
            candidate(doi="10.1000/abc", title="Title B"),
        ]
    )
    assert len(docs) == 1


def test_normalize_doi_url_prefix() -> None:
    docs = deduplicate(
        [
            candidate(doi="https://doi.org/10.1/x", title="Title A"),
            candidate(doi="10.1/x", title="Title B"),
        ]
    )
    assert len(docs) == 1


def test_normalize_doi_url_prefix_case_insensitive() -> None:
    docs = deduplicate(
        [
            candidate(doi="HTTPS://DOI.ORG/10.1/X", title="Title A"),
            candidate(doi="10.1/x", title="Title B"),
        ]
    )
    assert len(docs) == 1


def test_normalize_doi_dx_prefix() -> None:
    docs = deduplicate(
        [
            candidate(doi="https://dx.doi.org/10.1/y", title="Title A"),
            candidate(doi="10.1/Y", title="Title B"),
        ]
    )
    assert len(docs) == 1


def test_normalize_doi_whitespace() -> None:
    docs = deduplicate(
        [
            candidate(doi=" 10.1/x ", title="Title A"),
            candidate(doi="10.1/x", title="Title B"),
        ]
    )
    assert len(docs) == 1


# --- arXiv normalization ---


def test_normalize_arxiv_version() -> None:
    docs = deduplicate(
        [
            candidate(arxiv_id="arxiv:1234.5678v2", title="Title A"),
            candidate(arxiv_id="arxiv:1234.5678v1", title="Title B"),
        ]
    )
    assert len(docs) == 1


def test_normalize_arxiv_version_without_prefix() -> None:
    docs = deduplicate(
        [
            candidate(arxiv_id="1234.5678v2", title="Title A"),
            candidate(arxiv_id="1234.5678", title="Title B"),
        ]
    )
    assert len(docs) == 1


def test_normalize_arxiv_case_and_prefix() -> None:
    docs = deduplicate(
        [
            candidate(arxiv_id="ArXiv:1234.5678", title="Title A"),
            candidate(arxiv_id="arxiv:1234.5678", title="Title B"),
        ]
    )
    assert len(docs) == 1


def test_normalize_arxiv_no_version_match() -> None:
    # Different arxiv IDs should not dedup
    docs = deduplicate(
        [
            candidate(arxiv_id="arxiv:1234.5678", title="Title A"),
            candidate(arxiv_id="arxiv:1234.5679", title="Title A"),
        ]
    )
    assert len(docs) == 2


# --- Title + author overlap edge cases ---


def test_deduplicate_title_author_no_overlap_keeps_both() -> None:
    docs = deduplicate(
        [
            candidate(title="Deep Learning", authors=("Alice",), doi=None, arxiv_id=None),
            candidate(title="Deep Learning", authors=("Bob",), doi=None, arxiv_id=None),
        ]
    )
    assert len(docs) == 2


def test_deduplicate_title_normalized_punctuation() -> None:
    docs = deduplicate(
        [
            candidate(title="Gated   Models!", authors=("Alice",), doi=None, arxiv_id=None),
            candidate(title="gated models", authors=("Alice",), doi=None, arxiv_id=None),
        ]
    )
    assert len(docs) == 1


def test_deduplicate_title_different_not_deduped() -> None:
    docs = deduplicate(
        [
            candidate(title="Deep Learning", authors=("Alice",), doi=None, arxiv_id=None),
            candidate(title="Reinforcement Learning", authors=("Alice",), doi=None, arxiv_id=None),
        ]
    )
    assert len(docs) == 2


def test_deduplicate_title_author_case_insensitive() -> None:
    docs = deduplicate(
        [
            candidate(title="Deep Learning", authors=("Alice Smith",), doi=None, arxiv_id=None),
            candidate(title="deep learning", authors=("alice smith",), doi=None, arxiv_id=None),
        ]
    )
    assert len(docs) == 1


def test_deduplicate_deterministic_first_wins() -> None:
    c1 = candidate(doi="10.1/x", title="First", source="arxiv", read_depth=ReadDepth.FULL_TEXT)
    c2 = candidate(doi="10.1/X", title="Second", source="crossref", read_depth=ReadDepth.SNIPPET)
    docs = deduplicate([c1, c2])
    assert len(docs) == 1
    assert docs[0].title == "First"
    assert docs[0].source == "arxiv"
    assert docs[0].read_depth == ReadDepth.FULL_TEXT


def test_deduplicate_doi_priority_over_arxiv() -> None:
    # DOI match should dedup even if arxiv differs; DOI is first priority
    docs = deduplicate(
        [
            candidate(doi="10.1/x", arxiv_id="arxiv:1111.1111", title="Title A"),
            candidate(doi="10.1/X", arxiv_id="arxiv:2222.2222", title="Title B"),
        ]
    )
    assert len(docs) == 1


def test_deduplicate_arxiv_priority_over_title() -> None:
    # arXiv match should dedup even if title same; title is last priority
    docs = deduplicate(
        [
            candidate(arxiv_id="1234.5678", title="Same Title", authors=("Alice",)),
            candidate(arxiv_id="1234.5678", title="Same Title", authors=("Bob",)),
        ]
    )
    assert len(docs) == 1


def test_deduplicate_empty() -> None:
    assert deduplicate([]) == []


def test_deduplicate_single() -> None:
    docs = deduplicate([candidate(title="Solo")])
    assert len(docs) == 1


def test_deduplicate_three_with_one_duplicate() -> None:
    docs = deduplicate(
        [
            candidate(doi="10.1/a", title="A"),
            candidate(doi="10.1/b", title="B"),
            candidate(doi="10.1/A", title="C"),
        ]
    )
    assert len(docs) == 2


def test_read_depth_distinct_values() -> None:
    # Snippet, abstract, full text must be distinct read-depth values
    assert ReadDepth.SNIPPET != ReadDepth.ABSTRACT
    assert ReadDepth.ABSTRACT != ReadDepth.FULL_TEXT
    assert ReadDepth.SNIPPET != ReadDepth.FULL_TEXT
    # also ensure they are usable in DocumentCandidate
    c_snip = candidate(read_depth=ReadDepth.SNIPPET)
    c_abs = candidate(read_depth=ReadDepth.ABSTRACT)
    c_full = candidate(read_depth=ReadDepth.FULL_TEXT)
    assert c_snip.read_depth != c_abs.read_depth
    assert c_abs.read_depth != c_full.read_depth


def test_deduplicate_preserves_canonical_document_type() -> None:
    docs = deduplicate([candidate(doi="10.1/x")])
    assert isinstance(docs[0], CanonicalDocument)


def test_deduplicate_does_not_cross_tiers_title_vs_doi() -> None:
    # Title+author overlap should NOT dedup a DOI paper against a DOI-less paper
    # per spec: compare title+author only when durable identifiers absent
    docs = deduplicate(
        [
            candidate(title="Deep Learning", authors=("Alice",), doi="10.1/x", arxiv_id=None),
            candidate(title="Deep Learning", authors=("Alice",), doi=None, arxiv_id=None),
        ]
    )
    # They have different identifier presence, so should be considered distinct
    assert len(docs) == 2
