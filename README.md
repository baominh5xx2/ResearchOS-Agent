# ResearchOS Agent

> An AI-native research workspace built as a private hard fork of [Hermes Agent](https://github.com/NousResearch/hermes-agent).

[![Status](https://img.shields.io/badge/status-design%20approved-orange)](docs/superpowers/specs/2026-09-01-researchos-hermes-design.md)
[![Roadmap](https://img.shields.io/badge/roadmap-8%20implementation%20plans-blue)](docs/superpowers/plans/2026-09-01-researchos-plan-index.md)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

ResearchOS turns Hermes into a persistent research harness for machine-learning work:

```text
Idea → Literature → Hypothesis → Experiment → Review → Iterate → Paper
```

Hermes remains the conversational agent and execution runtime. ResearchOS adds canonical research state, reproducible experiment orchestration, federated literature search, evidence tracking, and an AI-native interface inside the existing Hermes Desktop application.

## Project status

ResearchOS is currently in the **approved design and implementation-planning stage**. The architecture and eight implementation plans are committed; the ResearchOS runtime and UI described below are not production-ready yet.

- [Approved design specification](docs/superpowers/specs/2026-09-01-researchos-hermes-design.md)
- [Implementation plan index](docs/superpowers/plans/2026-09-01-researchos-plan-index.md)
- [Upstream Hermes documentation](https://hermes-agent.nousresearch.com/docs/)

## Product principles

- **Chat is the control plane.** Users steer research through a primary Hermes conversation.
- **Research DB is canonical.** Chat history, W&B, Hugging Face, and UI state are views or mirrors—not the source of truth.
- **Experiments are immutable.** Commit, config, dataset identity, seed, runner, and environment are frozen at launch.
- **The human stays in charge.** Hermes proposes and explains; the user confirms material scientific decisions.
- **Local-first, provider-friendly.** Local telemetry and artifacts always work; Modal, Colab, W&B, and Hugging Face are optional integrations.
- **Hermes-native.** ResearchOS extends the existing Hermes backend, Desktop UI, gateway, sessions, channels, and pane system rather than creating a second application.

## Intended experience

ResearchOS adds two workspaces to Hermes Desktop:

### General Chat

The existing Hermes experience for normal conversations and agent work.

### Research

A primary research chat with a live, read-only inspector for:

- Overview
- Literature
- Hypotheses
- Experiments
- Evidence
- Paper

CopilotKit, AG-UI, and A2UI provide streaming research cards such as Literature Search, Hypothesis Proposal, Experiment Plan, Run Status, and Result Review. Cards can send conversational intents back to Hermes, but they cannot mutate canonical state directly.

## Architecture

```text
Hermes Desktop (Electron + React)
├── General Chat
└── Research Workspace
    ├── Primary Hermes chat
    ├── A2UI activity cards
    ├── Live Research Inspector
    └── Existing Hermes detail panes
             │ AG-UI
             ▼
Hermes Python Runtime
├── Research Orchestrator
├── Literature Federation
├── Decision and Approval Engine
├── Experiment Scheduler
├── Git Worktree Manager
├── Local / Modal / Colab runners
└── Research DB and Artifact Store
```

There is one canonical primary Hermes agent per project. Temporary subagents may help with bounded tasks, but only primary Hermes can commit canonical Research DB state.

## Project layout

Every ResearchOS project maps to exactly one local Git repository:

```text
<research-repo>/
├── .researchos/
│   ├── project.yaml          # committed project manifest
│   ├── records/              # committed audit exports
│   ├── library/              # papers pinned into the project
│   ├── research.db           # canonical local DB, gitignored
│   ├── runs/                 # normalized results and logs, gitignored
│   └── artifacts/            # checkpoints and artifacts, gitignored
└── paper/                    # optional paper workspace
```

Each hypothesis receives an isolated Git branch and worktree. Refinements create new commits and experiment attempts; existing run history is never rewritten.

## Planned execution backends

ResearchOS v0.1 targets three working runners:

| Runner | Intended behavior |
| --- | --- |
| Local | Use the detected `uv`, Poetry, Conda, pip, or Docker environment. |
| Modal | Reconstruct the environment from the project manifest and lockfiles, then sync results locally. |
| Google Colab CLI | Run through WSL on Windows with path translation, official auth, status, logs, and artifact download. |

Existing research scripts will not need an immediate rewrite. Runner adapters capture stdout/stderr and normalize output into:

```text
.researchos/runs/<run-id>/
├── result.json
├── stdout.log
├── stderr.log
├── environment.json
└── artifact-manifest.json
```

W&B and Hugging Face are optional mirrors. A failed or skipped mirror does not invalidate a completed local run.

## Planned literature and evidence layer

The literature layer is designed to search multiple sources in parallel, including arXiv, OpenAlex, Semantic Scholar, Crossref, PubMed, DBLP, CORE, DOAJ, Unpaywall, Papers With Code, conference sites, GitHub, the web, and user-supplied papers.

ResearchOS records source provenance and distinguishes metadata, snippets, abstracts, and full text. Claims can be linked back to exact passages, papers, experiments, commits, configs, datasets, and artifacts. Hermes may recommend confidence and caveats, but only the user can validate evidence for paper use.

## Implementation roadmap

Implementation is divided into independently reviewable milestones:

1. Canonical project state and manifest
2. Repository intake and Hermes research tools
3. Git isolation and environment reproducibility
4. Local scheduler and experiment runner
5. Modal, Colab, W&B, and Hugging Face integrations
6. Federated literature and evidence tracking
7. CopilotKit/AG-UI Research Desktop experience
8. Onboarding, collaboration, paper workflow, and release acceptance

See the [implementation plan index](docs/superpowers/plans/2026-09-01-researchos-plan-index.md) for task-level interfaces, tests, and commit checkpoints.

## Development setup

ResearchOS currently uses the Hermes development toolchain.

### Requirements

- Python `>=3.11,<3.14`
- [`uv`](https://docs.astral.sh/uv/)
- Node.js compatible with the versions declared in `package.json`
- npm
- Git

### Install

```bash
git clone https://github.com/baominh5xx2/ResearchOS-Agent.git
cd ResearchOS-Agent
uv sync --extra dev
npm install
```

### Run Hermes Desktop during development

```bash
npm --prefix apps/desktop run dev
```

### Test

```bash
uv run pytest
npm --prefix apps/desktop run typecheck
npm --prefix apps/desktop run test:ui
```

The ResearchOS-specific tests referenced in the implementation plans will be added alongside their corresponding milestones.

## Repository relationship

- `origin`: [baominh5xx2/ResearchOS-Agent](https://github.com/baominh5xx2/ResearchOS-Agent)
- `upstream`: [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent)

ResearchOS preserves the Hermes runtime and UI architecture while adding research-specific modules at explicit boundaries. Upstream changes can be reviewed and merged selectively through the `upstream` remote.

## Attribution

ResearchOS is derived from [Hermes Agent](https://github.com/NousResearch/hermes-agent), created by [Nous Research](https://nousresearch.com). The project retains upstream copyright and license notices. ResearchOS-specific design and implementation work lives in this fork.

## License

Licensed under the [MIT License](LICENSE), consistent with the upstream Hermes Agent repository.
