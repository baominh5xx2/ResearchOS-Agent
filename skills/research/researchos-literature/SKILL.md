---
name: researchos-literature
description: Literature search, synthesis, and provenance for ResearchOS.
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [ResearchOS, Literature, Search, Provenance]
    category: research
    related_skills: [researchos-protocol, arxiv]
---

# ResearchOS Literature Skill

Literature activity for ResearchOS. Handles federated search, deduplication, retrieval, and claim linking for the current project turn.

## When to Use

- When the user asks to search, review, or synthesize literature for the ResearchOS project.
- When federated search across multiple legitimate sources is needed.
- When tracing a finding to its source and read depth is required.

## Prerequisites

- Stable `researchos-protocol` already loaded for the primary session.
- Project context available (research question, constraints) from the Research DB projection.

## How to Run

Injected per turn via `select_research_skill("literature", override=None)` → `"researchos-literature"`. This skill is turn-scoped and does not replace the stable protocol.

## Quick Reference

| Step | Action |
|------|--------|
| Expand query | Generate variants of the research question |
| Parallel search | Query arXiv, OpenAlex, Semantic Scholar, Crossref, etc. |
| Deduplicate | Prefer DOI, then arXiv ID, then title+author similarity |
| Normalize | Store source, query, access time, version, read depth |
| Rank | Relevance and risk ranking |
| Extract | Evidence extraction and claim linking |

## Procedure

### 1. Federated Search

- Search as many legitimate sources as available in parallel. Source failures degrade independently and do not abort the whole search.
- Use `terminal` or `web_search` tools for queries; keep provider details behind adapters.

### 2. Deduplication and Normalization

- Deduplicate by DOI, then arXiv ID, then normalized title and author similarity.
- Normalize metadata; keep distinct evidence levels: metadata, snippet, abstract, full text. Never represent a snippet as full-paper evidence.

### 3. Provenance

- Each record stores its source, query, access time, version, and read depth.
- Documents use a global content-addressed cache; projects reference by hash. Pin important materials into `.researchos/library/` when licensing permits.

### 4. Access Control

- May use a browser session where the user is legitimately authenticated, but does not bypass paywalls or access controls.
- Respect licensing and size constraints when pinning.

## Pitfalls

- Do not treat snippet evidence as full-paper evidence.
- Do not abort entire search when one source fails.
- Do not bypass paywalls or access controls.
- Do not write canonical state directly; literature findings are proposed for primary validation.

## Verification

- Federated search returns partial results with visible provenance gaps when a source fails.
- Duplicate documents are collapsed; each record carries its provenance.
- Important papers pinned into `.researchos/library/` travel with the repository.
