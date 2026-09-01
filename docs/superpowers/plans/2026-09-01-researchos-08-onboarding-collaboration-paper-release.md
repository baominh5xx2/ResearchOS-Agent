# ResearchOS 08: Onboarding, Collaboration, Paper, and Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish the user-facing ResearchOS lifecycle: skippable provider setup, secure credentials, reviewer/channel integration, traceable paper drafting, migration, and end-to-end release acceptance.

**Architecture:** Provider setup is represented as canonical readiness state but credentials remain in the OS credential store. Existing Hermes channel identities authenticate reviewers. The paper service reads only validated evidence and immutable run provenance. Release checks run with fakes by default and real providers only when explicitly opted in.

**Tech Stack:** Python, existing Hermes setup/settings/channel gateway, OS credential-store abstraction, React/TypeScript, pytest, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-09-01-researchos-hermes-design.md`

## Global Constraints

- Each provider is skippable in `hermes setup` and configurable later in Settings.
- Secrets never appear in manifests, Research DB events, Git, persisted logs, or external notifications.
- Reviewer identity reuses existing Slack/Telegram/Discord IDs; no new account service.
- Only validated evidence with traceable completed runs may reach paper generation.
- General Chat and existing Hermes tests must not regress.

---

## File structure

| Path | Responsibility |
| --- | --- |
| `researchos/providers/readiness.py` | Provider states, checks, and repair instructions. |
| `researchos/security/credentials.py` | OS credential-store facade and redaction. |
| `researchos/collaboration/reviewers.py` | Owner/reviewer permissions and channel identity mapping. |
| `researchos/collaboration/notifications.py` | Opt-in background notification policy and delivery intents. |
| `researchos/paper/service.py` | Validated claim/evidence/run export for paper workflows. |
| `apps/desktop/src/app/settings/research-providers.tsx` | Skippable provider setup/settings panel. |
| `apps/desktop/e2e/researchos-acceptance.spec.ts` | End-to-end fake-provider acceptance path. |

### Task 1: Add provider readiness and secure credential boundaries

**Files:**
- Create: `researchos/providers/__init__.py`
- Create: `researchos/providers/readiness.py`
- Create: `researchos/security/__init__.py`
- Create: `researchos/security/credentials.py`
- Test: `tests/researchos/providers/test_readiness.py`
- Test: `tests/researchos/security/test_credentials.py`

**Interfaces:**
- Produces `ProviderState = Literal["not_installed", "needs_auth", "ready", "verification_failed"]`.
- Produces `ProviderReadinessService.check(provider: str) -> ProviderReadiness` and `repair_instruction(provider: str) -> str`.
- Produces `CredentialStore.get(ref: CredentialRef) -> str`, `set(ref: CredentialRef, secret: str) -> None`, and `redact(text: str) -> str`.

- [ ] **Step 1: Write failing readiness/redaction tests**

```python
def test_missing_colab_cli_is_skippable_not_fatal() -> None:
    readiness = ProviderReadinessService(FakeSystem()).check("colab")
    assert readiness.state == "not_installed"
    assert readiness.blocking is False

def test_redaction_removes_registered_secret() -> None:
    store = MemoryCredentialStore()
    store.set(CredentialRef("modal", "default"), "secret-token")
    assert store.redact("failed with secret-token") == "failed with [REDACTED]"
```

- [ ] **Step 2: Run the tests to verify failure**

Run: `uv run pytest tests/researchos/providers/test_readiness.py tests/researchos/security/test_credentials.py -q`

Expected: FAIL because provider/security modules do not exist.

- [ ] **Step 3: Implement state checks and credential facade**

Check Local, Modal, Colab/WSL, W&B, and Hugging Face independently. Define an OS-specific production credential-store adapter and a memory fake for tests. Never return a secret in readiness objects, error strings, events, or RPC responses; redact registered secrets and standard token patterns before persistence.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/providers/test_readiness.py tests/researchos/security/test_credentials.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/providers researchos/security tests/researchos/providers tests/researchos/security
git commit -m "feat(researchos): add secure provider readiness checks"
```

### Task 2: Integrate Settings and reviewer/channel authorization

**Files:**
- Create: `researchos/collaboration/__init__.py`
- Create: `researchos/collaboration/reviewers.py`
- Create: `researchos/collaboration/notifications.py`
- Create: `apps/desktop/src/app/settings/research-providers.tsx`
- Modify: `apps/desktop/src/app/contrib/wiring.tsx` — expose the provider panel through existing Settings composition.
- Test: `tests/researchos/collaboration/test_reviewers.py`
- Test: `apps/desktop/src/app/settings/research-providers.test.tsx`

**Interfaces:**
- Produces `ReviewerPermission = Literal["view", "comment", "challenge", "approve_method", "approve_run", "validate_evidence"]`.
- Produces `ReviewerService.can(actor: ActorRef, project_id: str, permission: ReviewerPermission) -> bool`.
- Produces `NotificationService.enqueue(project_id: str, channel: str, event_type: str) -> NotificationIntent | None`.
- Produces `ResearchProviderSettings({ readiness: ProviderReadiness[]; onRepair(provider: string): void; onSkip(provider: string): void })`.

- [ ] **Step 1: Write failing authorization and Settings tests**

```python
def test_channel_reviewer_can_challenge_but_cannot_approve_run_by_default(service: ReviewerService) -> None:
    reviewer = ActorRef(kind="slack", id="U123")
    assert service.can(reviewer, "p-1", "challenge") is True
    assert service.can(reviewer, "p-1", "approve_run") is False

def test_notifications_require_project_channel_opt_in(service: NotificationService) -> None:
    assert service.enqueue("p-1", "slack", "run.finished") is None
```

```tsx
it('allows skipping a provider and keeps the app usable', async () => {
  render(<ResearchProviderSettings readiness={[colabNotInstalled]} onRepair={vi.fn()} onSkip={onSkip} />)
  await userEvent.click(screen.getByRole('button', { name: /skip colab/i }))
  expect(onSkip).toHaveBeenCalledWith('colab')
})
```

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/researchos/collaboration/test_reviewers.py -q && npm --prefix apps/desktop run test:ui -- research-providers.test.tsx`

Expected: FAIL because reviewer and provider-settings modules do not exist.

- [ ] **Step 3: Implement permissions and Settings surface**

Persist owner/reviewer assignment, permission changes, and per-project/channel notification opt-in as Research DB events. Map channel inbound identities using Hermes gateway IDs. `NotificationService` creates delivery intents for the existing Hermes gateway only; it never navigates or focuses the Desktop UI. Settings must show `Not installed`, `Needs auth`, `Ready`, or `Verification failed`; skip leaves local execution available and repair invokes a backend readiness action without exposing credentials.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/collaboration/test_reviewers.py -q && npm --prefix apps/desktop run test:ui -- research-providers.test.tsx`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/collaboration apps/desktop/src/app/settings/research-providers.tsx apps/desktop/src/app/settings/research-providers.test.tsx apps/desktop/src/app/contrib/wiring.tsx tests/researchos/collaboration
git commit -m "feat(researchos): configure providers and reviewers"
```

### Task 3: Export traceable paper evidence only

**Files:**
- Create: `researchos/paper/__init__.py`
- Create: `researchos/paper/service.py`
- Test: `tests/researchos/paper/test_service.py`

**Interfaces:**
- Produces `PaperLocation(kind: Literal["in_repo", "separate_repo", "existing_path"], path: Path)`.
- Produces `PaperEvidenceService.build_bundle(project_id: str, location: PaperLocation) -> PaperEvidenceBundle`.
- `PaperEvidenceBundle.claims` contains only validated claims with completed run/commit/config/dataset references.

- [ ] **Step 1: Write a failing evidence-filter test**

```python
def test_paper_bundle_excludes_unvalidated_and_untraceable_claims(service: PaperEvidenceService) -> None:
    bundle = service.build_bundle("p-1", PaperLocation("in_repo", Path("paper")))
    assert [claim.id for claim in bundle.claims] == ["validated-traceable"]
```

- [ ] **Step 2: Run test to verify failure**

Run: `uv run pytest tests/researchos/paper/test_service.py -q`

Expected: FAIL because `PaperEvidenceService` does not exist.

- [ ] **Step 3: Implement bundle construction and location validation**

Resolve an in-repo `paper/` directory relative to the Git root, require an explicit existing path or Git repository for other options, and reject any evidence not marked validated or not linked to a completed run with commit, config, dataset, and artifact provenance. Export a small machine-readable bundle and a human-readable citation/provenance table.

- [ ] **Step 4: Run test**

Run: `uv run pytest tests/researchos/paper/test_service.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/paper tests/researchos/paper/test_service.py
git commit -m "feat(researchos): export validated paper evidence"
```

### Task 4: Complete migrations, E2E acceptance, and release checks

**Files:**
- Modify: `researchos/db/schema.py` — document migration sequence and backup-before-migrate behavior.
- Create: `tests/researchos/db/test_migrations.py`
- Create: `apps/desktop/e2e/researchos-acceptance.spec.ts`
- Modify: `apps/desktop/README.md` — add local fake-provider and opt-in live-provider test commands.

**Interfaces:**
- Consumes all prior plan interfaces.
- Produces `migrate_database(path: Path) -> None` and a passing desktop acceptance suite.

- [ ] **Step 1: Write failing migration and acceptance tests**

```python
def test_failed_migration_keeps_original_database(tmp_path: Path) -> None:
    db = seeded_v1_database(tmp_path / "research.db")
    with pytest.raises(MigrationError):
        migrate_database(db, target_version=999)
    assert read_schema_version(db) == 1
```

```ts
test('user can create, approve, run, restart, challenge, and export a research project', async ({ app }) => {
  await app.research.createProject(fakeRepository)
  await app.research.approveManifest()
  await app.research.approveAndRunLocalExperiment()
  await app.restart()
  await app.research.challengeLatestResult('need more seeds')
  await expect(app.research.paperBundle()).resolves.toContain('validated-traceable')
})
```

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/researchos/db/test_migrations.py -q && npm --prefix apps/desktop run test:e2e -- e2e/researchos-acceptance.spec.ts`

Expected: FAIL until migration backup and the end-to-end ResearchOS path exist.

- [ ] **Step 3: Implement backup/migration and deterministic fake-provider harness**

Copy the database to `research.db.bak.<timestamp>` before an on-disk migration and leave the original untouched if validation fails. Add Playwright fixtures that supply fake Local/Modal/Colab results, a fake literature source, and an in-memory credential store. Keep real smoke tests behind `RESEARCHOS_LIVE_MODAL=1` and `RESEARCHOS_LIVE_COLAB=1` environment flags.

- [ ] **Step 4: Run release checks**

Run: `uv run pytest tests/researchos -q && npm --prefix apps/desktop run check:lint && npm --prefix apps/desktop run test:ui && npm --prefix apps/desktop run test:e2e -- e2e/researchos-acceptance.spec.ts`

Expected: PASS; existing General Chat suites remain green.

- [ ] **Step 5: Commit**

```bash
git add researchos/db/schema.py tests/researchos/db/test_migrations.py apps/desktop/e2e/researchos-acceptance.spec.ts apps/desktop/README.md
git commit -m "test(researchos): cover migration and end-to-end workflow"
```
