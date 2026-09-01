# ResearchOS 05: Remote Runners and Mirrors Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add Modal and Google Colab CLI execution plus optional W&B/Hugging Face mirroring while retaining local artifacts as the reliable fallback.

**Architecture:** Both remote runners implement the Local runner contract from Plan 04. Provider clients are injected behind protocols for deterministic tests. Colab runs through WSL on Windows; all source, lockfile, environment-difference, log, and artifact movement is explicit and recorded.

**Tech Stack:** Python, Modal Python SDK extra, Google Colab CLI, WSL, W&B SDK, Hugging Face Hub SDK, pytest fakes.

**Spec:** `docs/superpowers/specs/2026-09-01-researchos-hermes-design.md`

## Global Constraints

- Local execution remains complete when remote providers are unavailable.
- Modal and Colab reconstruct from manifest/lockfile and expose material environment differences.
- Remote jobs continue after Desktop closes; reopen reconciles provider state.
- W&B and Hugging Face are optional mirrors, never canonical state.
- Live-provider tests require opt-in credentials and do not run in normal local CI.

---

## File structure

| Path | Responsibility |
| --- | --- |
| `researchos/runners/modal.py` | Modal runner and injected Modal client protocol. |
| `researchos/runners/colab.py` | Colab CLI runner and transfer/status parsing. |
| `researchos/runners/wsl.py` | Windows-to-WSL command/path/auth boundary. |
| `researchos/integrations/wandb.py` | Optional telemetry mirror. |
| `researchos/integrations/huggingface.py` | Optional checkpoint/artifact mirror. |

### Task 1: Implement Modal runner contract with a fake client

**Files:**
- Create: `researchos/runners/modal.py`
- Test: `tests/researchos/runners/test_modal.py`

**Interfaces:**
- Produces `ModalClient` protocol: `submit(bundle: RemoteBundle) -> str`, `status(job_id: str) -> RemoteStatus`, `download(job_id: str, destination: Path) -> None`.
- Produces `ModalRunner(client: ModalClient)` implementing `ExperimentRunner`.

- [ ] **Step 1: Write a failing fake-client test**

```python
def test_modal_runner_records_remote_job_and_downloads_result(tmp_path: Path) -> None:
    client = FakeModalClient(completed_result=completed_result_json())
    result = ModalRunner(client).submit(make_request(tmp_path), NullObserver()).wait(timeout=1)
    assert result.status == "completed"
    assert client.submitted_bundles[0].environment_manifest_hash == "env-1"
```

- [ ] **Step 2: Run the test to verify failure**

Run: `uv run pytest tests/researchos/runners/test_modal.py -q`

Expected: FAIL because `ModalRunner` does not exist.

- [ ] **Step 3: Implement bundle construction and reconciliation**

Bundle the manifest, resolved config, lockfiles, explicit source archive, and environment fingerprint. Poll through the client protocol, write provider job ID to run metadata, download artifacts into the local run directory, validate `result.json`, and record environment differences before submission.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/runners/test_modal.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/runners/modal.py tests/researchos/runners/test_modal.py
git commit -m "feat(researchos): add modal experiment runner"
```

### Task 2: Implement Colab CLI via WSL boundary

**Files:**
- Create: `researchos/runners/wsl.py`
- Create: `researchos/runners/colab.py`
- Test: `tests/researchos/runners/test_wsl.py`
- Test: `tests/researchos/runners/test_colab.py`

**Interfaces:**
- Produces `WslExecutor.run(argv: Sequence[str], cwd: Path, env: Mapping[str, str]) -> CompletedCommand`.
- Produces `ColabCliClient` protocol: `run(bundle: RemoteBundle) -> str`, `status(run_id: str) -> RemoteStatus`, `logs(run_id: str) -> str`, `download(run_id: str, destination: Path) -> None`.
- Produces `ColabRunner(client: ColabCliClient, wsl: WslExecutor)`.

- [ ] **Step 1: Write failing path translation and runner tests**

```python
def test_windows_path_maps_to_wsl_mount() -> None:
    assert WslExecutor.to_wsl_path(Path("C:/work/repo")) == "/mnt/c/work/repo"

def test_colab_runner_downloads_remote_result(tmp_path: Path) -> None:
    result = ColabRunner(FakeColabClient.completed(), FakeWsl()).submit(make_request(tmp_path), NullObserver()).wait(timeout=1)
    assert result.status == "completed"
```

- [ ] **Step 2: Run the tests to verify failure**

Run: `uv run pytest tests/researchos/runners/test_wsl.py tests/researchos/runners/test_colab.py -q`

Expected: FAIL because WSL/Colab modules do not exist.

- [ ] **Step 3: Implement WSL safety and Colab lifecycle**

Reject UNC and non-absolute paths, invoke `wsl.exe --` with an argument list rather than shell interpolation, and use temporary credential environment variables only. `ColabRunner` must check CLI readiness, upload the same bundle contract as Modal, persist run IDs, reconcile status after restart, capture logs, and download artifacts locally.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/runners/test_wsl.py tests/researchos/runners/test_colab.py -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/runners/wsl.py researchos/runners/colab.py tests/researchos/runners
git commit -m "feat(researchos): add colab cli runner through wsl"
```

### Task 3: Add optional W&B and Hugging Face mirrors

**Files:**
- Create: `researchos/integrations/__init__.py`
- Create: `researchos/integrations/wandb.py`
- Create: `researchos/integrations/huggingface.py`
- Test: `tests/researchos/integrations/test_wandb.py`
- Test: `tests/researchos/integrations/test_huggingface.py`

**Interfaces:**
- Produces `TelemetryMirror.sync(run: RunResult) -> MirrorReceipt`.
- Produces `ArtifactMirror.sync(run_dir: Path, result: RunResult) -> MirrorReceipt`.
- Mirror failures return `MirrorReceipt(status="failed", detail=...)` and never change `RunResult`.

- [ ] **Step 1: Write failing non-canonical mirror tests**

```python
def test_wandb_failure_does_not_change_local_completed_run(tmp_path: Path) -> None:
    receipt = WandbMirror(FailingClient()).sync(completed_run(tmp_path))
    assert receipt.status == "failed"
    assert RunResult.read(tmp_path / "result.json").status == "completed"
```

- [ ] **Step 2: Run the tests to verify failure**

Run: `uv run pytest tests/researchos/integrations -q`

Expected: FAIL because mirror modules do not exist.

- [ ] **Step 3: Implement opt-in mirrors**

Inject clients; never import or authenticate an optional SDK at module import. Persist mirror receipts as Research DB events, redact provider tokens from failures, and support a later sync of an already-completed local run.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/researchos/integrations -q`

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add researchos/integrations tests/researchos/integrations
git commit -m "feat(researchos): mirror telemetry and artifacts optionally"
```
