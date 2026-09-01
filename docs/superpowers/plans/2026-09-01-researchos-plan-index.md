# ResearchOS Implementation Plan Index

Read the approved [design specification](../specs/2026-09-01-researchos-hermes-design.md) first. Execute these plans in order; each one ends in a separately testable milestone and commit.

1. [01: Canonical project state](2026-09-01-researchos-01-canonical-project-state.md) — SQLite event log, projections, manifest, and repository layout.
2. [02: Research intake and Hermes tools](2026-09-01-researchos-02-intake-and-hermes-tools.md) — repository interview, primary/side chat ownership, high-level tools, and approval protocol.
3. [03: Git isolation and reproducibility](2026-09-01-researchos-03-git-and-environment.md) — hypothesis worktrees, environment detection, lock/fingerprint, and duplicate identities.
4. [04: Local execution core](2026-09-01-researchos-04-local-execution.md) — scheduler, adapter-based Local runner, artifacts, recovery, and retry chains.
5. [05: Remote runners and provider mirrors](2026-09-01-researchos-05-remote-runners-and-mirrors.md) — Modal, Colab CLI via WSL, W&B, and Hugging Face.
6. [06: Literature and evidence](2026-09-01-researchos-06-literature-and-evidence.md) — federated search, document cache, provenance, claims, and validation.
7. [07: Research Desktop experience](2026-09-01-researchos-07-desktop-agui-experience.md) — CopilotKit/AG-UI bridge, A2UI cards, Research workspace, and live inspector.
8. [08: Onboarding, collaboration, paper, and release](2026-09-01-researchos-08-onboarding-collaboration-paper-release.md) — provider setup, credentials, channel reviewers, paper workflow, migration, and end-to-end acceptance.

The plans deliberately defer remote-provider credentials and live compute to opt-in smoke tests. Local fake-provider tests are required in every development environment.
