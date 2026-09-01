# ResearchOS 03: Git and Environment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every hypothesis an isolated worktree and make every experiment reproducible through Git, config, dataset, and environment fingerprints.

**Architecture:** Git operations are wrapped in a narrow manager that never stages user changes. Environment resolution detects existing project conventions before producing a canonical immutable fingerprint. A launch identity combines these values and drives duplicate-run reuse in the execution plans.

**Tech Stack:** Python, Git CLI, `subprocess`, SHA-256, pytest.

**Spec:** `docs/superpowers/specs/2026-09-01-researchos-hermes-design.md`

## Global Constraints

- One branch and one worktree exist per hypothesis.
- Hermes commits only in the hypothesis worktree and never includes pre-existing user changes.
- Detect `uv`, Poetry, Conda, pip, and Docker; capture material environment differences.
- Run identity freezes commit, manifest, config, dataset, seed, runner, and environment.
- Identical completed runs are reused rather than submitted again.

---

## File structure

| Path | Responsibility |
| --- | --- |
| `researchos/git/worktrees.py` | Safe Git command wrapper and hypothesis worktree lifecycle. |
| `researchos/environment/detect.py` | Environment-manager and lockfile detection. |
| `researchos/environment/fingerprint.py` | Canonical environment snapshot and equivalence report. |
| `researchos/experiments/identity.py` | Immutable run-input and duplicate key. |

### Task 1: Create safe hypothesis worktrees and isolated commits

**Files:**
- Create: `researchos/git/__init__.py`
- Create: `researchos/git/worktrees.py`
- Test: `tests/researchos/git/test_worktrees.py`

**Interfaces:**
- Produces `HypothesisWorktreeManager(repo_root: Path)`.
- Produces `create(hypothesis_id: str, base_ref: str) -> HypothesisWorktree` and `commit(worktree: HypothesisWorktree, paths: Sequence[Path], message: str) -> str`.
- `HypothesisWorktree` exposes `branch`, `path`, and `base_commit`.

- [ ] **Step 1: Write failing isolation tests**

```python
def test_commit_rejects_unowned_dirty_file(repo: Path) -> None:
    manager = HypothesisWorktreeManager(repo)
    worktree = manager.create("h-01", "HEAD")
    (worktree.path / "agent_change.py").write_text("x = 1")
    (worktree.path / "user_change.py").write_text("x = 2")
    with pytest.raises(UnsafeCommitError, match="user_change.py"):
        manager.commit(worktree, [worktree.path / "agent_change.py"], "researchos: h-01")
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `uv run pytest tests/researchos/git/test_worktrees.py -q`

Expected: FAIL because `HypothesisWorktreeManager` does not exist.

- [ ] **Step 3: Implement worktree and commit ownership checks**

Store worktrees under `.researchos/worktrees/<hypothesis-id>`, branches under `researchos/<hypothesis-id>`. Before commit, use `git status --porcelain`; reject any changed path not in the explicit allowed-path set. Use `git add -- <allowed paths>` and `git commit -m <message>`, then return `git rev-parse HEAD`.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/git/test_worktrees.py -q`

Expected: PASS, including repeat-create idempotency and base-ref recording.

- [ ] **Step 5: Commit**

```bash
git add researchos/git tests/researchos/git/test_worktrees.py
git commit -m "feat(researchos): isolate hypothesis worktrees"
```

### Task 2: Detect and fingerprint project environments

**Files:**
- Create: `researchos/environment/__init__.py`
- Create: `researchos/environment/detect.py`
- Create: `researchos/environment/fingerprint.py`
- Test: `tests/researchos/environment/test_detect.py`
- Test: `tests/researchos/environment/test_fingerprint.py`

**Interfaces:**
- Produces `detect_environment(repo_root: Path) -> EnvironmentSource`.
- Produces `freeze_environment(source: EnvironmentSource, command_runner: CommandRunner) -> EnvironmentFingerprint`.
- Produces `compare_environments(local: EnvironmentFingerprint, remote: EnvironmentFingerprint) -> list[EnvironmentDifference]`.

- [ ] **Step 1: Write failing precedence and difference tests**

```python
def test_uv_lockfile_wins_over_requirements(tmp_path: Path) -> None:
    (tmp_path / "uv.lock").write_text("version = 1")
    (tmp_path / "requirements.txt").write_text("numpy==2.0")
    assert detect_environment(tmp_path).manager == "uv"

def test_compare_reports_cuda_difference() -> None:
    assert [d.field for d in compare_environments(local_cuda_12, remote_cuda_11)] == ["cuda"]
```

- [ ] **Step 2: Run the tests to verify failure**

Run: `uv run pytest tests/researchos/environment -q`

Expected: FAIL because the environment modules do not exist.

- [ ] **Step 3: Implement deterministic resolution**

Use precedence `Dockerfile`, `uv.lock`, `poetry.lock`, `environment.yml`, `requirements*.txt`, then `pip`. Fingerprints include manager, interpreter, lockfile SHA-256 values, package listing, OS, architecture, CUDA/runtime values when available, and declared system packages. Serialize sorted JSON before hashing.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/environment -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/environment tests/researchos/environment
git commit -m "feat(researchos): freeze project environments"
```

### Task 3: Define immutable launch identity

**Files:**
- Create: `researchos/experiments/__init__.py`
- Create: `researchos/experiments/identity.py`
- Test: `tests/researchos/experiments/test_identity.py`

**Interfaces:**
- Produces `RunInputs(commit: str, manifest_hash: str, config: Mapping[str, object], dataset_id: str, seed: int, runner: str, environment_hash: str)`.
- Produces `RunInputs.identity() -> str` and `same_execution(other: RunInputs) -> bool`.

- [ ] **Step 1: Write a failing normalization test**

```python
def test_identity_is_stable_for_config_key_order() -> None:
    assert RunInputs(**INPUTS, config={"lr": 1e-3, "batch": 8}).identity() == RunInputs(**INPUTS, config={"batch": 8, "lr": 1e-3}).identity()
```

- [ ] **Step 2: Run the test to verify failure**

Run: `uv run pytest tests/researchos/experiments/test_identity.py -q`

Expected: FAIL because `RunInputs` does not exist.

- [ ] **Step 3: Implement canonical identity**

Canonicalize config to sorted JSON, include every `RunInputs` field in the JSON envelope, and SHA-256 it. Reject missing commit, manifest hash, dataset ID, runner, or environment hash.

- [ ] **Step 4: Run test**

Run: `uv run pytest tests/researchos/experiments/test_identity.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/experiments tests/researchos/experiments/test_identity.py
git commit -m "feat(researchos): identify reproducible runs"
```
