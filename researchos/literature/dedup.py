"""Deduplication — Plan06 Task1.

Deduplicate candidates by:
1. DOI (normalized, case-insensitive, strip URL prefix)
2. arXiv ID (normalized, case-insensitive, strip prefix and version)
3. normalized title + author overlap (only when DOI/arxiv absent)

Deterministic first-occurrence wins.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from researchos.literature.models import CanonicalDocument, DocumentCandidate


def _normalize_doi(doi: str | None) -> str | None:
    if doi is None:
        return None
    if not isinstance(doi, str):
        return None
    s = doi.strip()
    if not s:
        return None
    s = s.lower()
    # Remove URL prefixes (longest first)
    prefixes = [
        "https://doi.org/",
        "http://doi.org/",
        "https://dx.doi.org/",
        "http://dx.doi.org/",
        "doi.org/",
        "dx.doi.org/",
        "doi:",
    ]
    for p in prefixes:
        if s.startswith(p):
            s = s[len(p) :]
            break
    s = s.strip()
    # Remove trailing slash if present? Keep DOI as is but strip whitespace/punct?
    # Do not strip internal punctuation; DOI is case-insensitive but slash matters
    # Remove any remaining leading slashes/spaces
    s = s.lstrip("/")
    if not s:
        return None
    return s


def _normalize_arxiv(arxiv_id: str | None) -> str | None:
    if arxiv_id is None:
        return None
    if not isinstance(arxiv_id, str):
        return None
    s = arxiv_id.strip()
    if not s:
        return None
    s = s.lower()
    # Handle URL prefixes for arXiv
    arxiv_url_prefixes = [
        "https://arxiv.org/abs/",
        "http://arxiv.org/abs/",
        "https://arxiv.org/pdf/",
        "http://arxiv.org/pdf/",
        "arxiv.org/abs/",
        "arxiv.org/pdf/",
    ]
    for p in arxiv_url_prefixes:
        if s.startswith(p):
            s = s[len(p) :]
            break
    # Handle "arxiv:" prefix
    if s.startswith("arxiv:"):
        s = s[6:].strip()
    # Remove version suffix: v<digits> at end
    # e.g., 1234.5678v2 -> 1234.5678, hep-th/9901001v1 -> hep-th/9901001
    s = re.sub(r"v\d+$", "", s)
    s = s.strip().rstrip("/")
    if not s:
        return None
    return s


def _normalize_title(title: str) -> str:
    if not isinstance(title, str):
        return ""
    # lower, replace punctuation with space, collapse whitespace
    lower = title.lower()
    # Replace any non-word, non-space char with space (keeps alphanum + underscore)
    # Use UNICODE flag to handle unicode letters
    cleaned = re.sub(r"[^\w\s]", " ", lower, flags=re.UNICODE)
    # Collapse whitespace
    collapsed = " ".join(cleaned.split())
    return collapsed


def _normalize_author(author: str) -> str:
    if not isinstance(author, str):
        return ""
    # strip, lower, collapse internal whitespace
    return " ".join(author.strip().lower().split())


def _to_canonical(cand: DocumentCandidate) -> CanonicalDocument:
    return CanonicalDocument(
        title=cand.title,
        authors=tuple(cand.authors),
        doi=cand.doi,
        arxiv_id=cand.arxiv_id,
        source=cand.source,
        read_depth=cand.read_depth,
    )


def deduplicate(candidates: Sequence[DocumentCandidate]) -> list[CanonicalDocument]:
    """Deduplicate candidates deterministically.

    Priority:
    1. DOI (normalized)
    2. arXiv ID (normalized)
    3. normalized title + author overlap (only when both lack DOI and arxiv)

    First occurrence wins. Preserves source and read_depth from first.

    Args:
        candidates: sequence of DocumentCandidate

    Returns:
        list of CanonicalDocument in order of first occurrence.
    """
    seen_doi: set[str] = set()
    seen_arxiv: set[str] = set()
    # For title+author dedup, only among candidates without DOI/arxiv
    seen_title_authors: list[tuple[str, set[str]]] = []
    result: list[CanonicalDocument] = []

    for cand in candidates:
        norm_doi = _normalize_doi(cand.doi)
        norm_arxiv = _normalize_arxiv(cand.arxiv_id)

        if norm_doi is not None:
            # Check DOI duplicate
            if norm_doi in seen_doi:
                continue
            # Also check arxiv duplicate if candidate has arxiv and that arxiv already seen
            # This implements DOI first, arxiv second priority for candidates with both identifiers
            if norm_arxiv is not None and norm_arxiv in seen_arxiv:
                continue
            seen_doi.add(norm_doi)
            if norm_arxiv is not None:
                seen_arxiv.add(norm_arxiv)
            result.append(_to_canonical(cand))
        elif norm_arxiv is not None:
            if norm_arxiv in seen_arxiv:
                continue
            seen_arxiv.add(norm_arxiv)
            result.append(_to_canonical(cand))
        else:
            # No durable identifiers — use title + author overlap
            norm_title = _normalize_title(cand.title)
            # Normalize authors set, ignoring empty strings
            norm_authors: set[str] = set()
            for a in cand.authors:
                na = _normalize_author(a)
                if na:
                    norm_authors.add(na)
            is_dup = False
            for prev_title, prev_authors in seen_title_authors:
                if prev_title != norm_title:
                    continue
                # Titles match; check author overlap
                if not norm_authors and not prev_authors:
                    # both have no authors -> consider duplicate by title alone
                    is_dup = True
                    break
                if not norm_authors or not prev_authors:
                    # one has authors, other doesn't -> no overlap, not duplicate
                    continue
                if norm_authors & prev_authors:
                    is_dup = True
                    break
            if is_dup:
                continue
            seen_title_authors.append((norm_title, norm_authors))
            result.append(_to_canonical(cand))

    return result
