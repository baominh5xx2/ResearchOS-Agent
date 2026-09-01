"""Local runner adapter — Plan04 Task2.

Implements LocalRunner.submit(request, observer) -> RunnerHandle.

Behavior:
- Creates run_dir mkdir -p before process start.
- Writes environment.json (environment dict + python version etc) before start.
- Spawns subprocess via subprocess.Popen with cwd=worktree (worktree isolation).
- Captures stdout/stderr via pipes, writes incrementally to stdout.log / stderr.log.
- Handles observer callbacks on_start / on_progress / on_complete.
- After process, checks run_dir/result.json via RunResult.read; if valid uses it, otherwise
  synthesizes failed/interrupted result (and writes it).
- Handle supports wait(timeout), is_running, cancel.
- Registers process conceptually with Hermes process registry (if available).
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from researchos.runners.base import ExperimentRunner, RunnerHandle, RunObserver, RunRequest
from researchos.experiments.result import RunResult


def _redact_env_value(key: str, value: str) -> str:
    """Redact credential-bearing env values before persistence."""
    lk = key.lower()
    if "token" in lk or "secret" in lk:
        return "[REDACTED]"
    return value


def _write_environment_json(run_dir: Path, request: RunRequest) -> None:
    redacted_env = {k: _redact_env_value(k, v) for k, v in dict(request.environment).items()}
    data = {
        "environment": redacted_env,
        "python_version": platform.python_version(),
        "executable": sys.executable,
        "platform": platform.platform(),
        "argv": list(request.argv),
        "worktree": str(request.worktree),
        "run_id": request.run_id,
        "project_id": request.project_id,
        "session_id": request.session_id,
    }
    # Include sys.version for completeness
    try:
        data["sys_version"] = sys.version
    except Exception:
        pass
    path = run_dir / "environment.json"
    # Ensure run_dir exists
    run_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")


# --- Hermes process registry integration (Step3) ---
# Best-effort registration with the existing Hermes process registry so that
# gateway status, session-reset guards, and /status can see researchos local
# runs. Also maintains a small local fallback map when the registry is not
# available (e.g. in stripped test envs). Both are try/except-guarded so the
# runner never fails because the registry is absent.


_RESEARCHOS_FALLBACK: dict[str, list] = {}
_RESEARCHOS_FALLBACK_LOCK = threading.Lock()


def _register_with_hermes_registry(
    proc: subprocess.Popen, request: RunRequest, argv: list[str]
) -> str | None:
    """Register *proc* with tools.process_registry using request.session_id.

    Returns the registry session id on success, else None. The Hermes registry
    expects a ProcessSession keyed by session_key (gateway session) so that
    has_active_for_session(session_key) and list_sessions(session_key=...) work.
    This mirrors how tools/terminal_tool.py registers background shells.
    """
    registry_id: str | None = None
    # Primary: real Hermes registry
    try:
        from tools.process_registry import ProcessSession, process_registry

        # Capture kernel start time for PID-reuse guard (best-effort)
        host_start = None
        try:
            host_start = process_registry._safe_host_start_time(proc.pid)  # type: ignore[attr-defined]
        except Exception:
            host_start = None

        cmd_preview = " ".join(argv)
        if len(cmd_preview) > 180:
            cmd_preview = cmd_preview[:180] + "..."
        # Registry ids are expected to look like proc_* (see ProcessRegistry.get prefix logic)
        safe_run = "".join(c if c.isalnum() else "_" for c in request.run_id)[:16]
        registry_id = f"proc_researchos_{safe_run}_{proc.pid}"

        session = ProcessSession(
            id=registry_id,
            command=f"[researchos:{request.project_id}] {cmd_preview}",
            task_id=request.project_id,
            session_key=request.session_id,
            owner_task_id=request.project_id,
            pid=proc.pid,
            process=proc,
            cwd=str(request.worktree),
            started_at=time.time(),
            host_start_time=host_start,
        )
        # Mark as researchos-owned for attribution if gateway renders it
        # (no watcher needed; completion is handled by _LocalHandle.wait)
        with process_registry._lock:  # type: ignore[attr-defined]
            try:
                process_registry._prune_if_needed()  # type: ignore[attr-defined]
            except Exception:
                pass
            process_registry._running[registry_id] = session  # type: ignore[attr-defined]
        try:
            process_registry._write_checkpoint()  # type: ignore[attr-defined]
        except Exception:
            pass
    except Exception:
        # Real registry unavailable — keep registry_id None for fallback path
        registry_id = None

    # Always also track in a tiny local fallback map keyed by session_id so
    # that even when the Hermes registry import fails, gateway helpers and
    # tests can discover the run without importing process_registry.
    # This map is NOT the canonical gate; it is a minimal fallback.
    try:
        # Use the real registry id if we got one, else a synthetic fallback id
        fallback_id = registry_id or f"researchos_fallback_{request.run_id}_{proc.pid}"
        if registry_id is None:
            registry_id = fallback_id
        with _RESEARCHOS_FALLBACK_LOCK:
            bucket = _RESEARCHOS_FALLBACK.setdefault(request.session_id, [])
            # Store tuple (registry_id, pid, run_id, project_id)
            bucket.append(
                {
                    "registry_id": fallback_id,
                    "pid": proc.pid,
                    "run_id": request.run_id,
                    "project_id": request.project_id,
                    "worktree": str(request.worktree),
                    "argv": list(argv),
                }
            )
    except Exception:
        pass

    return registry_id


def _deregister_from_hermes_registry(
    registry_id: str | None, proc: subprocess.Popen, reason: str = "exited"
) -> None:
    """Remove *registry_id* from both the Hermes registry and fallback map."""
    if not registry_id:
        return
    # Primary: Hermes registry — move from _running to _finished
    try:
        from tools.process_registry import process_registry

        moved = None
        with process_registry._lock:  # type: ignore[attr-defined]
            moved = process_registry._running.pop(registry_id, None)  # type: ignore[attr-defined]
            if moved is not None:
                moved.exited = True
                try:
                    moved.exit_code = proc.returncode
                except Exception:
                    moved.exit_code = None
                if reason == "killed":
                    moved.completion_reason = "killed"
                    moved.termination_source = "researchos.cancel"
                else:
                    # Keep "exited" unless already killed
                    if getattr(moved, "completion_reason", "") != "killed":
                        moved.completion_reason = "exited"
                try:
                    moved._completion_event.set()  # type: ignore[attr-defined]
                except Exception:
                    pass
                process_registry._finished[registry_id] = moved  # type: ignore[attr-defined]
        if moved is not None:
            try:
                process_registry._write_checkpoint()  # type: ignore[attr-defined]
            except Exception:
                pass
    except Exception:
        pass

    # Fallback map cleanup — remove entry with matching registry_id (pid fallback)
    try:
        removed = False
        with _RESEARCHOS_FALLBACK_LOCK:
            for sess_key, bucket in list(_RESEARCHOS_FALLBACK.items()):
                for idx, entry in enumerate(list(bucket)):
                    if entry.get("registry_id") == registry_id or entry.get("pid") == getattr(proc, "pid", None):
                        # Only remove one matching entry, keep rest
                        try:
                            bucket.pop(idx)
                            removed = True
                        except Exception:
                            pass
                        break
                if not bucket:
                    _RESEARCHOS_FALLBACK.pop(sess_key, None)
                else:
                    _RESEARCHOS_FALLBACK[sess_key] = bucket
                if removed:
                    break
    except Exception:
        pass


def list_active_researchos_for_session(session_id: str) -> list[dict]:
    """Return active researchos runs for *session_id* (fallback + registry).

    Gateway or tooling can call this without importing process_registry directly.
    Entries come from the fallback map and, when available, the live Hermes
    registry. This is a read-only view; killing is done via RunnerHandle.cancel
    or process_registry.kill_process. Only RUNNING entries are returned; recently
    finished sessions remain in process_registry._finished for 30 min but are not
    considered active (has_active_for_session is the gateway guard).
    """
    out: list[dict] = []
    try:
        with _RESEARCHOS_FALLBACK_LOCK:
            out.extend(list(_RESEARCHOS_FALLBACK.get(session_id, [])))
    except Exception:
        pass
    # Also surface anything still in the Hermes registry for this session_key
    try:
        from tools.process_registry import process_registry

        for s in process_registry.list_sessions(session_key=session_id):  # type: ignore[attr-defined]
            # Only surface researchos-tagged RUNNING commands
            if not isinstance(s, dict) or s.get("status") != "running":
                continue
            if "[researchos" not in s.get("command", ""):
                continue
            # Avoid duplicating fallback entries we already listed (match pid)
            if not any(e.get("pid") == s.get("pid") for e in out):
                out.append(s)
    except Exception:
        pass
    return out


class _LocalHandle(RunnerHandle):
    """Concrete handle for a local run."""

    def __init__(
        self,
        request: RunRequest,
        observer: RunObserver | None,
        proc: subprocess.Popen,
        stdout_path: Path,
        stderr_path: Path,
        stdout_file,
        stderr_file,
        threads: list[threading.Thread],
        started_at: datetime,
        registry_id: str | None = None,
    ) -> None:
        self._request = request
        self._observer = observer
        self._proc = proc
        self._stdout_path = stdout_path
        self._stderr_path = stderr_path
        self._stdout_file = stdout_file
        self._stderr_file = stderr_file
        self._threads = threads
        self._started_at = started_at
        self._lock = threading.Lock()
        self._result: RunResult | None = None
        self._cancelled = False
        self._was_timeout = False
        self._finalized = False
        self._registry_id: str | None = registry_id
        self._deregistered = False

    def _ensure_deregistered(self, reason: str = "exited") -> None:
        if not self._registry_id:
            return
        if self._deregistered:
            # Already moved to finished — best-effort refresh exit_code if now known
            try:
                from tools.process_registry import process_registry

                sess = process_registry._finished.get(self._registry_id)  # type: ignore[attr-defined]
                if sess is not None and sess.exit_code is None:
                    try:
                        sess.exit_code = self._proc.returncode
                    except Exception:
                        pass
                    if reason == "killed" and getattr(sess, "completion_reason", "") != "killed":
                        sess.completion_reason = "killed"
                        sess.termination_source = "researchos.cancel"
            except Exception:
                pass
            return
        try:
            _deregister_from_hermes_registry(self._registry_id, self._proc, reason=reason)
            self._deregistered = True
        except Exception:
            pass

    @property
    def is_running(self) -> bool:
        # If result already computed, not running
        if self._result is not None:
            return False
        try:
            return self._proc.poll() is None
        except Exception:
            return False

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True
        if self._proc.poll() is not None:
            # Already exited — ensure registry reflects terminal state
            try:
                self._ensure_deregistered(reason="killed")
            except Exception:
                pass
            return
        try:
            self._proc.terminate()
        except Exception:
            pass
        # Best-effort: deregister as killed so gateway session-reset guards see no active process.
        # wait() will also deregister with the definitive exit reason; this early mark prevents
        # a race where a session reset happens between cancel() and wait().
        try:
            self._ensure_deregistered(reason="killed")
        except Exception:
            pass
        # On Windows, terminate is kill; on POSIX we may need kill after grace if still alive
        # Give brief grace then escalate if needed in wait()

    def _join_threads(self, timeout: float | None = None) -> None:
        for t in self._threads:
            try:
                t.join(timeout=timeout)
            except Exception:
                pass

    def _close_files(self) -> None:
        for f in (self._stdout_file, self._stderr_file):
            try:
                if f is not None:
                    f.flush()
                    f.close()
            except Exception:
                pass

    def _maybe_close_pipes(self) -> None:
        for attr in ("stdout", "stderr"):
            try:
                pipe = getattr(self._proc, attr)
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass
            except Exception:
                pass

    def _finalize_result(self) -> RunResult:
        # Try to respect script-written result.json if valid
        result_path = self._request.run_dir / "result.json"
        if result_path.exists():
            try:
                loaded = RunResult.read(result_path)
                # If read succeeded, respect it regardless of exit code
                # Ensure status is one of valid (read already validates)
                return loaded
            except Exception:
                # invalid -> fall through to synthesize
                pass

        # Synthesize
        finished_at = datetime.now(timezone.utc)
        started_at = self._started_at
        # Ensure finished >= started
        if finished_at < started_at:
            finished_at = started_at
        runtime = (finished_at - started_at).total_seconds()
        if runtime < 0:
            runtime = 0.0

        rc = self._proc.returncode
        # Determine status
        # If cancelled or timeout, interrupted
        if self._cancelled or self._was_timeout:
            result = RunResult.interrupted(
                metrics={},
                artifacts=[],
                checkpoint=None,
                started_at=started_at,
                finished_at=finished_at,
                runtime_seconds=runtime,
                provenance={"exit_code": rc, "reason": "interrupted" if not self._was_timeout else "timeout"},
            )
        else:
            # Check rc: None means still running? Should not happen after wait
            if rc is None:
                # Treat as interrupted (killed externally)
                result = RunResult.interrupted(
                    metrics={},
                    artifacts=[],
                    started_at=started_at,
                    finished_at=finished_at,
                    runtime_seconds=runtime,
                    provenance={"exit_code": rc, "reason": "no_returncode"},
                )
            elif rc != 0:
                result = RunResult.failed(
                    metrics={},
                    artifacts=[],
                    started_at=started_at,
                    finished_at=finished_at,
                    runtime_seconds=runtime,
                    provenance={"exit_code": rc},
                )
            else:
                # rc == 0 but no valid result.json -> per spec synthesize failed (missing or invalid)
                result = RunResult.failed(
                    metrics={},
                    artifacts=[],
                    started_at=started_at,
                    finished_at=finished_at,
                    runtime_seconds=runtime,
                    provenance={"exit_code": 0, "reason": "missing_or_invalid_result_json"},
                )
        # Write synthesized result to disk (overwrite invalid or create)
        try:
            result.write(result_path)
        except Exception:
            # If write fails due to validation (should not), try again without artifacts?
            try:
                # Fallback: write minimal
                result.write(result_path)
            except Exception:
                pass
        return result

    def wait(self, timeout: float | None = None) -> RunResult:
        with self._lock:
            if self._result is not None:
                return self._result

        # Wait for process with optional timeout
        try:
            if timeout is not None:
                try:
                    self._proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    # Timeout -> treat as interrupted
                    with self._lock:
                        self._was_timeout = True
                        self._cancelled = True
                    try:
                        self._proc.terminate()
                    except Exception:
                        pass
                    # Give a bit for termination
                    try:
                        self._proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        try:
                            self._proc.kill()
                        except Exception:
                            pass
                        try:
                            self._proc.wait(timeout=2)
                        except Exception:
                            pass
            else:
                self._proc.wait()
        finally:
            # After proc wait (or timeout kill), join reader threads and close files
            # Give threads a moment to drain pipes
            try:
                # Wait for threads to finish reading remaining pipe data
                for t in self._threads:
                    t.join(timeout=2)
            except Exception:
                pass
            try:
                self._close_files()
            except Exception:
                pass
            try:
                self._maybe_close_pipes()
            except Exception:
                pass

            # Synthesize or load result if not yet done
            with self._lock:
                if self._result is None and not self._finalized:
                    self._finalized = True
                    try:
                        res = self._finalize_result()
                    except Exception as e:
                        # Fallback synthesis if finalize itself fails
                        finished_at = datetime.now(timezone.utc)
                        started_at = self._started_at
                        runtime = max(0.0, (finished_at - started_at).total_seconds())
                        res = RunResult.failed(
                            metrics={},
                            started_at=started_at,
                            finished_at=finished_at,
                            runtime_seconds=runtime,
                            provenance={"error": str(e)},
                        )
                        try:
                            res.write(self._request.run_dir / "result.json")
                        except Exception:
                            pass
                    self._result = res
                    # Deregister from Hermes process registry before notifying observer
                    # so gateway views the session as no longer active.
                    try:
                        reason = "killed" if (self._cancelled or self._was_timeout) else "exited"
                        self._ensure_deregistered(reason=reason)
                    except Exception:
                        pass
                    # Notify observer
                    if self._observer is not None:
                        try:
                            if hasattr(self._observer, "on_complete"):
                                self._observer.on_complete(self._request, self._result)  # type: ignore
                        except Exception:
                            pass
                    return self._result
                elif self._result is not None:
                    # Already finalized — ensure deregistered even on re-entrant wait
                    try:
                        reason = "killed" if (self._cancelled or self._was_timeout) else "exited"
                        self._ensure_deregistered(reason=reason)
                    except Exception:
                        pass
                    return self._result
                # If we raced and another thread set it, return
                if self._result is not None:
                    try:
                        reason = "killed" if (self._cancelled or self._was_timeout) else "exited"
                        self._ensure_deregistered(reason=reason)
                    except Exception:
                        pass
                    return self._result
                # Fallback
                try:
                    reason = "killed" if (self._cancelled or self._was_timeout) else "exited"
                    self._ensure_deregistered(reason=reason)
                except Exception:
                    pass
                return self._finalize_result()


class LocalRunner(ExperimentRunner):
    """Local process runner with adapter output."""

    def submit(self, request: RunRequest, observer: RunObserver | None = None) -> RunnerHandle:
        # Validate worktree exists
        worktree = Path(request.worktree)
        if not worktree.exists():
            raise ValueError(f"worktree does not exist: {worktree}")
        run_dir = Path(request.run_dir)
        # Create run_dir before start (mkdir -p)
        run_dir.mkdir(parents=True, exist_ok=True)

        # Write environment.json before start
        _write_environment_json(run_dir, request)

        # Ensure stdout.log and stderr.log exist (empty) before start for test expectations
        stdout_path = run_dir / "stdout.log"
        stderr_path = run_dir / "stderr.log"
        # Truncate/create
        try:
            stdout_path.write_text("", encoding="utf-8")
            stderr_path.write_text("", encoding="utf-8")
        except Exception:
            # Fallback: ensure files exist
            stdout_path.touch(exist_ok=True)
            stderr_path.touch(exist_ok=True)

        # Notify observer on_start
        if observer is not None:
            try:
                if hasattr(observer, "on_start"):
                    observer.on_start(request)  # type: ignore
            except Exception:
                pass

        started_at = datetime.now(timezone.utc)

        # Prepare env for subprocess: os.environ copy merged with request.environment
        env = os.environ.copy()
        # request.environment is MappingProxyType str->str
        try:
            for k, v in request.environment.items():
                env[k] = str(v)
        except Exception:
            pass
        # Ensure unbuffered python output for incremental capture
        env.setdefault("PYTHONUNBUFFERED", "1")

        # Open log files for incremental writing (binary, append)
        # We already truncated them; now open for writing incremental
        # Use unbuffered or line buffered binary
        stdout_file = open(stdout_path, "wb", buffering=0)
        stderr_file = open(stderr_path, "wb", buffering=0)

        # Spawn subprocess with cwd=worktree (isolation)
        # Use Popen with pipes for incremental capture
        # Note: argv is tuple[str, ...] - ensure list
        argv = list(request.argv)
        # On Windows, handle creationflags to hide console if needed? Use 0
        creationflags = 0
        if sys.platform == "win32":
            # Try to hide console window if possible, but not required
            try:
                creationflags = subprocess.CREATE_NO_WINDOW  # type: ignore
            except Exception:
                creationflags = 0

        proc = subprocess.Popen(
            argv,
            cwd=str(worktree),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
            creationflags=creationflags,
        )

        # Register with Hermes process registry using the primary session ID (Step3).
        # Best-effort: never fail the run if registry import is unavailable.
        registry_id: str | None = None
        try:
            registry_id = _register_with_hermes_registry(proc, request, argv)
        except Exception:
            registry_id = None

        # Start pump threads for incremental writing
        threads: list[threading.Thread] = []

        def pump(pipe, log_file, tag: str):
            try:
                while True:
                    chunk = pipe.read(4096)
                    if not chunk:
                        break
                    try:
                        log_file.write(chunk)
                        log_file.flush()
                    except Exception:
                        pass
                    # Notify observer on_progress incrementally
                    if observer is not None and hasattr(observer, "on_progress"):
                        try:
                            # Decode preview for message
                            preview = chunk[:200].decode("utf-8", errors="replace").strip()
                            if preview:
                                observer.on_progress(request, f"{tag}: {preview}")  # type: ignore
                        except Exception:
                            pass
            except Exception:
                pass
            finally:
                try:
                    pipe.close()
                except Exception:
                    pass

        # stdout pump
        if proc.stdout is not None:
            t_out = threading.Thread(target=pump, args=(proc.stdout, stdout_file, "stdout"), daemon=True)
            t_out.start()
            threads.append(t_out)
        if proc.stderr is not None:
            t_err = threading.Thread(target=pump, args=(proc.stderr, stderr_file, "stderr"), daemon=True)
            t_err.start()
            threads.append(t_err)

        handle = _LocalHandle(
            request=request,
            observer=observer,
            proc=proc,
            stdout_path=stdout_path,
            stderr_path=stderr_path,
            stdout_file=stdout_file,
            stderr_file=stderr_file,
            threads=threads,
            started_at=started_at,
            registry_id=registry_id,
        )
        return handle
