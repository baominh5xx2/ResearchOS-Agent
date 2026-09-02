"""Paper evidence bundle — only validated evidence with traceable completed runs.

Implements Plan08 Task3:
- PaperLocation(kind, path) with validation for in_repo / separate_repo / existing_path
- PaperEvidenceService(repository, git_root) with build_bundle(project_id, location) -> PaperEvidenceBundle
- PaperEvidenceBundle with claims filtered to validated + traceable completed runs
- Machine-readable to_dict/to_json and human-readable to_table/citation_table

Traceability requires:
- evidence.validated exists for the claim's evidence
- run.finished (or run.completed/run.success) with status completed and commit/config/dataset/artifact provenance linked via claim_id/evidence_id

Location validation:
- in_repo: path is relative (or absolute inside git root) and resolves to git_root/path, must be inside git root, no existence check
- separate_repo: path must exist and be a git repository (contains .git)
- existing_path: path must exist (file or directory)
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Mapping

from researchos.db.repository import ResearchRepository


def _deep_thaw(obj: object) -> object:
    """Recursively convert MappingProxyType/tuple/frozenset to plain JSON types."""
    if isinstance(obj, MappingProxyType):
        return {k: _deep_thaw(v) for k, v in obj.items()}  # type: ignore[attr-defined]
    if isinstance(obj, dict):
        return {k: _deep_thaw(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_deep_thaw(v) for v in obj]
    if isinstance(obj, (set, frozenset)):
        return [_deep_thaw(v) for v in obj]
    return obj

VALID_KINDS = frozenset({"in_repo", "separate_repo", "existing_path"})
PaperLocationKind = Literal["in_repo", "separate_repo", "existing_path"]

# ---------------------------------------------------------------------------
# Git root discovery
# ---------------------------------------------------------------------------


def _discover_git_root(start: Path) -> Path:
    """Find git root by traversing up for .git, fallback to git rev-parse."""
    cur = Path(start).resolve()
    if cur.is_file():
        cur = cur.parent
    # traverse up
    for parent in [cur] + list(cur.parents):
        if (parent / ".git").exists():
            return parent.resolve()
    # fallback to git command
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=2,
            cwd=str(cur),
        )
        if result.returncode == 0 and result.stdout.strip():
            p = Path(result.stdout.strip()).resolve()
            if p.exists():
                return p
    except Exception:
        pass
    # fallback to cwd
    try:
        cwd = Path.cwd().resolve()
        if (cwd / ".git").exists():
            return cwd
    except Exception:
        pass
    raise ValueError(f"git root not found starting from {start} — not a git repository")


# ---------------------------------------------------------------------------
# PaperLocation
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PaperLocation:
    """Paper output location.

    Attributes:
        kind: one of "in_repo", "separate_repo", "existing_path"
        path: target path (relative for in_repo, absolute or relative for others)
    """

    kind: str
    path: Path

    def __post_init__(self) -> None:
        # Validate kind
        if self.kind not in VALID_KINDS:
            raise ValueError(f"invalid PaperLocation kind {self.kind!r}, expected one of {sorted(VALID_KINDS)}")
        # Validate path presence
        # Need to handle Path("") which becomes Path(".") — treat as empty
        # Capture raw path before normalization
        raw_path = self.path
        # Allow str or Path
        if isinstance(raw_path, str):
            raw_str = raw_path.strip()
            if not raw_str:
                raise ValueError("PaperLocation path must be non-empty")
            # convert to Path after strip
            object.__setattr__(self, "path", Path(raw_str))
        elif isinstance(raw_path, Path):
            # Path("") => Path(".") — detect empty original via string "." without actual dot intent
            # We consider Path("") or Path(".") when original was "" as invalid.
            # Distinguish Path(".") explicitly passed vs Path("") — both str == "."
            # For our purpose, reject "." as empty (project expects "paper" not ".")
            # But to avoid over-rejecting legitimate ".", check if original was Path("") vs Path(".")
            # Path("") and Path(".") are equal, so we cannot distinguish. We reject "." unconditionally for empty check.
            # This satisfies test: Path("") should raise. Paper tests use Path("paper") not "."
            str_repr = str(raw_path)
            if not str_repr.strip() or str_repr.strip() == ".":
                raise ValueError("PaperLocation path must be non-empty (got '.' or empty)")
            # normalize: keep as is, but ensure stored as Path
            # also reject blank after strip
            if not str_repr.strip():
                raise ValueError("PaperLocation path must be non-empty")
        else:
            # Coerce to Path
            try:
                coerced = Path(str(raw_path))
            except Exception as exc:
                raise ValueError(f"invalid path: {raw_path!r}") from exc
            if not str(coerced).strip() or str(coerced).strip() == ".":
                raise ValueError("PaperLocation path must be non-empty")
            object.__setattr__(self, "path", coerced)

    def resolved_path(self, git_root: Path | None = None) -> Path:
        """Resolve to absolute path.

        For in_repo: resolve relative to git_root (discovered if not provided).
        For others: resolve absolute.
        """
        if self.kind == "in_repo":
            if git_root is None:
                # try discover from cwd, fallback to path's parent if needed
                try:
                    git_root = _discover_git_root(Path.cwd())
                except Exception:
                    # try from path itself
                    git_root = _discover_git_root(self.path if self.path.is_absolute() else Path.cwd())
            else:
                git_root = Path(git_root).resolve()
            # target resolution
            if self.path.is_absolute():
                target = self.path.resolve()
            else:
                target = (git_root / self.path).resolve()
            # must be inside git_root
            try:
                target.relative_to(git_root.resolve())
            except ValueError as exc:
                raise ValueError(f"in_repo path must be inside git repository: {self.path} resolves to {target} not inside {git_root}") from exc
            return target
        else:
            return Path(self.path).resolve()


# ---------------------------------------------------------------------------
# PaperEvidenceClaim & Bundle
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PaperEvidenceClaim:
    """Validated traceable claim with full provenance."""

    id: str
    evidence_id: str
    evidence: Mapping[str, object]
    run_id: str
    run: Mapping[str, object]
    commit: str
    config: Mapping[str, object]
    dataset: str
    artifact: object
    statement: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValueError("claim id must be non-empty string")
        # further validation is lenient to allow tests to inspect


@dataclass(frozen=True, slots=True)
class PaperEvidenceBundle:
    """Machine-readable bundle of validated traceable claims."""

    claims: tuple[PaperEvidenceClaim, ...]
    location: PaperLocation
    project_id: str
    location_resolved: Path | None = None

    def __post_init__(self) -> None:
        # ensure claims is tuple
        if isinstance(self.claims, list):
            object.__setattr__(self, "claims", tuple(self.claims))  # type: ignore[attr-defined]
        if not isinstance(self.project_id, str) or not self.project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(self.location, PaperLocation):
            raise ValueError("location must be PaperLocation")

    # Backward compat aliases
    @property
    def location_path(self) -> Path | None:
        return self.location_resolved

    @property
    def citation_table(self) -> str:
        return self.to_table()

    @property
    def human_table(self) -> str:
        return self.to_table()

    @property
    def human_readable_table(self) -> str:
        return self.to_table()

    def to_dict(self) -> dict:
        """Machine-readable dict."""
        claims_list = []
        for c in self.claims:
            # Ensure config is serializable plain dict (deep thaw)
            cfg = _deep_thaw(c.config)
            if not isinstance(cfg, dict):
                try:
                    cfg = dict(cfg)  # type: ignore[arg-type]
                except Exception:
                    cfg = cfg  # type: ignore[assignment]
            # evidence and run as plain dict
            ev = _deep_thaw(c.evidence)
            if not isinstance(ev, dict):
                try:
                    ev = dict(ev)  # type: ignore[arg-type]
                except Exception:
                    ev = {}  # type: ignore[assignment]
            rn = _deep_thaw(c.run)
            if not isinstance(rn, dict):
                try:
                    rn = dict(rn)  # type: ignore[arg-type]
                except Exception:
                    rn = {}  # type: ignore[assignment]
            # thaw artifact as well
            art = _deep_thaw(c.artifact)
            entry: dict[str, object] = {
                "id": c.id,
                "claim_id": c.id,
                "evidence_id": c.evidence_id,
                "evidence": dict(ev) if isinstance(ev, dict) else ev,
                "run_id": c.run_id,
                "run": dict(rn) if isinstance(rn, dict) else rn,
                "commit": c.commit,
                "config": cfg,
                "dataset": c.dataset,
                "dataset_id": c.dataset,
                "artifact": art,
                "artifacts": art if isinstance(art, (list, tuple)) else [art] if art else [],
            }
            if c.statement is not None:
                entry["statement"] = c.statement
            claims_list.append(entry)
        return {
            "project_id": self.project_id,
            "location": str(self.location_resolved) if self.location_resolved is not None else str(self.location.path),
            "location_kind": self.location.kind,
            "location_path": str(self.location_resolved) if self.location_resolved is not None else str(self.location.path),
            "claims": claims_list,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)

    def machine_readable(self) -> dict:
        return self.to_dict()

    def as_dict(self) -> dict:
        return self.to_dict()

    def to_table(self) -> str:
        """Human-readable markdown citation/provenance table."""
        header = "| Claim | Evidence | Run | Commit | Config | Dataset | Artifact |"
        separator = "|---|---|---|---|---|---|---|"
        if not self.claims:
            return "\n".join([header, separator])
        rows = []
        for c in self.claims:
            # Evidence summary
            ev_str = c.evidence_id
            if isinstance(c.evidence, dict):
                doc = c.evidence.get("document_id") or c.evidence.get("doc_id") or ""
                if doc:
                    ev_str = f"{c.evidence_id} ({doc})"
            run_str = c.run_id
            commit_str = str(c.commit)[:12]
            # config short
            try:
                if isinstance(c.config, dict):
                    cfg_str = json.dumps(dict(c.config), sort_keys=True)
                else:
                    cfg_str = str(dict(c.config))  # type: ignore[arg-type]
            except Exception:
                cfg_str = str(c.config)
            if len(cfg_str) > 40:
                cfg_str = cfg_str[:37] + "..."
            dataset_str = str(c.dataset)
            if len(dataset_str) > 30:
                dataset_str = dataset_str[:27] + "..."
            if isinstance(c.artifact, (list, tuple)):
                art_str = ", ".join(str(x) for x in c.artifact)
            else:
                art_str = str(c.artifact)
            if len(art_str) > 30:
                art_str = art_str[:27] + "..."
            rows.append(f"| {c.id} | {ev_str} | {run_str} | {commit_str} | {cfg_str} | {dataset_str} | {art_str} |")
        return "\n".join([header, separator] + rows)

    def to_markdown(self) -> str:
        return self.to_table()

    def human_readable(self) -> str:
        return self.to_table()


# ---------------------------------------------------------------------------
# Service helpers for provenance extraction
# ---------------------------------------------------------------------------


def _extract_commit(payload: dict) -> str | None:
    for k in ("commit", "commit_sha", "commit_id", "git_commit", "git_sha", "sha"):
        v = payload.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _extract_config(payload: dict) -> object | None:
    for k in ("config", "experiment_config", "configuration", "params", "experiment_params"):
        if k in payload:
            v = payload[k]
            if v is not None:
                return v
    return None


def _extract_dataset(payload: dict) -> str | None:
    for k in ("dataset", "dataset_id", "dataset_identity", "dataset_revision", "dataset_ref", "dataset_name"):
        v = payload.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def _extract_artifact(payload: dict) -> object | None:
    for k in ("artifact", "artifacts", "artifact_path", "artifact_manifest", "artifact_ref", "artifacts_list"):
        if k in payload:
            v = payload[k]
            if v is None:
                continue
            if isinstance(v, (list, tuple)):
                if len(v) > 0:
                    # filter empty strings
                    filtered = [x for x in v if str(x).strip()]
                    if filtered:
                        return filtered
                    return v
                continue
            if isinstance(v, str):
                if v.strip():
                    return v.strip()
                continue
            if isinstance(v, dict) and v:
                return v
            if v:
                return v
    return None


def _is_traceable_payload(payload: dict) -> bool:
    # status must be completed/success etc.
    status_raw = payload.get("status")
    if status_raw is None:
        # Some events use "state" instead
        status_raw = payload.get("state")
    if status_raw is None:
        # no status at all -> not traceable (require explicit completed)
        return False
    status = str(status_raw).strip().lower()
    if status not in ("completed", "success", "finished", "succeeded", "done"):
        return False
    commit = _extract_commit(payload)
    config = _extract_config(payload)
    dataset = _extract_dataset(payload)
    artifact = _extract_artifact(payload)
    if not commit:
        return False
    if config is None:
        return False
    # if config is dict, require non-empty
    if isinstance(config, dict) and len(config) == 0:
        return False
    if isinstance(config, str) and not config.strip():
        return False
    if not dataset:
        return False
    if artifact is None:
        return False
    if isinstance(artifact, (list, tuple)) and len(artifact) == 0:
        return False
    if isinstance(artifact, str) and not artifact.strip():
        return False
    return True


# ---------------------------------------------------------------------------
# PaperEvidenceService
# ---------------------------------------------------------------------------


class PaperEvidenceService:
    """Build validated paper evidence bundles with traceable provenance."""

    def __init__(self, repository: ResearchRepository, git_root: Path | None = None) -> None:
        if not isinstance(repository, ResearchRepository):
            raise ValueError("repository must be ResearchRepository")
        self._repo = repository
        self._git_root = Path(git_root).resolve() if git_root is not None else None

    def _get_git_root(self) -> Path:
        if self._git_root is not None:
            return self._git_root
        # try discover from repo path
        try:
            return _discover_git_root(self._repo.path)
        except Exception:
            pass
        # try cwd
        try:
            return _discover_git_root(Path.cwd())
        except Exception as exc:
            raise ValueError("git root not found — not a git repository") from exc

    def _validate_location(self, location: PaperLocation, git_root: Path) -> Path:
        if not isinstance(location, PaperLocation):
            raise ValueError("location must be PaperLocation")
        if location.kind == "in_repo":
            # resolve relative to git_root, must be inside
            if location.path.is_absolute():
                target = location.path.resolve()
            else:
                target = (git_root / location.path).resolve()
            try:
                target.relative_to(git_root.resolve())
            except ValueError as exc:
                raise ValueError(f"in_repo path must be inside git repository: {location.path} resolves to {target} not inside {git_root}") from exc
            # Also reject traversal that escapes via .. that still somehow inside? relative_to already handles
            # No existence check for in_repo (paper directory may be created later)
            return target
        elif location.kind == "separate_repo":
            p = Path(location.path)
            if not p.exists():
                raise ValueError(f"separate_repo path does not exist: {p}")
            if not (p / ".git").exists():
                raise ValueError(f"separate_repo path is not a git repository: {p}")
            return p.resolve()
        elif location.kind == "existing_path":
            p = Path(location.path)
            if not p.exists():
                raise ValueError(f"existing_path does not exist: {p}")
            return p.resolve()
        else:
            raise ValueError(f"invalid location kind: {location.kind}")

    def build_bundle(self, project_id: str, location: PaperLocation) -> PaperEvidenceBundle:
        if not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("project_id must be non-empty string")
        if not isinstance(location, PaperLocation):
            raise ValueError("location must be PaperLocation")
        pid = project_id.strip()
        git_root = self._get_git_root()
        resolved = self._validate_location(location, git_root)

        # Load events for project
        try:
            events = self._repo.events(pid)
        except Exception:
            events = []

        # Collect claims
        claims_map: dict[str, dict] = {}
        claims_statement: dict[str, str | None] = {}
        for ev in events:
            if ev.event_type == "claim.recorded":
                try:
                    cid = str(ev.payload.get("claim_id", "")).strip()  # type: ignore[attr-defined]
                except Exception:
                    continue
                if not cid:
                    continue
                # payload as dict for claim (deep thaw to plain types)
                try:
                    payload_dict = _deep_thaw(ev.payload)  # type: ignore[arg-type]
                    assert isinstance(payload_dict, dict)
                except Exception:
                    payload_dict = {}
                claims_map[cid] = payload_dict
                stmt = payload_dict.get("statement") or payload_dict.get("text") or payload_dict.get("title")
                if isinstance(stmt, str):
                    claims_statement[cid] = stmt
                else:
                    claims_statement[cid] = None

        # Collect evidences
        evidences_map: dict[str, dict] = {}  # evidence_id -> payload dict with claim_id
        claim_to_evidences: dict[str, list[str]] = {}
        for ev in events:
            if ev.event_type == "evidence.attached":
                try:
                    payload_dict = _deep_thaw(ev.payload)  # type: ignore[arg-type]
                    assert isinstance(payload_dict, dict)
                except Exception:
                    continue
                eid = str(payload_dict.get("evidence_id", "")).strip()
                cid = str(payload_dict.get("claim_id", "")).strip()
                if not eid:
                    continue
                evidences_map[eid] = payload_dict
                if cid:
                    claim_to_evidences.setdefault(cid, []).append(eid)

        # Validated set
        validated_evidence_ids: set[str] = set()
        validated_claims_from_events: set[str] = set()
        for ev in events:
            if ev.event_type == "evidence.validated":
                try:
                    payload_dict = _deep_thaw(ev.payload)  # type: ignore[attr-defined]
                    assert isinstance(payload_dict, dict)
                except Exception:
                    continue
                eid = str(payload_dict.get("evidence_id", "")).strip()
                if not eid:
                    continue
                validated_evidence_ids.add(eid)
                cid = str(payload_dict.get("claim_id", "")).strip()
                if cid:
                    validated_claims_from_events.add(cid)
                else:
                    # fallback via evidences_map
                    ev_payload = evidences_map.get(eid)
                    if ev_payload:
                        c2 = str(ev_payload.get("claim_id", "")).strip()
                        if c2:
                            validated_claims_from_events.add(c2)
            elif ev.event_type == "evidence.validation_proposed":
                # Not validated yet, ignore unless followed by validated
                continue

        # Also consider evidences where validated via evidence_id mapping
        validated_claims: set[str] = set()
        for eid in validated_evidence_ids:
            ep = evidences_map.get(eid)
            if ep:
                cid = str(ep.get("claim_id", "")).strip()
                if cid:
                    validated_claims.add(cid)
        # Add those directly from validated payload claim_id
        validated_claims.update(validated_claims_from_events)

        # Collect traceable runs
        traceable_runs_by_claim: dict[str, dict] = {}
        # Also keep evidence_id -> claim mapping for runs linked via evidence
        evidence_to_claim: dict[str, str] = {}
        for eid, ep in evidences_map.items():
            cid_ev = str(ep.get("claim_id", "")).strip()
            if cid_ev:
                evidence_to_claim[eid] = cid_ev

        for ev in events:
            if not ev.event_type.startswith("run."):
                continue
            try:
                payload_dict = _deep_thaw(ev.payload)  # type: ignore[arg-type]
                assert isinstance(payload_dict, dict)
            except Exception:
                continue
            if not _is_traceable_payload(payload_dict):
                continue
            # need link to claim
            link_claim = None
            for key in ("claim_id", "claimId", "claim", "claimID", "claim_ref"):
                v = payload_dict.get(key)
                if isinstance(v, str) and v.strip():
                    link_claim = v.strip()
                    break
            link_evidence = None
            for key in ("evidence_id", "evidenceId", "evidence", "evidence_ref"):
                v = payload_dict.get(key)
                if isinstance(v, str) and v.strip():
                    link_evidence = v.strip()
                    break
            target_claim: str | None = None
            if link_claim:
                target_claim = link_claim
            elif link_evidence:
                # map evidence to claim
                target_claim = evidence_to_claim.get(link_evidence)
                if target_claim is None:
                    # fallback: try payload claim_id on evidence
                    for ev2 in events:
                        if ev2.event_type == "evidence.attached":
                            try:
                                pd2 = _deep_thaw(ev2.payload)  # type: ignore[arg-type]
                                assert isinstance(pd2, dict)
                            except Exception:
                                continue
                            if str(pd2.get("evidence_id", "")).strip() == link_evidence:
                                c = str(pd2.get("claim_id", "")).strip()
                                if c:
                                    target_claim = c
                                    break
            else:
                # No explicit link — cannot attribute to a claim, skip
                # We intentionally do NOT fallback to project-level to avoid mixing claims
                continue
            if target_claim:
                # Only store if not already stored? Keep first traceable. If multiple, keep last? deterministic first.
                if target_claim not in traceable_runs_by_claim:
                    traceable_runs_by_claim[target_claim] = payload_dict
                else:
                    # keep existing, or overwrite? Keep first to be deterministic
                    pass

        # Final filtering: validated AND traceable
        final_claim_ids = sorted(validated_claims.intersection(traceable_runs_by_claim.keys()))

        claims: list[PaperEvidenceClaim] = []
        for cid in final_claim_ids:
            # pick evidence: first validated evidence for this claim
            evidences_for_claim = claim_to_evidences.get(cid, [])
            chosen_eid: str | None = None
            chosen_ev_payload: dict | None = None
            for eid in evidences_for_claim:
                if eid in validated_evidence_ids:
                    chosen_eid = eid
                    chosen_ev_payload = evidences_map.get(eid)
                    break
            if chosen_eid is None or chosen_ev_payload is None:
                # fallback: find any validated for this claim via evidence.validated payload
                for eid in validated_evidence_ids:
                    ep = evidences_map.get(eid)
                    if ep and str(ep.get("claim_id", "")).strip() == cid:
                        chosen_eid = eid
                        chosen_ev_payload = ep
                        break
                if chosen_eid is None:
                    continue
            run_payload = traceable_runs_by_claim.get(cid)
            if run_payload is None:
                continue
            # Extract provenance
            commit = _extract_commit(run_payload)
            config = _extract_config(run_payload)
            dataset = _extract_dataset(run_payload)
            artifact = _extract_artifact(run_payload)
            # Must all be present (already checked traceable, but double-check)
            if not commit or config is None or not dataset or artifact is None:
                continue
            # run_id
            run_id = str(run_payload.get("run_id") or run_payload.get("runId") or run_payload.get("id") or "run")
            # evidence mapping as plain dict (deep thaw)
            ev_dict = _deep_thaw(chosen_ev_payload) if isinstance(chosen_ev_payload, dict) else {}
            if not isinstance(ev_dict, dict):
                ev_dict = {}
            # run dict
            rn_dict = _deep_thaw(run_payload) if isinstance(run_payload, dict) else {}
            if not isinstance(rn_dict, dict):
                rn_dict = {}
            # config as mapping (deep thaw if needed)
            cfg_thawed = _deep_thaw(config)
            cfg_mapping: Mapping[str, object]
            if isinstance(cfg_thawed, dict):
                cfg_mapping = cfg_thawed  # type: ignore[assignment]
            elif isinstance(config, dict):
                cfg_mapping = config
            else:
                # wrap string config as dict
                cfg_mapping = {"value": cfg_thawed}  # type: ignore[dict-item]
            # dataset already str
            # artifact may be list or str — keep as is
            # statement
            stmt = claims_statement.get(cid)
            claim_obj = PaperEvidenceClaim(
                id=cid,
                evidence_id=chosen_eid,
                evidence=ev_dict,  # type: ignore[arg-type]
                run_id=run_id,
                run=rn_dict,  # type: ignore[arg-type]
                commit=commit,
                config=cfg_mapping,  # type: ignore[arg-type]
                dataset=dataset,
                artifact=artifact,
                statement=stmt,
            )
            claims.append(claim_obj)

        # Sort claims by id for determinism (already sorted)
        claims_tuple = tuple(sorted(claims, key=lambda c: c.id))

        return PaperEvidenceBundle(
            claims=claims_tuple,
            location=location,
            project_id=pid,
            location_resolved=resolved,
        )
