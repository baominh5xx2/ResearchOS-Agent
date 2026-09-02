---
name: researchos-experiments
description: Experiment planning and execution guidance for ResearchOS.
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [ResearchOS, Experiments, Runs, Reproducibility]
    category: research
    related_skills: [researchos-protocol]
---

# ResearchOS Experiments Skill

Experiment activity for ResearchOS. Covers hypothesis isolation, plan proposal, runner execution, and immutable attempt history.

## When to Use

- When the user wants to propose, approve, or run an experiment for the current hypothesis.
- When configuring runner, config, seed, dataset, or resource estimates.
- When diagnosing a failed run and proposing a retry.

## Prerequisites

- Stable `researchos-protocol` already loaded.
- Project manifest hash, hypothesis branch/worktree, and dataset identity available from the Research DB.

## How to Run

Injected per turn via `select_research_skill("experiment", override=None)` → `"researchos-experiments"`. Turn-scoped; stable protocol remains `"researchos-protocol"`.

## Quick Reference

| Item | Detail |
|------|--------|
| Isolation | One hypothesis → one branch + one Git worktree |
| Plan | Why, what changes/controlled, commit/config/seed/dataset, metrics, runner, risks |
| Launch identity | Code + manifest hash + config + dataset + seed + environment |
| Runners | Local, Modal, Colab CLI |
| Recovery | At most 5 automatic attempts per failure chain |

## Procedure

### 1. Experiment Plan

- Hermes proposes the runner as part of the plan; user may override through chat.
- Explain why the experiment is needed, what changes and what stays controlled, commit/config/seed/dataset revision, metrics and success criteria, runner and soft budget warning, expected artifacts and checkpoint behavior, risks and confounders.
- After confirmation the scheduler launches automatically.

### 2. Immutable Attempts

- At launch freeze git commit, manifest hash, resolved config/seed, dataset identity, environment fingerprint, and runner config.
- Compute launch identity; identical completed runs are reused instead of relaunched. Reuse is recorded as a new decision referencing the existing result.
- When Hermes modifies code for a retry, create an isolated commit in the hypothesis worktree with hypothesis/experiment/decision IDs in the message. Never rewrite completed attempts.

### 3. Execution

- Local runs in the detected environment or Docker; closing the app gracefully stops or marks interrupted.
- Modal builds equivalent environment from manifest/lockfiles, launches remote, streams status, and syncs logs/artifacts.
- Colab CLI via official CLI through WSL on Windows; handles install/auth/transfer/status/artifacts. Remote jobs survive Hermes Desktop close.

### 4. Recovery and Resume

- Diagnose failure, commit fix, create derived attempt, rerun. Stop after 5 automatic attempts and summarize.
- On restart, resume local job only if checkpoint contract proves resume-safe; otherwise propose restart. Reconcile remote jobs with provider.

## Pitfalls

- Do not rewrite completed or running experiments; refinements create new commits.
- Do not include unrelated user changes in Hermes commits; report conflicts.
- Do not block runs on soft budget warnings; provider quotas and auth failures remain enforceable.
- Do not mutate canonical state from side workers; primary validates before write.

## Verification

- Duplicate launch identity reuses prior result without consuming compute.
- Hermes retry creates an isolated commit without touching previous attempts.
- Logs normalized into `.researchos/runs/<run-id>/` with `result.json`, `stdout.log`, `stderr.log`, `environment.json`, `artifact-manifest.json`.
