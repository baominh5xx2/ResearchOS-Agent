# ResearchOS 01: Canonical Project State Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create the project-local, append-only Research DB and committed manifest that remain the canonical state after Hermes restarts.

**Architecture:** Add an isolated `researchos` Python package. SQLite stores append-only events and deterministic projection tables; `.researchos/project.yaml` is a reviewed, committed input whose hash is captured by later experiment events. No chat, provider, or UI state can mutate canonical research state directly.

**Tech Stack:** Python 3.11+, stdlib `sqlite3`, `dataclasses`, PyYAML, pytest, Git.

**Spec:** `docs/superpowers/specs/2026-09-01-researchos-hermes-design.md`

## Global Constraints

- Research DB is `.researchos/research.db` and is the only canonical project state.
- Event history is append-only; projections rebuild deterministically from events.
- `.researchos/project.yaml` and `.researchos/records/` are committed; DB, runs, and artifacts are gitignored.
- Preserve existing uncommitted user changes; never stage files outside this task's explicit paths.
- Python dependencies must remain minimal and exact-pinned where added.

---

## File structure

| Path | Responsibility |
| --- | --- |
| `researchos/domain/events.py` | Immutable event/value types and validation. |
| `researchos/domain/project.py` | Project projection and event reducer. |
| `researchos/db/schema.py` | Schema version, DDL, and migration entrypoint. |
| `researchos/db/repository.py` | Transactional append/query/rebuild API. |
| `researchos/project/layout.py` | Safe `.researchos` layout creation and `.gitignore` entries. |
| `researchos/project/manifest.py` | Typed manifest parsing, canonical serialization, and SHA-256 hash. |
| `tests/researchos/...` | Isolated pytest coverage using temporary repositories. |

### Task 1: Define event types and deterministic project projection

**Files:**
- Create: `researchos/__init__.py`
- Create: `researchos/domain/__init__.py`
- Create: `researchos/domain/events.py`
- Create: `researchos/domain/project.py`
- Test: `tests/researchos/domain/test_project_projection.py`

**Interfaces:**
- Produces `ResearchEvent.create(project_id: str, event_type: str, payload: Mapping[str, object], actor: ActorRef, causation_id: str | None = None) -> ResearchEvent`.
- Produces `reduce_project(events: Sequence[ResearchEvent]) -> ProjectProjection`.
- `ProjectProjection` exposes `project_id`, `status`, `research_question`, `primary_session_id`, and `revision`.

- [ ] **Step 1: Write the failing projection test**

```python
def test_reduce_project_replays_creation_and_question_change() -> None:
    actor = ActorRef(kind="desktop", id="owner")
    events = [
        ResearchEvent.create("p-1", "project.created", {"question": "Does gating help?", "primary_session_id": "s-1"}, actor),
        ResearchEvent.create("p-1", "project.question_set", {"question": "Does gating improve F1?"}, actor),
    ]
    view = reduce_project(events)
    assert (view.project_id, view.research_question, view.revision) == ("p-1", "Does gating improve F1?", 2)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/researchos/domain/test_project_projection.py -q`

Expected: FAIL because `researchos.domain.events` does not exist.

- [ ] **Step 3: Implement immutable event construction and reducers**

```python
@dataclass(frozen=True, slots=True)
class ActorRef:
    kind: str
    id: str

@dataclass(frozen=True, slots=True)
class ResearchEvent:
    event_id: str; project_id: str; event_type: str
    payload: Mapping[str, object]; actor: ActorRef
    occurred_at: datetime; causation_id: str | None = None

    @classmethod
    def create(cls, project_id: str, event_type: str, payload: Mapping[str, object], actor: ActorRef, causation_id: str | None = None) -> "ResearchEvent": ...
```

Reject an event whose project ID, type, actor, or payload is empty. The reducer must reject a first event other than `project.created` and must not mutate event payloads.

- [ ] **Step 4: Run focused tests**

Run: `uv run pytest tests/researchos/domain/test_project_projection.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/__init__.py researchos/domain tests/researchos/domain/test_project_projection.py
git commit -m "feat(researchos): add canonical project events"
```

### Task 2: Add SQLite event store, projections, and rebuild safety

**Files:**
- Create: `researchos/db/__init__.py`
- Create: `researchos/db/schema.py`
- Create: `researchos/db/repository.py`
- Test: `tests/researchos/db/test_repository.py`

**Interfaces:**
- Consumes `ResearchEvent` and `reduce_project` from Task 1.
- Produces `ResearchRepository(path: Path)`, `initialize() -> None`, `append(event: ResearchEvent) -> int`, `events(project_id: str) -> list[ResearchEvent]`, `project_view(project_id: str) -> ProjectProjection`, and `rebuild_projections() -> None`.

- [ ] **Step 1: Write a failing append/rebuild test**

```python
def test_rebuild_restores_projection_from_append_only_events(tmp_path: Path) -> None:
    repo = ResearchRepository(tmp_path / "research.db")
    repo.initialize()
    repo.append(ResearchEvent.create("p-1", "project.created", {"question": "Q", "primary_session_id": "s"}, ACTOR))
    repo.append(ResearchEvent.create("p-1", "project.question_set", {"question": "Q2"}, ACTOR))
    repo.rebuild_projections()
    assert repo.project_view("p-1").research_question == "Q2"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/researchos/db/test_repository.py -q`

Expected: FAIL because `ResearchRepository` does not exist.

- [ ] **Step 3: Implement schema and transactional repository**

Create `research_events(sequence INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL, project_id TEXT NOT NULL, event_type TEXT NOT NULL, payload_json TEXT NOT NULL, actor_kind TEXT NOT NULL, actor_id TEXT NOT NULL, occurred_at TEXT NOT NULL, causation_id TEXT)` and `project_projection(project_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, state_json TEXT NOT NULL)`.

`append()` must use one SQLite transaction: insert the event, load that project's ordered events, reduce them, then replace only that project's projection. `rebuild_projections()` must construct temporary projections and swap them only after all reducers succeed.

- [ ] **Step 4: Run focused tests**

Run: `uv run pytest tests/researchos/db/test_repository.py -q`

Expected: PASS, including duplicate event-ID rejection and projection rebuild coverage.

- [ ] **Step 5: Commit**

```bash
git add researchos/db tests/researchos/db/test_repository.py
git commit -m "feat(researchos): persist append-only project events"
```

### Task 3: Create repository layout and hashed project manifest

**Files:**
- Create: `researchos/project/__init__.py`
- Create: `researchos/project/layout.py`
- Create: `researchos/project/manifest.py`
- Test: `tests/researchos/project/test_layout.py`
- Test: `tests/researchos/project/test_manifest.py`

**Interfaces:**
- Produces `initialize_project_layout(repo_root: Path) -> ResearchPaths`.
- Produces `ProjectManifest.from_dict(data: Mapping[str, object]) -> ProjectManifest`, `to_yaml() -> str`, and `fingerprint() -> str`.
- `ResearchPaths` exposes `manifest`, `database`, `records`, `library`, `runs`, and `artifacts`.

- [ ] **Step 1: Write failing layout and canonical-hash tests**

```python
def test_layout_ignores_runtime_data_but_not_manifest(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    paths = initialize_project_layout(tmp_path)
    ignored = (tmp_path / ".gitignore").read_text()
    assert paths.manifest.name == "project.yaml"
    assert ".researchos/research.db" in ignored
    assert ".researchos/project.yaml" not in ignored

def test_manifest_hash_is_stable_for_mapping_order() -> None:
    assert ProjectManifest.from_dict(A).fingerprint() == ProjectManifest.from_dict(B).fingerprint()
```

- [ ] **Step 2: Run tests to verify failure**

Run: `uv run pytest tests/researchos/project/test_layout.py tests/researchos/project/test_manifest.py -q`

Expected: FAIL because the layout and manifest modules do not exist.

- [ ] **Step 3: Implement safe initialization and manifest validation**

`initialize_project_layout()` must require `repo_root/.git` to exist, create only `.researchos` children, and append exact ignore lines for `research.db`, `runs/`, and `artifacts/` without removing user ignore rules. The manifest must require `schema_version`, `project_id`, `commands`, `environment`, `datasets`, `metrics`, and `runners`; canonical YAML serialization sorts mapping keys before SHA-256 hashing.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/project -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/project tests/researchos/project
git commit -m "feat(researchos): add project manifest and layout"
```
