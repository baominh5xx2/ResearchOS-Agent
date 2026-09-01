# ResearchOS 07: Desktop AG-UI Experience Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Research workspace to the existing Hermes Desktop with primary chat, a live read-only Inspector, AG-UI transport, and safe A2UI activity cards.

**Architecture:** Retain the current Electron shell, React routes, chat view, nanostores, right-pane system, and `tui_gateway`. Add a narrowly scoped Research route and state store. Hermes internal research events are translated to AG-UI activity snapshots/deltas; CopilotKit/A2UI presents only a fixed component catalog and sends quick actions back as conversational intents.

**Tech Stack:** React 19, TypeScript, Vite, nanostores, existing Hermes JSON-RPC WebSocket, CopilotKit v2 AG-UI/A2UI packages, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-09-01-researchos-hermes-design.md`

## Global Constraints

- Modify existing Hermes Desktop; do not create a separate frontend or agent.
- Chat is primary; Inspector is read-only and always live in Research.
- General Chat must retain current behavior and performance.
- A2UI cards use a fixed Hermes-design-system catalog; no arbitrary agent-provided component code.
- Activity cards update while active, then freeze in transcript history; Inspector remains live.

---

## File structure

| Path | Responsibility |
| --- | --- |
| `tui_gateway/research_agui.py` | Translate internal ResearchOS events into ordered AG-UI events. |
| `apps/desktop/electron/research-copilot-runtime.ts` | Loopback-only CopilotRuntime proxy for the Hermes AG-UI endpoint. |
| `apps/desktop/src/api/research.ts` | Typed RPC client for read models and intent submission. |
| `apps/desktop/src/store/research.ts` | Project-scoped live Inspector atom and event reducer. |
| `apps/desktop/src/app/research/research-workspace.tsx` | Route surface combining existing chat with Inspector. |
| `apps/desktop/src/app/research/research-inspector.tsx` | Read-only tabbed Inspector. |
| `apps/desktop/src/app/research/cards.tsx` | Fixed A2UI card catalog and quick-action bridge. |

### Task 1: Define/replay AG-UI Research events through the existing gateway

**Files:**
- Create: `tui_gateway/research_agui.py`
- Modify: `tui_gateway/event_replay.py` — retain Research activity sequence/epoch with existing replay semantics.
- Test: `tests/test_research_agui.py`

**Interfaces:**
- Produces `ResearchAguiPublisher.emit_snapshot(activity_id: str, payload: Mapping[str, object]) -> None`, `emit_delta(activity_id: str, payload: Mapping[str, object]) -> None`, and `emit_complete(activity_id: str) -> None`.
- Emits event names `ACTIVITY_SNAPSHOT`, `ACTIVITY_DELTA`, and `ACTIVITY_COMPLETE` with gateway sequence numbers.

- [ ] **Step 1: Write a failing event-order test**

```python
def test_activity_delta_replays_after_its_snapshot() -> None:
    publisher = publisher_for_test()
    publisher.emit_snapshot("run-1", {"status": "running"})
    publisher.emit_delta("run-1", {"progress": 0.5})
    assert [event["type"] for event in replay_events("session-1", 0)] == ["ACTIVITY_SNAPSHOT", "ACTIVITY_DELTA"]
```

- [ ] **Step 2: Run the test to verify failure**

Run: `uv run pytest tests/test_research_agui.py -q`

Expected: FAIL because the publisher does not exist.

- [ ] **Step 3: Implement event translation and replay registration**

Attach the session ID, project ID, activity ID, immutable run/decision IDs, and monotonically ordered payloads. A delta before a snapshot is rejected. Completion emits the final snapshot reference but never causes a historical card mutation on reconnect.

- [ ] **Step 4: Run test**

Run: `uv run pytest tests/test_research_agui.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tui_gateway/research_agui.py tui_gateway/event_replay.py tests/test_research_agui.py
git commit -m "feat(researchos): stream research activity over ag-ui"
```

### Task 2: Build typed client/store and read-only Inspector

**Files:**
- Create: `apps/desktop/src/api/research.ts`
- Create: `apps/desktop/src/store/research.ts`
- Create: `apps/desktop/src/app/research/research-inspector.tsx`
- Create: `apps/desktop/src/app/research/research-inspector.test.tsx`

**Interfaces:**
- Produces `getResearchProject(projectId: string): Promise<ResearchProjectView>` and `submitResearchIntent(projectId: string, intent: ResearchIntent): Promise<IntentReceipt>`.
- Produces `$researchProject` and `applyResearchEvent(event: ResearchEvent): void`.
- `ResearchInspector` accepts `{ project: ResearchProjectView; onOpenDetail: (kind: DetailKind, id: string) => void }` and has no mutation callback.

- [ ] **Step 1: Write a failing read-only interaction test**

```tsx
it('opens an experiment detail without mutating project state', async () => {
  render(<ResearchInspector project={fixture} onOpenDetail={onOpenDetail} />)
  await userEvent.click(screen.getByRole('button', { name: /e-03/i }))
  expect(onOpenDetail).toHaveBeenCalledWith('experiment', 'e-03')
  expect(submitResearchIntent).not.toHaveBeenCalled()
})
```

- [ ] **Step 2: Run test to verify failure**

Run: `npm --prefix apps/desktop run test:ui -- research-inspector.test.tsx`

Expected: FAIL because the Research Inspector does not exist.

- [ ] **Step 3: Implement store and tabbed Inspector**

Use a project-scoped nanostore keyed by canonical `project_id`. Render Overview, Literature, Hypotheses, Experiments, Evidence, and Paper. Header shows current activity and soft budget warning. Detail clicks call only `onOpenDetail`; all direct state mutations are prohibited by component props and linted imports.

- [ ] **Step 4: Run test and typecheck**

Run: `npm --prefix apps/desktop run test:ui -- research-inspector.test.tsx && npm --prefix apps/desktop run typecheck`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/desktop/src/api/research.ts apps/desktop/src/store/research.ts apps/desktop/src/app/research
git commit -m "feat(desktop): add read-only research inspector"
```

### Task 3: Mount Research workspace and fixed A2UI cards

**Files:**
- Modify: `apps/desktop/package.json` — add exact CopilotKit v2 packages and regenerate lockfile.
- Modify: `package-lock.json` — record workspace dependency resolution.
- Create: `apps/desktop/electron/research-copilot-runtime.ts`
- Modify: `apps/desktop/electron/main.ts` — start/stop the loopback runtime with the Desktop backend lifecycle.
- Modify: `apps/desktop/src/app/contrib/surfaces.tsx` — mount `/research/:projectId` as a lazy full-page route.
- Create: `apps/desktop/src/app/research/research-workspace.tsx`
- Create: `apps/desktop/src/app/research/cards.tsx`
- Test: `apps/desktop/src/app/research/research-workspace.test.tsx`
- Test: `apps/desktop/e2e/research-live-card.spec.ts`

**Interfaces:**
- Consumes typed store and `ResearchAguiPublisher` event schema from Tasks 1–2.
- Produces `startResearchCopilotRuntime(options: { hermesAguiUrl: string; token: string }): Promise<{ url: string; close(): Promise<void> }>` and `ResearchWorkspace({ projectId: string })`.

- [ ] **Step 1: Write failing workspace/card tests**

```tsx
it('turns a quick action into an intent rather than a database mutation', async () => {
  render(<ResearchWorkspace projectId="p-1" />)
  await userEvent.click(screen.getByRole('button', { name: 'Use this direction' }))
  expect(submitResearchIntent).toHaveBeenCalledWith('p-1', expect.objectContaining({ type: 'use_direction' }))
})
```

```ts
test('completed activity remains visible as a frozen transcript snapshot', async ({ app }) => {
  await app.research.emitActivityComplete('run-1')
  await expect(app.getByTestId('research-card-run-1')).toHaveAttribute('data-frozen', 'true')
})
```

- [ ] **Step 2: Run tests to verify failure**

Run: `npm --prefix apps/desktop run test:ui -- research-workspace.test.tsx`

Expected: FAIL because the workspace and catalog do not exist.

- [ ] **Step 3: Implement loopback runtime, route, provider, cards, and freeze behavior**

Use `CopilotRuntime` in an Electron-main loopback server bound to `127.0.0.1` on an ephemeral port. It proxies only the authenticated Hermes AG-UI endpoint and is created/stopped alongside the existing backend lifecycle; it is not a user-visible service or a second agent. Mount CopilotKit at the Research route with that runtime URL and enable A2UI with a fixed theme/catalog. Render Project Brief, Literature Search, Hypothesis Proposal, Experiment Plan, Run Status, and Result Review cards. Route quick actions to `submitResearchIntent`; preserve the final completed card props in transcript state and keep live Inspector updates separate.

- [ ] **Step 4: Run UI tests and focused E2E**

Run: `npm --prefix apps/desktop run test:ui -- research-workspace.test.tsx && npm --prefix apps/desktop run test:e2e -- e2e/research-live-card.spec.ts`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/desktop/package.json package-lock.json apps/desktop/electron/research-copilot-runtime.ts apps/desktop/electron/main.ts apps/desktop/src/app/contrib/surfaces.tsx apps/desktop/src/app/research apps/desktop/e2e/research-live-card.spec.ts
git commit -m "feat(desktop): add research workspace and activity cards"
```
