"""ResearchOS intake package — read-only repository inspection and manifest draft."""

from researchos.intake.interview import build_manifest_draft
from researchos.intake.repository import RepositoryFacts

__all__ = ["RepositoryFacts", "build_manifest_draft"]
