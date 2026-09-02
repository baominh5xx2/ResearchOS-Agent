---
name: researchos-protocol
description: Stable protocol for canonical ResearchOS primary sessions.
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [ResearchOS, Protocol, Canonical, Evidence]
    category: research
    related_skills: [researchos-literature, researchos-experiments, researchos-review]
---

# ResearchOS Protocol Skill

Stable protocol for every primary ResearchOS session. This skill is the cached prefix for the primary chat and never changes per activity; activity skills are injected per turn as turn-scoped instruction.

## When to Use

- Every primary research session must load this protocol first.
- Use when creating, resuming, or continuing a canonical ResearchOS project chat.
- Do not replace this skill when switching activity; keep it stable and add the activity skill per turn.

## Prerequisites

- A project bound to exactly one local Git repository at `<repo>/.researchos/`.
- `ResearchRepository` at `.researchos/research.db` is the only canonical state.
- No extra tooling required; Hermes tools handle canonical writes.

## How to Run

This skill is injected as the stable system prompt for the primary session via `primary_session_protocol(session_id)`. Per-turn activity selection via `select_research_skill(activity, override)` adds the activity skill without rebuilding the cached prefix.

```python
from agent.skill_commands import primary_session_protocol, select_research_skill
stable = primary_session_protocol("primary-1")  # -> "researchos-protocol"
turn_skill = select_research_skill("experiment", override=None)  # -> "researchos-experiments"
```

## Quick Reference

| Concept | Rule |
|---------|------|
| Canonical writer | Only the primary Hermes session may write canonical Research DB state. |
| Side workers | Subagents and side chats propose only; primary validates and commits. |
| Confirmation | Material mutations require explicit natural-language confirmation. |
| Provenance | Every event records actor, causation, correlation, and evidence refs. |
| Inspector/cards | Read-only projections; never write the Research DB directly. |

## Procedure

### 1. Canonical Writes

- Primary-Hermes canonical writes are the only path to mutate `Research DB`. Workers and side chats cannot write canonical events; they return proposals that the primary validates.
- Every write appends an event to the append-only log and updates projections deterministically. Schema migrations are explicit and tested against DB copies.

### 2. Evidence Provenance

- Every decision, run, commit, config, and evidence record carries provenance: source channel, actor identity, timestamp, previous and resulting state refs, and commit/config/dataset fingerprints.
- Metadata, snippet, abstract, and full text are distinct read-depth levels; never represent a snippet as full-paper evidence.

### 3. Natural-Language Confirmation

- For material decisions Hermes summarizes the action, rationale, code/config changes, runner, cost, and evidence, then asks for explicit confirmation in natural language.
- The next user reply is interpreted flexibly (corrections/conditions allowed). If scope is ambiguous or changed, Hermes re-summarizes before committing. No slash command or exact phrase is required. Decision is committed only after confirmation.

### 4. Side-Worker Limits

- Subagents perform bounded work (literature retrieval, code review, failure analysis) and cannot write canonical state.
- Workers are isolated per turn; their output is validated by the primary before any canonical write.
- Per-project/per-provider concurrency limits apply; budgets are soft warnings, not hard blocks.

### 5. Cache Stability

- The protocol prefix is stable for the life of the conversation to preserve prompt caching.
- Activity skills are injected as turn-scoped instruction; they do not rebuild the system prompt or invalidate the cached prefix.

## Pitfalls

- Do not let CopilotKit, A2UI components, side chats, mirrors, or subagents mutate canonical state directly — all go through the primary.
- Do not collapse conflicts between papers, experiments, or interpretations silently; keep them visible.
- Do not require a specific command for validation; accept flexible conversational confirmation.
- Do not rebuild the stable prompt per turn — use per-turn injection.

## Verification

- `primary_session_protocol("primary-1") == "researchos-protocol"` for any session id.
- `select_research_skill("experiment", None) == "researchos-experiments"` while protocol stays `"researchos-protocol"`.
- `ResearchRepository` remains the source of truth after restart; chat history and mirrors are non-canonical.
