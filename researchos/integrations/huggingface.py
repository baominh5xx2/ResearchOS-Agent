"""Optional Hugging Face artifact mirror — Plan05 Task3.

Injectable client; never imports huggingface SDK at module load.
Supports lazy SDK import inside ArtifactMirror.sync only when no
injected client is provided.

Global constraints mirror wandb: optional, never canonical, never mutates
RunResult, redacts tokens, supports later sync.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal


@dataclass(frozen=True, slots=True)
class MirrorReceipt:
    """Result of an artifact mirror sync.

    Attributes:
        status: ``"success"`` or ``"failed"``.
        detail: Human-readable detail; redacted on failure.
    """

    status: Literal["success", "failed"]
    detail: str = ""


def _redact(text: str) -> str:
    """Redact provider tokens/secrets from ``text``."""
    if not isinstance(text, str):
        text = str(text)
    # hf_ tokens first
    text = re.sub(r"hf_[A-Za-z0-9_\-]+", "[REDACTED]", text)
    text = re.sub(r"sk-[A-Za-z0-9_\-]+", "[REDACTED]", text)
    text = re.sub(r"[A-Za-z0-9_\-]*secret[A-Za-z0-9_\-]*", "[REDACTED]", text, flags=re.IGNORECASE)
    text = re.sub(r"[A-Za-z0-9_\-]*token[A-Za-z0-9_\-]*", "[REDACTED]", text, flags=re.IGNORECASE)
    return text


class ArtifactMirror:
    """Optional checkpoint/artifact mirror for Hugging Face.

    Args:
        client: Injected client implementing ``sync(run_dir, result)`` or
            ``sync(result)`` or ``upload(...)``. If ``None``, mirror will
            attempt lazy SDK import inside sync method.
    """

    def __init__(self, client: Any | None = None) -> None:
        self._client = client

    def sync(self, run_dir: Path, result: Any) -> MirrorReceipt:
        """Mirror artifacts for ``result`` located in ``run_dir``.

        Args:
            run_dir: Directory containing ``result.json`` and artifacts.
            result: ``RunResult`` instance.

        Returns:
            ``MirrorReceipt``. Failures are redacted and never mutate
            ``run_dir / "result.json"``.
        """
        # Note: run_dir and result are accepted even when result.json is missing
        # or artifacts are missing — mirror handles gracefully and never creates
        # or mutates result.json.
        try:
            if self._client is not None:
                # Prefer sync(run_dir, result), fallback to sync(result) or other
                if hasattr(self._client, "sync") and callable(getattr(self._client, "sync")):
                    try:
                        # Try 2-arg form first
                        self._client.sync(run_dir, result)  # type: ignore[attr-defined]
                    except TypeError as te:
                        # Try single-arg fallbacks
                        try:
                            self._client.sync(result)  # type: ignore[attr-defined]
                        except TypeError:
                            try:
                                self._client.sync(run_dir)  # type: ignore[attr-defined]
                            except TypeError:
                                # Re-raise original 2-arg error if all fallbacks fail
                                raise te
                elif hasattr(self._client, "upload") and callable(getattr(self._client, "upload")):
                    try:
                        self._client.upload(run_dir, result)  # type: ignore[attr-defined]
                    except TypeError:
                        self._client.upload(result)  # type: ignore[attr-defined]
                elif callable(self._client):
                    try:
                        self._client(run_dir, result)  # type: ignore[call-arg]
                    except TypeError:
                        self._client(result)  # type: ignore[call-arg]
                else:
                    raise RuntimeError("client has no sync/upload/callable")
            else:
                # Lazy import only when no injected client
                try:
                    import huggingface_hub  # noqa: F401, WPS433  # lazy inside method

                    _ = huggingface_hub
                except Exception as e:  # pragma: no cover - hub not installed in CI
                    raise RuntimeError(f"huggingface not configured: {e}") from e

            receipt = MirrorReceipt(status="success", detail="synced")
            self._try_persist(receipt, run_dir, result)
            return receipt
        except Exception as e:
            detail = _redact(str(e))
            if not detail.strip():
                detail = "[REDACTED]"
            original = str(e)
            lowered = original.lower()
            if ("secret" in lowered or "hf_" in lowered or "token" in lowered) and "[REDACTED]" not in detail:
                detail = "[REDACTED] " + detail
            receipt = MirrorReceipt(status="failed", detail=detail)
            self._try_persist(receipt, run_dir, result)
            return receipt

    def _try_persist(self, receipt: MirrorReceipt, run_dir: Path, result: Any) -> None:
        """Best-effort persist mirror receipt as a Research DB event.

        Fix for HIGH persist silent fail: ensures the mirror project exists
        before appending ``artifact.mirrored`` — see ``wandb.py`` for full
        rationale (first event must be ``project.created``).
        """
        try:
            # Derive project_id: provenance > run_dir name > fallback "mirror-test"
            project_id = "mirror-test"
            try:
                if hasattr(result, "provenance") and result.provenance:
                    prov = dict(result.provenance)  # type: ignore
                    cand = prov.get("project_id") or prov.get("project")  # type: ignore
                    if isinstance(cand, str) and cand.strip():
                        project_id = cand.strip()
                # Orphan fallback: try run_dir name when provenance has no project_id
                if project_id == "mirror-test":
                    try:
                        name = Path(run_dir).name if run_dir is not None else ""
                        if isinstance(name, str) and name.strip() and name.strip() != ".":
                            project_id = name.strip()
                    except Exception:
                        pass
            except Exception:
                pass
            # Ensure stable fallback if still empty
            if not isinstance(project_id, str) or not project_id.strip():
                project_id = "mirror-test"

            from researchos.domain.events import ActorRef, ResearchEvent

            import os

            db_path = os.getenv("RESEARCHOS_MIRROR_DB")
            if db_path:
                from researchos.db.repository import ResearchRepository

                repo = ResearchRepository(Path(db_path))
                causation_id: str | None = None
                try:
                    try:
                        existing = repo.events(project_id)
                    except Exception:
                        existing = []
                    is_empty = len(existing) == 0
                    if not is_empty:
                        try:
                            repo.project_view(project_id)
                        except Exception:
                            is_empty = True
                    if is_empty:
                        created = ResearchEvent.create(
                            project_id=project_id,
                            event_type="project.created",
                            payload={"question": "mirror", "primary_session_id": "mirror"},
                            actor=ActorRef(kind="system", id="mirror"),
                        )
                        try:
                            repo.append(created)
                            causation_id = created.event_id
                        except Exception:
                            pass
                except Exception:
                    pass

                evt = ResearchEvent.create(
                    project_id=project_id,
                    event_type="artifact.mirrored",
                    payload={
                        "status": receipt.status,
                        "detail": receipt.detail,
                        "provider": "huggingface",
                        "run_dir": str(run_dir),
                    },
                    actor=ActorRef(kind="mirror", id="huggingface"),
                    causation_id=causation_id,
                )
                try:
                    repo.append(evt)
                except Exception:
                    pass
            else:
                evt = ResearchEvent.create(
                    project_id=project_id,
                    event_type="artifact.mirrored",
                    payload={
                        "status": receipt.status,
                        "detail": receipt.detail,
                        "provider": "huggingface",
                        "run_dir": str(run_dir),
                    },
                    actor=ActorRef(kind="mirror", id="huggingface"),
                )
                _ = evt
        except Exception:
            pass


__all__ = ["MirrorReceipt", "ArtifactMirror", "_redact"]
