"""ResearchOS literature package — federated search and deduplication."""

from researchos.literature.dedup import deduplicate
from researchos.literature.models import (
    CanonicalDocument,
    DocumentCandidate,
    ReadDepth,
    SearchFailure,
    SearchReport,
)
from researchos.literature.search import FederatedSearch, LiteratureSource

__all__ = [
    "CanonicalDocument",
    "DocumentCandidate",
    "FederatedSearch",
    "LiteratureSource",
    "ReadDepth",
    "SearchFailure",
    "SearchReport",
    "deduplicate",
]
