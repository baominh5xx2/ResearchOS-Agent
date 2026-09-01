# ResearchOS on Hermes: Design Specification

**Status:** Approved for implementation planning

**Date:** 2026-09-01

**Target:** ResearchOS v0.1, implemented as a private hard fork of Hermes Agent

## 1. Summary

ResearchOS is a research harness built directly into Hermes Agent. It helps a user move through an iterative machine-learning research workflow:

```text
Idea → Literature → Method → Experiment → Review → Iterate → Paper
```

ResearchOS is not a separate application and does not introduce a second conversational agent. It preserves the existing Hermes Python runtime, Electron shell, React desktop application, session system, gateway, channels, and pane infrastructure. It adds a research domain layer, reproducible experiment execution, a canonical project database, and an AI-native research interface inside Hermes Desktop.

The primary design principle is:

> Hermes executes and reasons. The human understands, challenges, and steers. The Research DB remembers canonical state.

## 2. Goals

ResearchOS v0.1 must let a user:

1. Select an existing local Git repository and create a research project.
2. Let Hermes inspect the repository and interview the user through chat.
3. Search, read, deduplicate, and trace literature from many sources.
4. Propose hypotheses and experiment plans with explicit rationale and risks.
5. Run reproducible experiments on Local, Modal, and Google Colab CLI.
6. Observe live progress without making a dashboard the primary interface.
7. Review, challenge, refine, or pivot research through conversation.
8. Preserve immutable experiment history across retries and code changes.
9. Resume the project after Hermes restarts without depending on chat history.
10. Generate paper material only from traceable, user-validated evidence.

The expected v0.1 workload is a project containing roughly 5–20 experiments over multiple research iterations.

## 3. Non-goals

ResearchOS v0.1 does not attempt to provide:

- A visible multi-agent swarm.
- A fully autonomous scientist.
- A complex probabilistic belief graph.
- Automatic hyperparameter or architecture optimization as a platform feature.
- Temporal or another distributed workflow engine.
- Broad support for ten or more compute providers.
- A new identity or account service.
- A DVC-like dataset version-control subsystem.
- Automatic conference submission.
- A replacement UI built independently from Hermes Desktop.

## 4. Product and architectural decisions

### 4.1 Hermes-native implementation

ResearchOS is a hard fork of Hermes. The implementation extends existing Hermes systems instead of wrapping Hermes with a separate service or building a parallel frontend.

```text
Hermes Desktop
├── General Chat workspace
└── Research workspace
    ├── Primary Hermes chat
    ├── A2UI activity cards
    ├── Live Research Inspector
    └── Existing detail panes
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

CopilotKit is the UI and agent-protocol layer. It does not replace Hermes reasoning or become a second source of state. An AG-UI adapter translates Hermes runtime events into CopilotKit-compatible events. A2UI renders a fixed catalog of ResearchOS cards using the existing Hermes design system.

### 4.2 One canonical agent

Each project has one fixed primary research chat. Side chats may share project context and the Research DB, but their conclusions are not canonical until the primary Hermes instance validates and records them.

Hermes subagents may perform temporary, bounded work such as parallel literature retrieval, code review, or failure analysis. A subagent cannot write canonical Research DB state. The primary Hermes instance validates worker output and performs the canonical write.

### 4.3 Two workspaces

Hermes Desktop exposes two top-level workspaces:

- **General Chat:** existing Hermes behavior without mandatory research context.
- **Research:** the primary research chat, live cards, Research Inspector, and research detail panes.

The Research interface modifies the current Hermes Desktop UI. It does not create a standalone web application.

## 5. Project model and repository layout

### 5.1 Repository binding

One ResearchOS project is bound to exactly one local Git repository. Project creation begins with the existing native repository picker. Hermes then analyzes the repository, interviews the user through chat, and proposes a project manifest.

### 5.2 Repository layout

```text
<repo>/
├── .researchos/
│   ├── project.yaml          # committed project manifest
│   ├── records/              # committed immutable audit exports
│   ├── library/              # important papers pinned into the project
│   ├── research.db           # canonical local DB, gitignored
│   ├── runs/                 # logs and normalized results, gitignored
│   └── artifacts/            # checkpoints and artifacts, gitignored
└── paper/                    # optional paper location
```

Large generated content remains local or is mirrored to an optional artifact provider. Small immutable audit records may be exported into `.researchos/records/` for Git history and portability.

### 5.3 Project manifest

`.researchos/project.yaml` is generated by Hermes and reviewed through chat before it is committed. It records:

- Project identity, research question, constraints, and optional venue.
- Setup, training, evaluation, and result-extraction commands.
- Detected environment manager and lockfiles.
- Dataset references and fingerprint strategy.
- Metric and artifact declarations.
- Checkpoint and resume-safe contracts.
- Default runner and resource requirements.
- Local, Modal, and Colab provider mappings.
- Paper location when paper workflow is enabled.

All experiment plans reference a hash of the manifest used to create them.

## 6. Canonical state and data model

### 6.1 Source of truth

The project Research DB at `.researchos/research.db` is the only canonical project state. Chat history, Hermes memory, CopilotKit state, W&B, Hugging Face, and provider job state are non-canonical views or mirrors.

### 6.2 Event log and projections

The database uses an append-only event log for decisions and history, plus mutable projection tables for efficient queries and live UI rendering.

Events contain:

- Event ID and schema version.
- Project and entity identity.
- Actor identity and source channel.
- Causation and correlation IDs.
- Timestamp.
- Previous and resulting state references where appropriate.
- Decision, run, commit, config, and evidence provenance.

Projection rebuilds must be deterministic from the event log. Schema migrations are explicit and tested against database copies.

### 6.3 Primary entities

- Project, conversation, owner, and reviewer.
- Literature source, document, passage, finding, and citation.
- Research question, hypothesis, method, and decision.
- Experiment plan, experiment, attempt, run, and failure chain.
- Dataset identity, environment fingerprint, metric, artifact, and checkpoint.
- Claim, evidence, validation, interpretation, and challenge.
- Paper, section, table, figure, and claim mapping.

### 6.4 Flexible workflow state

Idea, literature, hypothesis, experiment, evidence, and paper are recommended stages rather than hard gates. Users may skip, revisit, or run stages concurrently. Hermes warns about missing evidence, controls, or reproducibility but does not force a rigid state machine.

## 7. Git and experiment immutability

### 7.1 Hypothesis isolation

Each hypothesis receives one branch and one Git worktree. Experiments for that hypothesis use specific commits with different configs and seeds. Refinements create new commits; completed or running experiments are never rewritten.

### 7.2 Hermes commits

When Hermes modifies code or configuration for an experiment or retry, it creates an isolated commit in the hypothesis worktree. Commit messages include the hypothesis ID, experiment ID, and associated decision ID.

Hermes must not include unrelated or pre-existing user changes in its commits. If a required edit conflicts with user work, Hermes reports the conflict and asks the user to resolve the ownership boundary.

### 7.3 Immutable run identity

At launch, a run freezes:

- Git commit and dirty-state assertion.
- Project manifest hash.
- Fully resolved config and seed.
- Dataset identity.
- Model and dependency environment fingerprint.
- Runner and provider configuration.

ResearchOS computes a launch identity from code, manifest, config, dataset, seed, and relevant environment inputs. An identical completed run is reused instead of launched again. Reuse is recorded as a new decision referencing the existing result.

## 8. Experiment planning and execution

### 8.1 Experiment plan

Hermes proposes the runner as part of the experiment plan; the user may override it through chat. A plan explains:

- Why the experiment is needed.
- What changes and what remains controlled.
- Commit, config, seed, and dataset revision.
- Metrics and success or rejection criteria.
- Runner, resource estimate, and soft budget warning.
- Expected artifacts and checkpoint behavior.
- Risks, ambiguities, and likely confounders.

After the plan is confirmed, the scheduler launches it automatically.

### 8.2 Scheduler

Hermes owns one scheduler queue with project priority and per-project/per-provider concurrency limits. It avoids unsafe contention for local CPU, RAM, and GPU resources. Users can reprioritize, pause, or stop work through chat and the existing Hermes lifecycle controls.

Budgets are soft: ResearchOS warns and records the warning but does not automatically block a run. Provider quotas, authentication failures, and actual infrastructure limits remain enforceable constraints.

### 8.3 Required runners

ResearchOS v0.1 ships working implementations for:

#### Local

Runs in the detected repository environment or Docker. The job lifecycle follows current Hermes Desktop behavior. Closing the app gracefully stops or marks a local job interrupted; ResearchOS does not add an independent local daemon.

#### Modal

Builds an equivalent environment from the project manifest and lockfiles, launches remote work, streams status, and synchronizes logs and artifacts back to the local project.

#### Google Colab CLI

Uses the official Google Colab CLI. On Windows, ResearchOS runs it through WSL and handles installation checks, path translation, authentication, source transfer, job status, logs, and artifact download.

Modal and Colab jobs continue remotely when Hermes Desktop closes.

### 8.4 Environment detection and equivalence

ResearchOS auto-detects `uv`, Poetry, Conda, pip, and Docker. It freezes Python, packages, lockfiles, OS details, CUDA/runtime details, and material system dependencies.

Modal and Colab reconstruct the closest equivalent environment from the manifest and lockfiles. ResearchOS compares the resolved environment with the source environment and presents material differences before execution. Differences are stored with the run record.

### 8.5 Existing-script adapter

Users are not required to rewrite existing research scripts. A runner adapter captures normal stdout and stderr and normalizes results into:

```text
.researchos/runs/<run-id>/
├── result.json
├── stdout.log
├── stderr.log
├── environment.json
└── artifact-manifest.json
```

`result.json` contains status, metrics, timestamps, runtime, optional cost, artifacts, checkpoints, and provenance. Projects may later adopt a native ResearchOS reporting API without invalidating adapter-based runs.

### 8.6 Recovery and retry

If a run fails, Hermes may diagnose the failure, modify code or configuration in the hypothesis worktree, commit the change, create a derived experiment attempt, and rerun it.

ResearchOS permits at most five automatic attempts in one failure chain. It then stops, summarizes the attempted fixes and root cause, and asks whether to continue.

On app restart, a local job is automatically resumed only if its checkpoint contract explicitly proves that resume is safe. Otherwise Hermes proposes a restart. Remote jobs are reconciled with their provider and ingested when complete.

## 9. Telemetry and artifacts

Local storage is always functional:

- Metrics and logs in `.researchos/runs/`.
- Checkpoints and artifacts in `.researchos/artifacts/`.
- Metadata, hashes, and provenance in the Research DB.

W&B and Hugging Face are optional mirrors. Users can opt into either provider independently. Failed or skipped provider setup never prevents a local run. ResearchOS can synchronize existing local records later without rerunning the experiment.

Typical Hugging Face datasets are identified by repository ID, immutable revision/commit SHA, configuration, and split. Local datasets receive a minimal content or metadata fingerprint. Full dataset version control is outside v0.1.

## 10. Literature federation

### 10.1 Sources

ResearchOS performs federated parallel search across as many legitimate sources as available, including:

- arXiv, OpenAlex, Semantic Scholar, and Crossref.
- PubMed, DBLP, CORE, DOAJ, and Unpaywall.
- Papers With Code and conference sites.
- General web search, GitHub, and Google Scholar through browser access.
- PDFs, BibTeX, DOI, URLs, and other documents supplied by the user.

Source failures degrade independently and do not abort the whole search.

### 10.2 Retrieval and provenance

The pipeline is:

```text
Query expansion
→ parallel source search
→ deduplication
→ metadata normalization
→ retrieval
→ relevance and risk ranking
→ evidence extraction
→ claim linking
```

Deduplication prefers DOI, then arXiv ID, then normalized title and author similarity. Each record stores its source, query, access time, version, and read depth. Metadata, snippet, abstract, and full text are distinct evidence levels. A snippet is never represented as full-paper evidence.

ResearchOS may use a browser session in which the user is legitimately authenticated, but it does not bypass paywalls or access controls.

### 10.3 Cache and project pinning

Documents use a global content-addressed cache. Projects reference cached content by hash. Important materials can be pinned or exported into `.researchos/library/` so they travel with the repository subject to licensing and size constraints.

## 11. Evidence and research review

Hermes produces a Result Review after a run is ingested. It explains:

- What happened and how it differs from the baseline.
- Whether the result supports, weakens, or does not resolve the hypothesis.
- Confounders, missing controls, and uncertainty.
- Recommended next experiments or analysis.

Hermes recommends validation protocols, caveats, and confidence. Only the user can promote evidence to validated. Validation is performed through a flexible conversational confirmation rather than a mandatory command.

Human comments, challenges, corrected interpretations, and requested experiments are written to the Research DB. Conflicts between papers, experiments, or interpretations remain visible and are not silently collapsed.

## 12. Conversational approvals

ResearchOS is chat-only for state mutation. The Research Inspector displays state; it does not directly modify canonical state.

For a material decision, Hermes:

1. Summarizes the proposed action, rationale, code/config changes, runner, cost, and evidence.
2. Asks for explicit confirmation in natural language.
3. Interprets the user's next reply, including corrections or conditions.
4. Re-summarizes if the reply changes scope or is ambiguous.
5. Commits the decision to the Research DB only after confirmation.

This protocol remains flexible. It does not require slash commands or exact phrases. A2UI quick actions send a conversational intent back to Hermes and never bypass confirmation or write directly to the database.

## 13. Desktop experience

### 13.1 Layout

The Research workspace uses the selected AI-native layout:

- Primary chat occupies the main area.
- A read-only Research Inspector remains live on the right.
- Item selection opens details through the existing Hermes pane system.
- The app does not navigate away from or cover the primary chat unnecessarily.

The Inspector contains:

- Overview.
- Literature.
- Hypotheses.
- Experiments.
- Evidence.
- Paper.

Its header shows project status, current activity, runner state, and soft budget warnings.

### 13.2 AG-UI and A2UI

The data flow is:

```text
Hermes Python runtime
→ AG-UI adapter
→ CopilotRuntime
→ CopilotKit React provider
→ A2UI ResearchOS catalog
```

Cards include Project Brief, Literature Search, Hypothesis Proposal, Experiment Plan, Run Status, and Result Review. The catalog is fixed and implemented using Hermes design tokens and components; the agent cannot supply arbitrary frontend code.

An activity card updates live with AG-UI activity snapshot/delta events while work is active. When the activity finishes, the transcript card freezes as an immutable historical snapshot. The Inspector continues to show the latest canonical state. This avoids rewriting chat history and preserves Hermes prompt-cache behavior.

Experiment completion updates badges and the Inspector in the background. It must not steal focus or auto-navigate. The default per-project policy also asks primary Hermes to analyze the result and emit a Result Review; users may configure another conversational policy.

## 14. Onboarding and credentials

Provider setup is integrated into `hermes setup` and Settings. Every provider is independently skippable. A user can enter the app first and configure providers later.

Provider state is represented as:

```text
Not installed → Needs auth → Ready → Verification failed
```

ResearchOS provides repair and retest actions for Local, WSL/Colab, Modal, W&B, and Hugging Face.

Secrets are stored in the operating-system credential store. `.researchos/project.yaml`, logs, the Research DB, and Git history contain credential references only. Colab uses its official OAuth/ADC flow. Credentials are injected into WSL or runner processes only for the lifetime and scope that require them. Persisted and transmitted logs are redacted for known secret patterns.

Existing Hermes permission, tool, and sandbox boundaries remain in force.

## 15. Notifications and collaboration

Projects and channels can independently opt into notifications through Hermes channel support such as Telegram, Slack, or Discord. Notifications reuse the existing gateway and identity model rather than creating a new messaging stack.

Each project has a local desktop owner and may have invited reviewers identified by their existing channel identity, such as Slack user ID, Telegram ID, or Discord ID. Reviewers can view, discuss, and challenge. The owner configures whether each reviewer may approve a method, approve a run, or validate evidence.

External replies enter the same primary-Hermes decision path and event log as desktop replies. Background notifications do not switch the active desktop chat or steal focus.

## 16. Paper workflow

When paper work begins, the user selects one of:

- `paper/` in the research repository.
- A separate paper repository.
- An existing paper path.

The Research DB maps paper claims, tables, and figures to validated evidence, experiment IDs, commits, configs, datasets, and artifacts. Paper generation only uses runs with valid status, complete configuration, and traceable results. Hermes may draft and revise prose, but human review remains part of the workflow.

## 17. Proposed code boundaries

### 17.1 Python domain package

```text
researchos/
├── domain/          # entities, events, policies, projections
├── db/              # SQLite schema, migrations, repositories
├── orchestration/   # primary-Hermes workflow coordination
├── literature/      # source adapters, dedup, cache, provenance
├── experiments/     # plans, attempts, metrics, artifacts
├── runners/         # Local, Modal, Colab/WSL
├── git/             # branches, worktrees, isolated commits
├── environment/     # detection, freeze, equivalence checks
└── integrations/    # W&B, HF, channels
```

The existing Hermes loop receives a small set of high-level research tools. Research-specific workflow logic stays behind these interfaces. The AG-UI adapter integrates adjacent to the current `tui_gateway` and web-server transports.

### 17.2 Desktop package

```text
apps/desktop/src/app/research/
├── research-workspace.tsx
├── research-inspector.tsx
├── project-onboarding.tsx
├── cards/
└── panes/
```

CopilotKit mounts at the existing Desktop composition boundary. ResearchOS reuses current chat, layout, right-pane, theme, nanostore, session, and gateway infrastructure.

## 18. Testing strategy

### 18.1 Unit tests

- Event append, projection rebuild, and schema evolution.
- Experiment identity and duplicate-run prevention.
- Literature normalization and deduplication.
- Environment detection, freezing, and equivalence reporting.
- Retry-chain limits and resume-safe policy.
- Credential redaction.

### 18.2 Integration and contract tests

- A shared runner contract for Local, Modal, and Colab.
- Fake provider implementations for scheduler, recovery, and artifact synchronization.
- Temporary Git repositories for branch/worktree isolation and commit ownership.
- Research DB migration tests against copied databases.
- AG-UI event ordering, activity snapshots/deltas, reconnect, and frozen transcript behavior.

### 18.3 Desktop tests

- React/Vitest tests for cards, Inspector projections, quick actions, and loading/error states.
- Playwright flows for project creation, conversational approval, live execution, result review, and app restart.
- Regression coverage for General Chat, session resume, right panes, onboarding, and existing gateway behavior.

Live Modal and Colab smoke tests run only when the required CI credentials are present. They are not required for a normal local test run.

## 19. Failure handling

ResearchOS treats provider, network, literature-source, and artifact-mirror failures as independently recoverable where possible.

- A failed literature source yields partial results with visible provenance gaps.
- A failed W&B or Hugging Face sync retains the complete local record and can retry later.
- A lost UI connection rehydrates from Research DB projections and provider reconciliation.
- A failed projection can be rebuilt from the event log.
- A corrupt or incompatible DB migration must stop before mutating the original and report recovery steps.
- A duplicate experiment reuses the prior result rather than consuming compute.
- A non-resume-safe interrupted local job requires explicit restart approval.

## 20. Observability and privacy

ResearchOS telemetry is local by default. It records project events, scheduler decisions, runner transitions, adapter errors, and integrity hashes needed for debugging and reproducibility.

External crash or usage reporting is opt-in. Before any external transmission, ResearchOS redacts credentials and avoids sending paper content, datasets, prompts, source code, or experiment artifacts unless the user explicitly includes them.

## 21. Acceptance criteria

ResearchOS v0.1 is successful when an end-to-end test and a real user can:

1. Open Hermes Desktop and select Research without losing General Chat behavior.
2. Choose a Git repository and approve a generated `.researchos/project.yaml` through chat.
3. Search multiple literature sources, pin a paper, and trace a finding to its source and read depth.
4. Approve a hypothesis and create its isolated branch/worktree.
5. Approve an experiment plan and run it through each of Local, Modal, and Colab.
6. Observe a live card and Inspector state, then retain a frozen transcript snapshot.
7. Ingest a normalized result locally even when W&B and Hugging Face are disabled.
8. Detect and reuse an identical completed run.
9. Allow Hermes to perform an isolated, committed retry without changing the previous attempt.
10. Close and reopen Hermes and continue from canonical Research DB state.
11. Challenge an interpretation and preserve that feedback in the event log.
12. Validate evidence and generate a traceable paper draft from verified results.

## 22. Implementation constraints

- Preserve Hermes prompt-cache behavior; do not rebuild the stable system prompt on every research turn.
- Inject specialized research skills per turn while keeping a small stable ResearchOS protocol on the primary session.
- Preserve profile-safe paths and existing gateway/session security boundaries.
- Keep core tools high-level and narrow; provider-specific details stay behind adapters.
- Do not mutate canonical state from CopilotKit, A2UI components, side chats, mirrors, or temporary subagents.
- Do not begin implementation until this design is approved and converted into a separate implementation plan.
