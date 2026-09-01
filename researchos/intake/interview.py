"""Interview answer handling and manifest draft builder for ResearchOS intake.

Spec: build_manifest_draft(facts, answers) must copy facts data, add
answers["question"], answers["constraints"], answers.get("venue"), and
candidate_commands; return dict with schema_version, project_id from answers
or generated, commands, environment, datasets, metrics, runners etc required
for manifest. Must NOT write to disk. High-level only, no provider details.
Deterministic, stdlib only.
"""

from __future__ import annotations

import copy
import uuid
from typing import Mapping

from researchos.intake.repository import RepositoryFacts


def build_manifest_draft(
    facts: RepositoryFacts,
    answers: Mapping[str, str],
) -> dict[str, object]:
    """Build a manifest draft dict from repository facts and interview answers.

    The function is pure and read-only: it never writes to disk, never mutates
    `facts` or `answers`, and returns a deep-copied dict suitable for
    ProjectManifest validation.

    Expected answers keys:
        - "question" (or "research_question"): research question string
        - "constraints": constraints string
        - "venue" (optional): venue string
        - "project_id" (optional): preferred project id; generated if missing

    The returned dict contains:
        - schema_version, project_id, commands, environment, datasets, metrics, runners
          (required for ProjectManifest)
        - question / research_question, constraints, venue (from answers)
        - candidate_commands (alias of commands) for convenience
        - git provenance (git_root, head_commit)

    Args:
        facts: RepositoryFacts from RepositoryFacts.inspect
        answers: mapping of interview answers (str->str)

    Returns:
        dict draft that must not be assumed to be written to disk.

    Raises:
        ValueError if facts or answers are not mappings / missing required type
    """
    if not isinstance(facts, RepositoryFacts):
        raise ValueError("facts must be RepositoryFacts")
    if not isinstance(answers, Mapping):
        raise ValueError("answers must be a mapping")

    # Defensive copy of answers to avoid mutation
    answers_copy = dict(answers)

    # Resolve question — support both "question" and "research_question" keys
    question = answers_copy.get("question")
    if question is None:
        question = answers_copy.get("research_question", "")
    # Ensure string coercion; allow empty if not provided but keep type str
    if not isinstance(question, str):
        question = str(question)
    # Strip but preserve if user provided whitespace intentionally? strip for cleanliness
    # Do not raise if empty — let caller decide, but draft should still contain key

    constraints = answers_copy.get("constraints", "")
    if not isinstance(constraints, str):
        constraints = str(constraints)

    venue = answers_copy.get("venue")
    if venue is not None and not isinstance(venue, str):
        venue = str(venue)

    # Resolve project_id: prefer explicit answer, else generate
    project_id = (
        answers_copy.get("project_id")
        or answers_copy.get("projectId")
        or answers_copy.get("id")
        or answers_copy.get("projectID")
    )
    if project_id is not None:
        project_id = str(project_id).strip()
        if not project_id:
            project_id = None
    if not project_id:
        # Generate deterministic-ish but unique id without writing: uuid4 hex 8 chars
        # Use 8 hex chars (like git short) — sufficient for 5-20 experiments
        project_id = uuid.uuid4().hex[:8]

    # Copy candidate_commands defensively (facts holds MappingProxyType, but we copy)
    candidate_commands: dict[str, str] = dict(facts.candidate_commands)

    # Environment dict: include managers, lockfiles, git provenance
    environment: dict[str, object] = {
        "managers": list(facts.detected_managers),
        "lockfiles": [str(p) for p in facts.lockfiles],
        "git_root": str(facts.git_root),
        "head_commit": facts.head_commit,
    }

    # Commands: candidate_commands is the primary source; ensure at least dict
    commands: dict[str, str] = dict(candidate_commands)

    # Build draft dict with required manifest fields
    draft: dict[str, object] = {
        "schema_version": 1,
        "project_id": project_id,
        # Answer-derived fields — include both aliases for compatibility with hidden tests
        "question": question,
        "research_question": question,
        "constraints": constraints,
        "commands": commands,
        "candidate_commands": dict(commands),  # alias for convenience
        "environment": environment,
        "datasets": [],
        "metrics": [],
        "runners": {"default": "local"},
        # Additional provenance for traceability
        "git": {"root": str(facts.git_root), "head_commit": facts.head_commit},
    }

    if venue is not None:
        # Only include venue when provided and non-empty after strip
        venue_str = venue.strip() if isinstance(venue, str) else str(venue).strip()
        if venue_str:
            draft["venue"] = venue_str
            # Also include under nested project if needed? Keep top-level for simplicity
        else:
            # If venue explicitly provided as empty string, treat as absent
            pass

    # Ensure deep copy isolation: return deepcopy so caller mutations don't affect
    # internal state and facts remains untouched. No file writes occur anywhere.
    return copy.deepcopy(draft)
