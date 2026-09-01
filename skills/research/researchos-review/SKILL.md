---
name: researchos-review
description: Review, interpret, and validate ResearchOS evidence.
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [ResearchOS, Review, Evidence, Validation]
    category: research
    related_skills: [researchos-protocol]
---

# ResearchOS Review Skill

Review activity for ResearchOS. Produces result reviews, handles challenges, and manages evidence validation.

## When to Use

- After a run is ingested to interpret results relative to baseline and hypothesis.
- When the user challenges, corrects, or refines an interpretation.
- When validating evidence or requesting next experiments through conversation.

## Prerequisites

- Stable `researchos-protocol` already loaded.
- Run artifacts ingested locally under `.researchos/runs/` and `Research DB`; W&B/Hugging Face mirrors are optional.

## How to Run

Injected per turn via `select_research_skill("review", override=None)` → `"researchos-review"`. Turn-scoped addition to the stable protocol.

## Quick Reference

| Output | Contains |
|--------|----------|
| Result Review | What happened, delta vs baseline, supports/weakens/unresolved, confounders, next experiments |
| Validation | Only the user can promote evidence to validated, via flexible confirmation |
| Challenges | Human comments and corrected interpretations written to Research DB, conflicts remain visible |

## Procedure

### 1. Result Review

- After ingestion, Hermes explains what happened and how it differs from the baseline, whether it supports/weakens/does not resolve the hypothesis, confounders and missing controls, uncertainty, and recommended next experiments or analysis.
- Hermes recommends validation protocols, caveats, and confidence; only the user can promote to validated via conversational confirmation.

### 2. Evidence and Challenges

- Human comments, challenges, corrected interpretations, and requested experiments are written to the Research DB.
- Conflicts between papers, experiments, or interpretations remain visible and are not silently collapsed.
- Paper claims, tables, and figures map to validated evidence, experiment IDs, commits, configs, datasets, and artifacts; only valid-status runs with traceable results are used.

### 3. Conversational Flow

- Reviews preserve human steering: Hermes proposes, the user understands, challenges, and steers, the DB remembers.
- Follow the approval protocol: summarize proposal, ask for confirmation, interpret reply flexibly, re-summarize if ambiguous, commit only after confirmation.

## Pitfalls

- Do not auto-validate evidence; wait for explicit user promotion.
- Do not collapse conflicting interpretations; keep them visible.
- Do not generate paper material from non-validated or non-traceable results.
- Do not write canonical state from the Inspector/cards directly; all mutations flow through primary Hermes decisions.

## Verification

- Result Review references traceable experiment IDs, commits, configs, and artifacts.
- Challenge from user is preserved in the event log and remains queryable.
- Paper material only uses validated evidence with full provenance.
