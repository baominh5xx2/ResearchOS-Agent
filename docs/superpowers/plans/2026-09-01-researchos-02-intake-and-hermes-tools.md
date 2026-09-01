# ResearchOS 02: Intake and Hermes Tools Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a user select a Git repository, create a primary research session, and mutate project state only through high-level Hermes research tools and conversational approval.

**Architecture:** This layer sits between the Hermes agent session and the canonical repository from Plan 01. It owns project/session ownership, drafts a manifest from repository facts and interview answers, and stores material changes as events after an explicit natural-language confirmation.

**Tech Stack:** Python, existing Hermes tool registry and `tui_gateway`, SQLite, pytest.

**Spec:** `docs/superpowers/specs/2026-09-01-researchos-hermes-design.md`

## Global Constraints

- One ResearchOS project maps to exactly one local Git repository.
- A primary research chat is the only canonical writer; side chats and workers propose only.
- Inspector/cards/chat history must never write Research DB directly.
- Confirmation is natural-language based and required before material canonical mutations.
- Keep new agent tools high-level; provider details remain behind later adapters.

---

## File structure

| Path | Responsibility |
| --- | --- |
| `researchos/intake/repository.py` | Read-only Git/repository inspection. |
| `researchos/intake/interview.py` | Interview answers and manifest draft builder. |
| `researchos/orchestration/ownership.py` | Primary/side session write authority. |
| `researchos/orchestration/decisions.py` | Pending decision lifecycle and matching. |
| `researchos/tools.py` | Small public tool facade used by Hermes. |
| `tui_gateway/methods_research.py` | Desktop RPC endpoints for read models and intent submission. |

### Task 1: Implement read-only repository inspection and intake draft

**Files:**
- Create: `researchos/intake/__init__.py`
- Create: `researchos/intake/repository.py`
- Create: `researchos/intake/interview.py`
- Test: `tests/researchos/intake/test_repository.py`
- Test: `tests/researchos/intake/test_interview.py`

**Interfaces:**
- Produces `RepositoryFacts.inspect(repo_root: Path) -> RepositoryFacts` with `git_root`, `head_commit`, `detected_managers`, `lockfiles`, and `candidate_commands`.
- Produces `build_manifest_draft(facts: RepositoryFacts, answers: Mapping[str, str]) -> dict[str, object]`.

- [ ] **Step 1: Write a failing intake test**

```python
def test_inspect_detects_uv_and_never_changes_repository(tmp_path: Path) -> None:
    init_git_repo(tmp_path, {"pyproject.toml": "[project]\\nname='demo'", "uv.lock": "version = 1"})
    before = git_status_porcelain(tmp_path)
    facts = RepositoryFacts.inspect(tmp_path)
    assert "uv" in facts.detected_managers
    assert git_status_porcelain(tmp_path) == before
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/researchos/intake -q`

Expected: FAIL because `researchos.intake` does not exist.

- [ ] **Step 3: Implement inspection and draft construction**

Use read-only Git commands (`git rev-parse --show-toplevel`, `git rev-parse HEAD`, `git status --porcelain`) with `subprocess.run(..., check=True, capture_output=True, text=True)`. Detect `uv.lock`, `poetry.lock`, `environment.yml`, `requirements*.txt`, and `Dockerfile`. `build_manifest_draft()` must include user answers for question, constraints, and optional venue plus discovered command candidates; it must not write a manifest.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/intake -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/intake tests/researchos/intake
git commit -m "feat(researchos): inspect repositories for project intake"
```

### Task 2: Add primary-session ownership and conversational decisions

**Files:**
- Create: `researchos/orchestration/__init__.py`
- Create: `researchos/orchestration/ownership.py`
- Create: `researchos/orchestration/decisions.py`
- Test: `tests/researchos/orchestration/test_ownership.py`
- Test: `tests/researchos/orchestration/test_decisions.py`

**Interfaces:**
- Produces `ProjectSessions(primary_session_id: str, side_session_ids: frozenset[str])` with `can_commit(session_id: str) -> bool`.
- Produces `DecisionService(repository: ResearchRepository)` with `propose(...) -> PendingDecision`, `confirm(decision_id: str, reply: str, actor: ActorRef) -> DecisionOutcome`.
- `DecisionOutcome` is `confirmed`, `needs_clarification`, or `rejected`.

- [ ] **Step 1: Write failing authority and ambiguity tests**

```python
def test_side_chat_cannot_commit_but_primary_can() -> None:
    sessions = ProjectSessions(primary_session_id="primary", side_session_ids=frozenset({"side"}))
    assert sessions.can_commit("primary") is True
    assert sessions.can_commit("side") is False

def test_ambiguous_reply_does_not_append_decision_event(repo: ResearchRepository) -> None:
    pending = DecisionService(repo).propose("p-1", "run.experiment", {"experiment_id": "e-1"}, ACTOR)
    assert DecisionService(repo).confirm(pending.id, "maybe later", ACTOR).status == "needs_clarification"
    assert [e.event_type for e in repo.events("p-1")] == ["project.created", "decision.proposed"]
```

- [ ] **Step 2: Run the tests to verify failure**

Run: `uv run pytest tests/researchos/orchestration -q`

Expected: FAIL because ownership and decision services do not exist.

- [ ] **Step 3: Implement event-backed decisions**

Treat `ok`, `approve`, `run`, and `go ahead` as confirmations only when they match one pending decision in the active primary session. Persist `decision.proposed`, `decision.confirmed`, or `decision.clarification_requested` events. Do not use an LLM parser in this layer; accept a normalized intent passed by the agent and retain original reply text for audit.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/orchestration -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/orchestration tests/researchos/orchestration
git commit -m "feat(researchos): add primary chat decisions"
```

### Task 3: Expose narrow Hermes and gateway interfaces

**Files:**
- Create: `researchos/tools.py`
- Create: `tui_gateway/methods_research.py`
- Modify: `tui_gateway/server.py` — register `methods_research` with the other method modules.
- Test: `tests/researchos/test_tools.py`
- Test: `tests/test_tui_gateway_methods_research.py`

**Interfaces:**
- Produces `ResearchTools.get_project(project_id: str) -> ProjectProjection`, `propose_hypothesis(...) -> PendingDecision`, `confirm_decision(...) -> DecisionOutcome`.
- Produces RPC methods `research.project.get`, `research.intent.submit`, and `research.decision.confirm`.

- [ ] **Step 1: Write a failing facade test**

```python
def test_tools_do_not_expose_raw_sqlite_connection(repo: ResearchRepository) -> None:
    tools = ResearchTools(repo, ProjectSessions("primary", frozenset()))
    assert tools.get_project("p-1").project_id == "p-1"
    assert not hasattr(tools, "connection")
```

- [ ] **Step 2: Run the tests to verify failure**

Run: `uv run pytest tests/researchos/test_tools.py tests/test_tui_gateway_methods_research.py -q`

Expected: FAIL because the facade and RPC module do not exist.

- [ ] **Step 3: Implement facade and RPC registration**

The RPC methods must authenticate through the same session/profile checks as existing `tui_gateway` methods, accept only validated scalar/JSON payloads, and call `ResearchTools` rather than repository internals. `research.intent.submit` returns an intent receipt; only `research.decision.confirm` can produce a confirmed material event.

- [ ] **Step 4: Run targeted and gateway regression tests**

Run: `uv run pytest tests/researchos/test_tools.py tests/test_tui_gateway_methods_research.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/tools.py tui_gateway/methods_research.py tui_gateway/server.py tests/researchos/test_tools.py tests/test_tui_gateway_methods_research.py
git commit -m "feat(researchos): expose high-level project tools"
```

### Task 4: Add stable ResearchOS protocol and activity-specific skills

**Files:**
- Create: `skills/research/researchos-protocol/SKILL.md`
- Create: `skills/research/researchos-literature/SKILL.md`
- Create: `skills/research/researchos-experiments/SKILL.md`
- Create: `skills/research/researchos-review/SKILL.md`
- Modify: `agent/skill_commands.py` — select a ResearchOS skill from activity metadata without rebuilding the stable session prompt.
- Test: `tests/agent/test_researchos_skill_selection.py`

**Interfaces:**
- Produces `select_research_skill(activity: Literal["intake", "literature", "experiment", "review"], override: str | None) -> str`.
- The returned skill name is injected for the current turn; `researchos-protocol` remains fixed for a primary research session.

- [ ] **Step 1: Write a failing selection/cache-safety test**

```python
def test_activity_selects_experiment_skill_without_replacing_protocol() -> None:
    selection = select_research_skill("experiment", override=None)
    assert selection == "researchos-experiments"
    assert primary_session_protocol("primary-1") == "researchos-protocol"
```

- [ ] **Step 2: Run the test to verify failure**

Run: `uv run pytest tests/agent/test_researchos_skill_selection.py -q`

Expected: FAIL because the selector and ResearchOS skills do not exist.

- [ ] **Step 3: Write skills and add per-turn selection**

The stable protocol requires primary-Hermes canonical writes, evidence provenance, natural-language confirmation, and side-worker limits. The literature, experiment, and review skills each describe only their activity. The selector must honor an explicit user override and otherwise map activity to the corresponding skill; it must add a turn-scoped instruction rather than mutate the cached system prompt.

- [ ] **Step 4: Run focused and existing skill tests**

Run: `uv run pytest tests/agent/test_researchos_skill_selection.py tests/agent/test_skill_commands.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add skills/research/researchos-protocol skills/research/researchos-literature skills/research/researchos-experiments skills/research/researchos-review agent/skill_commands.py tests/agent/test_researchos_skill_selection.py
git commit -m "feat(researchos): select research skills per activity"
```
