"""Literature models — Plan06 Task1.

DocumentCandidate, CanonicalDocument, ReadDepth, SearchReport, SearchFailure.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ReadDepth(str, Enum):
    """Distinct read-depth levels for provenance.

    Spec: snippets, abstracts, and full text are distinct values.
    """

    SNIPPET = "snippet"
    ABSTRACT = "abstract"
    FULL_TEXT = "full_text"


@dataclass(frozen=True, slots=True)
class DocumentCandidate:
    """Candidate document returned by a literature source.

    Attributes:
        title: document title
        authors: tuple of author names
        doi: DOI string or None
        arxiv_id: arXiv ID string or None
        source: source name (e.g., "arxiv", "crossref")
        read_depth: provenance read depth
    """

    title: str
    authors: tuple[str, ...]
    doi: str | None = None
    arxiv_id: str | None = None
    source: str = ""
    read_depth: ReadDepth = ReadDepth.ABSTRACT

    def __post_init__(self) -> None:
        # Normalize authors to tuple for immutability
        if not isinstance(self.authors, tuple):
            object.__setattr__(self, "authors", tuple(self.authors))  # type: ignore[arg-type]
        # Ensure title and source are strings
        if not isinstance(self.title, str):
            raise ValueError("title must be str")
        if not isinstance(self.source, str):
            raise ValueError("source must be str")
        if self.doi is not None and not isinstance(self.doi, str):
            raise ValueError("doi must be str or None")
        if self.arxiv_id is not None and not isinstance(self.arxiv_id, str):
            raise ValueError("arxiv_id must be str or None")
        if not isinstance(self.read_depth, ReadDepth):
            # Allow string coercion for convenience? But require ReadDepth per spec
            # If a plain string is passed, try to coerce
            if isinstance(self.read_depth, str):
                try:
                    coerced = ReadDepth(self.read_depth)
                    object.__setattr__(self, "read_depth", coerced)
                except ValueError:
                    raise ValueError(f"read_depth must be ReadDepth, got {self.read_depth!r}")
            else:
                raise ValueError("read_depth must be ReadDepth")


@dataclass(frozen=True, slots=True)
class CanonicalDocument:
    """Canonical deduplicated document.

    Preserves first-occurrence values for determinism.
    """

    title: str
    authors: tuple[str, ...]
    doi: str | None = None
    arxiv_id: str | None = None
    source: str = ""
    read_depth: ReadDepth = ReadDepth.ABSTRACT

    def __post_init__(self) -> None:
        if not isinstance(self.authors, tuple):
            object.__setattr__(self, "authors", tuple(self.authors))  # type: ignore[arg-type]
        if not isinstance(self.title, str):
            raise ValueError("title must be str")
        if not isinstance(self.source, str):
            raise ValueError("source must be str")
        if self.doi is not None and not isinstance(self.doi, str):
            raise ValueError("doi must be str or None")
        if self.arxiv_id is not None and not isinstance(self.arxiv_id, str):
            raise ValueError("arxiv_id must be str or None")
        if not isinstance(self.read_depth, ReadDepth):
            if isinstance(self.read_depth, str):
                try:
                    coerced = ReadDepth(self.read_depth)
                    object.__setattr__(self, "read_depth", coerced)
                except ValueError:
                    raise ValueError(f"read_depth must be ReadDepth, got {self.read_depth!r}")
            else:
                raise ValueError("read_depth must be ReadDepth")


@dataclass(frozen=True, slots=True)
class SearchFailure:
    """Source-specific failure captured during federated search."""

    source: str
    error: str
    exception: BaseException | None = None


@dataclass(frozen=True, slots=True)
class SearchReport:
    """Result of federated search: deduplicated documents + per-source failures."""

    documents: list[CanonicalDocument]
    failures: list[SearchFailure]

    def __post_init__(self) -> None:
        # Ensure lists are list type (defensive copy not needed for frozen but keep mutable list)
        if not isinstance(self.documents, list):
            raise ValueError("documents must be list")
        if not isinstance(self.failures, list):
            raise ValueError("failures must be list")
