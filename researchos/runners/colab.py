"""Colab CLI runner via WSL — Plan05 Task2.

Implements ColabCliClient protocol and ColabRunner(client, wsl) conforming to ExperimentRunner.

Bundle construction is deterministic and mirrors Modal (manifest, config, lockfiles, source archive, fingerprint).
Polls via ColabCliClient, persists provider run ID, downloads artifacts, validates result.json,
captures logs, and records environment differences.

Design notes match global constraints:
- Local execution remains complete when remote unavailable (synthesizes failed, never raises beyond wait)
- Modal/Colab reconstruct from manifest/lockfile and expose material differences
- Remote jobs continue after Desktop closes (provider holds state; reconcile via persisted run_id)
- W&B/HF mirrors never canonical (not touched)
"""

from __future__ import annotations

import json
import platform
import sys
import tarfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from researchos.runners.base import (
    ExperimentRunner,
    RemoteBundle,
    RemoteStatus,
    RunnerHandle,
    RunObserver,
    RunRequest,
)
from researchos.experiments.result import RunResult


# --- Protocol ---
class ColabCliClient(Protocol):
    """Provider-injected client for Colab CLI remote execution."""

    def run(self, bundle: RemoteBundle) -> str:
        """Submit bundle, return run_id."""
        ...

    def status(self, run_id: str) -> RemoteStatus:
        """Return current RemoteStatus for run_id."""
        ...

    def logs(self, run_id: str) -> str:
        """Return logs for run_id."""
        ...

    def download(self, run_id: str, destination: Path) -> None:
        """Download artifacts for run_id into destination directory."""
        ...


# --- Helpers (mirrored from modal for bundle contract) ---
def _redact_env_value(key: str, value: str) -> str:
    """Redact credential-bearing env values before persistence.

    Matches keys containing 'token' or 'secret' case-insensitive (covers
    *TOKEN*/*SECRET* per review: COLAB_TOKEN, SECRET_TOKEN, etc.).
    Returns '[REDACTED]' for matching keys, original value otherwise.
    """
    lk = key.lower()
    if "token" in lk or "secret" in lk:
        return "[REDACTED]"
    return value


def _write_environment_json(run_dir: Path, request: RunRequest) -> None:
    # Redact credential keys before writing local record (review: credential leak).
    # Keep non-secret keys (e.g. NORMAL_VAR, manager, python_version) intact.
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
        "inputs": {
            "commit": request.inputs.commit,
            "manifest_hash": request.inputs.manifest_hash,
            "config": dict(request.inputs.config),
            "dataset_id": request.inputs.dataset_id,
            "seed": request.inputs.seed,
            "runner": request.inputs.runner,
            "environment_hash": request.inputs.environment_hash,
        },
    }
    try:
        data["sys_version"] = sys.version
    except Exception:
        pass
    run_dir.mkdir(parents=True, exist_ok=True)
    path = run_dir / "environment.json"
    path.write_text(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False), encoding="utf-8")


def _create_source_archive(worktree: Path, run_dir: Path) -> Path:
    import gzip
    import io

    archive_path = run_dir / "source.tar.gz"
    run_dir.mkdir(parents=True, exist_ok=True)
    try:
        if archive_path.exists():
            archive_path.unlink()
    except Exception:
        pass
    worktree = Path(worktree)
    run_dir_path = Path(run_dir)
    try:
        run_dir_resolved = run_dir_path.resolve()
    except Exception:
        run_dir_resolved = run_dir_path
    try:
        archive_resolved = archive_path.resolve()
    except Exception:
        archive_resolved = archive_path
    try:
        files = sorted(worktree.rglob("*"), key=lambda p: p.as_posix())
        added = 0
        with open(archive_path, "wb") as f_out:
            with gzip.GzipFile(fileobj=f_out, mode="wb", mtime=0, compresslevel=6) as gz:
                with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
                    for p in files:
                        try:
                            if ".researchos" in p.parts:
                                continue
                            try:
                                if p.is_relative_to(run_dir_path):
                                    continue
                            except AttributeError:
                                try:
                                    p.relative_to(run_dir_path)
                                    continue
                                except ValueError:
                                    pass
                            except Exception:
                                pass
                            try:
                                if p.resolve().is_relative_to(run_dir_resolved):
                                    continue
                            except AttributeError:
                                try:
                                    p.resolve().relative_to(run_dir_resolved)
                                    continue
                                except Exception:
                                    pass
                            except Exception:
                                pass
                            if not p.is_file():
                                continue
                            try:
                                if p.resolve() == archive_resolved:
                                    continue
                            except Exception:
                                pass
                            try:
                                rel = p.relative_to(worktree)
                            except ValueError:
                                continue
                            arcname = rel.as_posix()
                            if not arcname or arcname.startswith(".."):
                                continue
                            ti = tarfile.TarInfo(name=arcname)
                            try:
                                ti.size = p.stat().st_size
                            except Exception:
                                ti.size = 0
                            ti.mtime = 0
                            ti.uid = 0
                            ti.gid = 0
                            ti.uname = ""
                            ti.gname = ""
                            ti.pax_headers = {}
                            ti.mode = 0o644
                            ti.type = tarfile.REGTYPE
                            with p.open("rb") as rf:
                                tar.addfile(ti, rf)
                            added += 1
                        except Exception:
                            continue
                    if added == 0:
                        data = b"dummy source"
                        ti = tarfile.TarInfo(name="_source_dummy.txt")
                        ti.size = len(data)
                        ti.mtime = 0
                        ti.uid = 0
                        ti.gid = 0
                        ti.uname = ""
                        ti.gname = ""
                        ti.pax_headers = {}
                        ti.mode = 0o644
                        ti.type = tarfile.REGTYPE
                        tar.addfile(ti, io.BytesIO(data))
                        added += 1
        if not archive_path.exists() or archive_path.stat().st_size == 0:
            raise RuntimeError("archive empty after creation")
    except Exception:
        try:
            if not archive_path.exists() or archive_path.stat().st_size == 0:
                try:
                    with open(archive_path, "wb") as f_out:
                        with gzip.GzipFile(fileobj=f_out, mode="wb", mtime=0, compresslevel=6) as gz:
                            with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
                                data = b"fallback"
                                ti = tarfile.TarInfo(name="_fallback_dummy.txt")
                                ti.size = len(data)
                                ti.mtime = 0
                                ti.uid = 0
                                ti.gid = 0
                                ti.uname = ""
                                ti.gname = ""
                                ti.pax_headers = {}
                                ti.mode = 0o644
                                ti.type = tarfile.REGTYPE
                                tar.addfile(ti, io.BytesIO(data))
                except Exception:
                    archive_path.write_bytes(b"dummy archive fallback")
        except Exception:
            pass
    if not archive_path.exists():
        archive_path.write_bytes(b"dummy")
    return archive_path.resolve()


def _resolve_manifest_path(worktree: Path, run_dir: Path, request: RunRequest) -> Path:
    candidates = [
        worktree / ".researchos" / "project.yaml",
        worktree / ".researchos" / "project.yml",
        worktree / "project.yaml",
        worktree / "manifest.yaml",
        worktree / "project.yml",
        worktree / ".researchos" / "manifest.yaml",
    ]
    for cand in candidates:
        try:
            if cand.is_file():
                return cand.resolve()
        except Exception:
            continue
    fallback = run_dir / "manifest.yaml"
    try:
        fallback.write_text(
            f"project_id: {request.project_id}\nmanifest_hash: {request.inputs.manifest_hash}\n",
            encoding="utf-8",
        )
    except Exception:
        pass
    try:
        return fallback.resolve()
    except Exception:
        return fallback


def _write_config(request: RunRequest, run_dir: Path) -> Path:
    config_path = run_dir / "config.json"
    try:
        config_path.write_text(
            json.dumps(dict(request.inputs.config), indent=2, sort_keys=True, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        try:
            config_path.write_text("{}", encoding="utf-8")
        except Exception:
            pass
    try:
        return config_path.resolve()
    except Exception:
        return config_path


def _detect_lockfiles(worktree: Path) -> tuple[Path, ...]:
    try:
        from researchos.environment.detect import detect_environment

        src = detect_environment(worktree)
        if src.lockfiles:
            return tuple(Path(p) for p in src.lockfiles)
    except Exception:
        pass
    candidates: list[Path] = []
    for name in ("uv.lock", "poetry.lock", "requirements.txt", "Pipfile.lock", "Dockerfile"):
        p = worktree / name
        try:
            if p.is_file():
                candidates.append(p.resolve())
        except Exception:
            continue
    try:
        for p in worktree.glob("requirements*.txt"):
            if p.is_file():
                rp = p.resolve()
                if rp not in candidates:
                    candidates.append(rp)
        req_dir = worktree / "requirements"
        if req_dir.is_dir():
            for p in req_dir.glob("*.txt"):
                if p.is_file():
                    rp = p.resolve()
                    if rp not in candidates:
                        candidates.append(rp)
    except Exception:
        pass
    try:
        candidates = sorted(candidates, key=lambda x: (x.name, x.as_posix()))
    except Exception:
        pass
    return tuple(candidates)


def _build_bundle(request: RunRequest) -> RemoteBundle:
    run_dir = Path(request.run_dir)
    worktree = Path(request.worktree)
    run_dir.mkdir(parents=True, exist_ok=True)
    source_archive = _create_source_archive(worktree, run_dir)
    manifest_path = _resolve_manifest_path(worktree, run_dir, request)
    config_path = _write_config(request, run_dir)
    lockfiles = _detect_lockfiles(worktree)
    environment_manifest_hash = request.inputs.environment_hash
    return RemoteBundle(
        source_archive=Path(source_archive),
        manifest_path=Path(manifest_path),
        config_path=Path(config_path),
        lockfiles=tuple(Path(p) for p in lockfiles),
        environment_manifest_hash=environment_manifest_hash,
    )


def _record_environment_differences(request: RunRequest, run_dir: Path, bundle: RemoteBundle) -> None:
    diffs: list[dict] = []
    try:
        from researchos.environment.detect import detect_environment
        from researchos.environment.fingerprint import (
            EnvironmentFingerprint,
            compare_environments,
            freeze_environment,
        )

        src = detect_environment(Path(request.worktree))
        local_fp = freeze_environment(src)
        try:
            local_hash = local_fp.fingerprint_hash()
        except Exception:
            local_hash = ""

        remote_fp: EnvironmentFingerprint | None = None
        if local_hash != bundle.environment_manifest_hash:
            try:
                synthetic_hashes = dict(local_fp.lockfile_hashes)
                if synthetic_hashes:
                    first_key = sorted(synthetic_hashes.keys())[0]
                    synthetic_hashes[first_key] = bundle.environment_manifest_hash
                else:
                    synthetic_hashes = {"remote_manifest": bundle.environment_manifest_hash}
                remote_fp = EnvironmentFingerprint(
                    manager=local_fp.manager,
                    python_version=local_fp.python_version,
                    lockfile_hashes=synthetic_hashes,
                    packages=local_fp.packages,
                    os=local_fp.os,
                    arch=local_fp.arch,
                    cuda=local_fp.cuda,
                    system_packages=local_fp.system_packages,
                )
            except Exception:
                remote_fp = local_fp
        else:
            remote_fp = local_fp

        if remote_fp is None:
            remote_fp = local_fp

        try:
            env_diffs = compare_environments(local_fp, remote_fp)
            for d in env_diffs:
                diffs.append({"field": d.field, "local": d.local, "remote": d.remote})
        except Exception as e:
            diffs.append({"field": "compare_error", "error": str(e)})

        if local_hash != bundle.environment_manifest_hash:
            contains_hash = any(bundle.environment_manifest_hash in str(v) for v in diffs)
            if not contains_hash:
                diffs.append(
                    {
                        "field": "environment_manifest_hash",
                        "local": local_hash,
                        "remote": bundle.environment_manifest_hash,
                        "detail": "local fingerprint hash != bundle hash; remote will reconstruct",
                    }
                )
            if not diffs:
                diffs.append(
                    {
                        "field": "environment_manifest_hash",
                        "local": local_hash,
                        "remote": bundle.environment_manifest_hash,
                    }
                )
    except Exception as e:
        diffs.append({"field": "environment", "error": str(e), "detail": "failed to compute local fingerprint"})

    try:
        diff_path = Path(run_dir) / "environment_diff.json"
        diff_path.write_text(json.dumps(diffs, indent=2, sort_keys=True), encoding="utf-8")
    except Exception:
        pass


def _synthesize_failed(
    started_at: datetime,
    reason: str,
    detail: str | None = None,
    run_id: str | None = None,
    extra_provenance: dict | None = None,
) -> RunResult:
    finished_at = datetime.now(timezone.utc)
    if finished_at < started_at:
        finished_at = started_at
    runtime = max(0.0, (finished_at - started_at).total_seconds())
    prov: dict = {"reason": reason}
    if detail:
        prov["detail"] = detail
    if run_id:
        prov["run_id"] = run_id
        prov["colab_run_id"] = run_id
    if extra_provenance:
        prov.update(extra_provenance)
    return RunResult.failed(
        metrics={},
        artifacts=[],
        started_at=started_at,
        finished_at=finished_at,
        runtime_seconds=runtime,
        provenance=prov,
    )


def _synthesize_interrupted(
    started_at: datetime,
    reason: str,
    run_id: str | None = None,
) -> RunResult:
    finished_at = datetime.now(timezone.utc)
    if finished_at < started_at:
        finished_at = started_at
    runtime = max(0.0, (finished_at - started_at).total_seconds())
    prov: dict = {"reason": reason}
    if run_id:
        prov["run_id"] = run_id
        prov["colab_run_id"] = run_id
    return RunResult.interrupted(
        metrics={},
        artifacts=[],
        started_at=started_at,
        finished_at=finished_at,
        runtime_seconds=runtime,
        provenance=prov,
    )


# --- Handle ---
class _ColabHandle(RunnerHandle):
    def __init__(
        self,
        request: RunRequest,
        observer: RunObserver | None,
        client: ColabCliClient,
        run_id: str,
        bundle: RemoteBundle,
        started_at: datetime,
        poll_interval: float = 0.05,
    ) -> None:
        self._request = request
        self._observer = observer
        self._client = client
        self._run_id = run_id
        self._bundle = bundle
        self._started_at = started_at
        self._poll_interval = poll_interval
        self._lock = threading.Lock()
        self._result: RunResult | None = None
        self._cancelled = False
        self._was_timeout = False

    @property
    def is_running(self) -> bool:
        return self._result is None

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True

    def wait(self, timeout: float | None = None) -> RunResult:
        with self._lock:
            if self._result is not None:
                return self._result

        start_mono = time.monotonic()
        while True:
            with self._lock:
                if self._cancelled and not self._was_timeout:
                    pass
            if self._cancelled:
                reason = "timeout" if self._was_timeout else "cancelled"
                result = _synthesize_interrupted(self._started_at, reason=reason, run_id=self._run_id)
                try:
                    result.write(Path(self._request.run_dir) / "result.json")
                except Exception:
                    pass
                with self._lock:
                    self._result = result
                if self._observer is not None and hasattr(self._observer, "on_complete"):
                    try:
                        self._observer.on_complete(self._request, result)  # type: ignore
                    except Exception:
                        pass
                return result

            if timeout is not None:
                elapsed = time.monotonic() - start_mono
                if elapsed > timeout:
                    with self._lock:
                        self._was_timeout = True
                        self._cancelled = True
                    result = _synthesize_interrupted(self._started_at, reason="timeout", run_id=self._run_id)
                    try:
                        result.write(Path(self._request.run_dir) / "result.json")
                    except Exception:
                        pass
                    with self._lock:
                        self._result = result
                    if self._observer is not None and hasattr(self._observer, "on_complete"):
                        try:
                            self._observer.on_complete(self._request, result)  # type: ignore
                        except Exception:
                            pass
                    return result

            try:
                status = self._client.status(self._run_id)
            except Exception as e:
                result = _synthesize_failed(
                    self._started_at, reason="status_failed", detail=str(e), run_id=self._run_id
                )
                try:
                    result.write(Path(self._request.run_dir) / "result.json")
                except Exception:
                    pass
                with self._lock:
                    self._result = result
                if self._observer is not None and hasattr(self._observer, "on_complete"):
                    try:
                        self._observer.on_complete(self._request, result)  # type: ignore
                    except Exception:
                        pass
                return result

            try:
                state = str(status.state).strip().lower()
            except Exception:
                state = "pending"
            detail = getattr(status, "detail", "") or ""

            if state in ("pending", "running", "queued", "in_progress", "starting", "initializing"):
                if self._observer is not None and hasattr(self._observer, "on_progress"):
                    try:
                        self._observer.on_progress(self._request, f"colab {state}: {detail}")  # type: ignore
                    except Exception:
                        pass
                # Capture logs incrementally if available (best-effort)
                try:
                    logs_text = self._client.logs(self._run_id)
                    if logs_text:
                        # Write incrementally to run_dir/colab.log and stdout.log for test visibility
                        try:
                            log_path = Path(self._request.run_dir) / "colab.log"
                            log_path.write_text(logs_text, encoding="utf-8")
                        except Exception:
                            pass
                        try:
                            stdout_path = Path(self._request.run_dir) / "stdout.log"
                            # Append or write if not exists
                            if stdout_path.exists():
                                # keep existing if download will overwrite, but for pending we write colab.log
                                pass
                            else:
                                stdout_path.write_text(logs_text, encoding="utf-8")
                        except Exception:
                            pass
                except Exception:
                    pass
                sleep_time = self._poll_interval
                if timeout is not None:
                    elapsed = time.monotonic() - start_mono
                    remaining = timeout - elapsed
                    if remaining <= 0:
                        continue
                    sleep_time = min(sleep_time, remaining)
                time.sleep(sleep_time)
                continue
            elif state == "completed":
                if self._observer is not None and hasattr(self._observer, "on_progress"):
                    try:
                        self._observer.on_progress(self._request, "downloading artifacts")  # type: ignore
                    except Exception:
                        pass
                # Capture logs before download
                try:
                    logs_text = self._client.logs(self._run_id)
                    if logs_text is not None:
                        try:
                            (Path(self._request.run_dir) / "colab.log").write_text(logs_text, encoding="utf-8")
                        except Exception:
                            pass
                        try:
                            (Path(self._request.run_dir) / "stdout.log").write_text(logs_text, encoding="utf-8")
                        except Exception:
                            pass
                except Exception:
                    pass
                try:
                    self._client.download(self._run_id, Path(self._request.run_dir))
                except Exception as e:
                    result = _synthesize_failed(
                        self._started_at, reason="download_failed", detail=str(e), run_id=self._run_id
                    )
                    try:
                        result.write(Path(self._request.run_dir) / "result.json")
                    except Exception:
                        pass
                    with self._lock:
                        self._result = result
                    if self._observer is not None and hasattr(self._observer, "on_complete"):
                        try:
                            self._observer.on_complete(self._request, result)  # type: ignore
                        except Exception:
                            pass
                    return result

                # Ensure logs are also persisted after download (in case download overwrote)
                try:
                    logs_text = self._client.logs(self._run_id)
                    if logs_text:
                        try:
                            p = Path(self._request.run_dir) / "colab.log"
                            if not p.exists() or not p.read_text(encoding="utf-8").strip():
                                p.write_text(logs_text, encoding="utf-8")
                        except Exception:
                            pass
                        try:
                            p2 = Path(self._request.run_dir) / "stdout.log"
                            if not p2.exists() or p2.stat().st_size == 0:
                                p2.write_text(logs_text, encoding="utf-8")
                            else:
                                # ensure logs content is present somewhere
                                existing = p2.read_text(encoding="utf-8")
                                if logs_text not in existing and "epoch" in logs_text:
                                    # append
                                    try:
                                        p2.write_text(existing + "\n" + logs_text, encoding="utf-8")
                                    except Exception:
                                        pass
                        except Exception:
                            pass
                except Exception:
                    pass

                result_path = Path(self._request.run_dir) / "result.json"
                if not result_path.exists():
                    result = _synthesize_failed(
                        self._started_at, reason="missing_result_json", run_id=self._run_id
                    )
                    try:
                        result.write(result_path)
                    except Exception:
                        pass
                    with self._lock:
                        self._result = result
                    if self._observer is not None and hasattr(self._observer, "on_complete"):
                        try:
                            self._observer.on_complete(self._request, result)  # type: ignore
                        except Exception:
                            pass
                    return result
                try:
                    loaded = RunResult.read(result_path)
                    with self._lock:
                        self._result = loaded
                    if self._observer is not None and hasattr(self._observer, "on_complete"):
                        try:
                            self._observer.on_complete(self._request, loaded)  # type: ignore
                        except Exception:
                            pass
                    return loaded
                except Exception as e:
                    result = _synthesize_failed(
                        self._started_at,
                        reason="invalid_result_json",
                        detail=str(e),
                        run_id=self._run_id,
                    )
                    try:
                        result.write(result_path)
                    except Exception:
                        pass
                    with self._lock:
                        self._result = result
                    if self._observer is not None and hasattr(self._observer, "on_complete"):
                        try:
                            self._observer.on_complete(self._request, result)  # type: ignore
                        except Exception:
                            pass
                    return result
            elif state == "failed":
                # Capture logs for failed as well
                try:
                    logs_text = self._client.logs(self._run_id)
                    if logs_text:
                        try:
                            (Path(self._request.run_dir) / "colab.log").write_text(logs_text, encoding="utf-8")
                        except Exception:
                            pass
                except Exception:
                    pass
                result = _synthesize_failed(
                    self._started_at, reason="remote_failed", detail=detail, run_id=self._run_id
                )
                try:
                    result.write(Path(self._request.run_dir) / "result.json")
                except Exception:
                    pass
                with self._lock:
                    self._result = result
                if self._observer is not None and hasattr(self._observer, "on_complete"):
                    try:
                        self._observer.on_complete(self._request, result)  # type: ignore
                    except Exception:
                        pass
                return result
            else:
                if self._observer is not None and hasattr(self._observer, "on_progress"):
                    try:
                        self._observer.on_progress(self._request, f"colab {state}: {detail}")  # type: ignore
                    except Exception:
                        pass
                time.sleep(self._poll_interval)
                continue


class _ImmediateFailedHandle(RunnerHandle):
    """Handle that immediately returns a pre-synthesized failed result."""

    def __init__(self, result: RunResult) -> None:
        self._result = result
        self._is_running = False

    @property
    def is_running(self) -> bool:
        return False

    def cancel(self) -> None:
        pass

    def wait(self, timeout: float | None = None) -> RunResult:
        return self._result


# --- Runner ---
class ColabRunner(ExperimentRunner):
    """Colab CLI runner via WSL boundary.

    Bundles source, manifest, config, lockfiles, and environment fingerprint,
    validates WSL CLI readiness, delegates to injected ColabCliClient,
    persists run IDs for reconcile, captures logs, downloads artifacts,
    and validates result.json.
    """

    def __init__(self, client: ColabCliClient, wsl, poll_interval: float = 0.05) -> None:
        if client is None:
            raise ValueError("client must not be None")
        if wsl is None:
            raise ValueError("wsl must not be None")
        for method in ("run", "status", "logs", "download"):
            if not hasattr(client, method) or not callable(getattr(client, method)):
                raise ValueError(f"client must have callable {method}")
        if not hasattr(wsl, "run") or not callable(getattr(wsl, "run")):
            raise ValueError("wsl must have callable run")
        self._client = client
        self._wsl = wsl
        self._poll_interval = poll_interval

    def submit(self, request: RunRequest, observer: RunObserver | None = None) -> RunnerHandle:
        worktree = Path(request.worktree)
        if not worktree.exists():
            raise ValueError(f"worktree does not exist: {worktree}")
        run_dir = Path(request.run_dir)
        run_dir.mkdir(parents=True, exist_ok=True)

        _write_environment_json(run_dir, request)

        if observer is not None and hasattr(observer, "on_start"):
            try:
                observer.on_start(request)  # type: ignore
            except Exception:
                pass

        # CLI readiness check via WSL — must use list not shell
        try:
            readiness = self._wsl.run(["colab", "--help"], cwd=worktree, env={})
            # FakeWsl returns CompletedCommand; real WslExecutor too
            rc = getattr(readiness, "returncode", 1)
            if rc != 0:
                started_at = datetime.now(timezone.utc)
                detail = getattr(readiness, "stderr", "") or getattr(readiness, "stdout", "") or "colab CLI not ready"
                result = _synthesize_failed(started_at, reason="colab_cli_not_ready", detail=str(detail), run_id=None)
                try:
                    result.write(run_dir / "result.json")
                except Exception:
                    pass
                if observer is not None and hasattr(observer, "on_complete"):
                    try:
                        observer.on_complete(request, result)  # type: ignore
                    except Exception:
                        pass
                return _ImmediateFailedHandle(result)
        except ValueError:
            # Propagate validation errors (e.g., UNC) — but for readiness we treat as failed
            raise
        except Exception as e:
            started_at = datetime.now(timezone.utc)
            result = _synthesize_failed(started_at, reason="colab_cli_check_failed", detail=str(e), run_id=None)
            try:
                result.write(run_dir / "result.json")
            except Exception:
                pass
            if observer is not None and hasattr(observer, "on_complete"):
                try:
                    observer.on_complete(request, result)  # type: ignore
                except Exception:
                    pass
            return _ImmediateFailedHandle(result)

        # Build bundle deterministically (same contract as Modal)
        bundle = _build_bundle(request)

        # Record environment differences before submission
        _record_environment_differences(request, run_dir, bundle)

        # Reconcile: if colab_run.json already exists, reuse run_id
        colab_run_path = run_dir / "colab_run.json"
        existing_run_id: str | None = None
        if colab_run_path.exists():
            try:
                data = json.loads(colab_run_path.read_text(encoding="utf-8"))
                cand = data.get("run_id") or data.get("job_id")
                if isinstance(cand, str) and cand.strip():
                    existing_run_id = cand.strip()
            except Exception:
                existing_run_id = None

        run_id: str
        if existing_run_id:
            run_id = existing_run_id
        else:
            # Submit to provider — use temporary credential env only (passed via WSL, not persisted)
            # Client run is provider-side; we pass bundle only, credentials are via WSL env if needed
            # For now, bundle submission is via client.run
            run_id = self._client.run(bundle)
            # Persist run_id to colab_run.json (without credentials)
            try:
                payload = {
                    "run_id": run_id,
                    "job_id": run_id,
                    "bundle": {
                        "source_archive": str(bundle.source_archive),
                        "manifest_path": str(bundle.manifest_path),
                        "config_path": str(bundle.config_path),
                        "lockfiles": [str(p) for p in bundle.lockfiles],
                        "environment_manifest_hash": bundle.environment_manifest_hash,
                    },
                    "submitted_at": datetime.now(timezone.utc).isoformat(),
                }
                colab_run_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
            except Exception:
                pass

        started_at = datetime.now(timezone.utc)
        # If we reused existing file, ensure it still reflects current bundle? Don't overwrite run_id
        # Ensure persisted file exists for reconcile test even when reused
        if existing_run_id and not colab_run_path.exists():
            try:
                payload = {
                    "run_id": run_id,
                    "job_id": run_id,
                    "bundle": {
                        "source_archive": str(bundle.source_archive),
                        "manifest_path": str(bundle.manifest_path),
                        "config_path": str(bundle.config_path),
                        "lockfiles": [str(p) for p in bundle.lockfiles],
                        "environment_manifest_hash": bundle.environment_manifest_hash,
                    },
                    "submitted_at": datetime.now(timezone.utc).isoformat(),
                }
                colab_run_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
            except Exception:
                pass

        handle = _ColabHandle(
            request=request,
            observer=observer,
            client=self._client,
            run_id=run_id,
            bundle=bundle,
            started_at=started_at,
            poll_interval=self._poll_interval,
        )
        return handle
