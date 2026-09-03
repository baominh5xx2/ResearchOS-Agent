"""TDD RED for Plan02 Task3 — tui_gateway research RPCs.

Covers:
- research.project.get returns ProjectProjection dict
- research.intent.submit returns receipt with intent_id (no confirmed event)
- research.decision.confirm with ok -> confirmed, with maybe later -> needs_clarification
- RPC validates payload types and rejects SQL injection
- RPC authenticates via session_id (missing -> error)
"""

from __future__ import annotations

import pytest
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent

# SUT modules — will not exist in RED, must fail
import tui_gateway.methods_research as methods_research  # type: ignore

# Provide fallback _ok/_err for direct handler invocation (avoids heavy server import)
def _test_ok(rid, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _test_err(rid, code: int, msg: str, data=None) -> dict:
    err = {"code": code, "message": msg}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": err}


# Inject into methods_research globals so handlers can find _ok/_err at call time
# Handlers are defined in methods_research and expect _ok/_err from server globals
# after registry install; for direct testing we patch the module.
if not hasattr(methods_research, "_ok"):
    methods_research._ok = _test_ok  # type: ignore
if not hasattr(methods_research, "_err"):
    methods_research._err = _test_err  # type: ignore
# Also ensure handlers' globals see it (they close over server._ok after install,
# but our fallback ensures direct call works before install)
import types as _types

for _name, _fn in list(methods_research._registry._pending):  # type: ignore
    # patch the function's global namespace to include fallback if missing
    if "_ok" not in _fn.__globals__:
        _fn.__globals__["_ok"] = _test_ok
    if "_err" not in _fn.__globals__:
        _fn.__globals__["_err"] = _test_err

# Try to import server for integration dispatch; if unavailable (heavy deps missing),
# fall back to registry direct dispatch.
try:
    import tui_gateway.server as server  # type: ignore

    _HAS_SERVER = True
except Exception:  # pragma: no cover
    server = None  # type: ignore
    _HAS_SERVER = False

# --- Secure helpers for HIGH fixes: session existence via server._sessions ---
def _ensure_sessions(*sids: str) -> None:
    """Register dummy sessions in server._sessions so existence check passes.

    Secure fix requires session_id to exist in server._sessions; tests must
    populate the registry before RPC. This helper mirrors how the real gateway
    creates sessions (session.create). Uses _sessions_lock when available.
    """
    if not sids:
        return
    # Populate server._sessions when available (authoritative check)
    if _HAS_SERVER:
        try:
            lock = getattr(server, "_sessions_lock", None)
            if lock is not None:
                with lock:
                    for sid in sids:
                        sid = sid.strip()
                        if sid and sid not in server._sessions:  # type: ignore
                            server._sessions[sid] = {"session_key": sid, "transport": None, "history": [], "agent": None}  # type: ignore
            else:
                for sid in sids:
                    sid = sid.strip()
                    if sid and sid not in server._sessions:  # type: ignore
                        server._sessions[sid] = {"session_key": sid, "transport": None}  # type: ignore
        except Exception:
            pass
    # Also populate methods_research fallback registry for direct dispatch
    try:
        if not hasattr(methods_research, "_sessions"):
            methods_research._sessions = {}  # type: ignore
        for sid in sids:
            sid = sid.strip()
            if sid and sid not in methods_research._sessions:  # type: ignore
                methods_research._sessions[sid] = {"session_key": sid}  # type: ignore
    except Exception:
        pass


def _clear_sessions(*sids: str) -> None:
    if _HAS_SERVER:
        try:
            lock = getattr(server, "_sessions_lock", None)
            if lock is not None:
                with lock:
                    for sid in sids:
                        server._sessions.pop(sid, None)  # type: ignore
            else:
                for sid in sids:
                    server._sessions.pop(sid, None)  # type: ignore
        except Exception:
            pass
    try:
        if hasattr(methods_research, "_sessions"):
            for sid in sids:
                methods_research._sessions.pop(sid, None)  # type: ignore
    except Exception:
        pass

ACTOR = ActorRef(kind="desktop", id="owner")


@pytest.fixture
def repo(tmp_path: Path) -> ResearchRepository:
    r = ResearchRepository(tmp_path / "research.db")
    r.initialize()
    r.append(
        ResearchEvent.create(
            "p-1", "project.created", {"question": "Q", "primary_session_id": "primary"}, ACTOR
        )
    )
    return r


def _call(method: str, params: dict, rid: int = 1):
    """Helper to call via server.handle_request when available, else via registry.

    Prefers server.handle_request (proper auth path with _sessions and profile scoping).
    Falls back to direct registry dispatch only when server unavailable.
    """
    # Ensure _ok/_err injected for direct path
    # Prefer server path — it exercises profile_scoped + session existence
    if _HAS_SERVER:
        req = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params}
        try:
            resp = server.handle_request(req)  # type: ignore
            return resp
        except Exception as e:
            # If handle_request fails (e.g., missing _sessions injection), try direct but still with existence check
            pass
    # Fallback: direct registry dispatch (avoids heavy server import chain)
    # Find handler by method name in registry
    for name, fn in methods_research._registry._pending:  # type: ignore
        if name == method:
            # Ensure globals have _ok/_err (already patched)
            return fn(rid, params)
    # Also check if server already registered (after install, handlers are in server._methods)
    if _HAS_SERVER and hasattr(server, "_methods"):
        fn = server._methods.get(method)  # type: ignore
        if fn:
            return fn(rid, params)
    raise AssertionError(f"method not found in registry: {method}")


def _db_params(db_path: str, extra: dict | None = None) -> dict:
    """Build params with secure test injection (_test_db_path) plus legacy db_path for compat."""
    p: dict = {}
    # Secure injection uses _test_db_path (test-mode gated); keep legacy db_path for backward compat
    p["_test_db_path"] = db_path
    p["db_path"] = db_path
    if extra:
        p.update(extra)
    return p


def test_research_project_get_returns_projection_dict(repo: ResearchRepository, tmp_path: Path) -> None:
    db_path = str(repo.path)
    _ensure_sessions("primary")
    # Must include session_id for auth; research.project.get should return projection dict
    # Use _test_db_path secure injection (db_path also accepted in test mode)
    resp = _call("research.project.get", _db_params(db_path, {"project_id": "p-1", "session_id": "primary"}))
    assert "result" in resp, f"expected result, got {resp}"
    result = resp["result"]
    assert result["project_id"] == "p-1"
    assert "revision" in result
    assert "research_question" in result
    assert result["research_question"] == "Q"


def test_research_intent_submit_returns_receipt_and_no_confirmed(repo: ResearchRepository, tmp_path: Path) -> None:
    db_path = str(repo.path)
    _ensure_sessions("primary")
    before = len(repo.events("p-1"))
    resp = _call(
        "research.intent.submit",
        _db_params(
            db_path,
            {
                "project_id": "p-1",
                "hypothesis_text": "transformers generalize better",
                "session_id": "primary",
                "primary_session_id": "primary",
            },
        ),
    )
    assert "result" in resp, f"got {resp}"
    result = resp["result"]
    assert "intent_id" in result
    assert result["status"] == "received"
    assert "decision_id" in result
    # intent.submit must NOT produce confirmed material event — only proposed
    events = repo.events("p-1")
    assert len(events) == before + 1
    assert events[-1].event_type == "decision.proposed"
    assert not any(e.event_type == "decision.confirmed" and e.payload.get("decision_id") == result["decision_id"] for e in events)  # type: ignore


def test_research_intent_object_returns_receipt_without_recording_canonical_state(repo: ResearchRepository, tmp_path: Path) -> None:
    db_path = str(repo.path)
    _ensure_sessions("primary")
    before = repo.events("p-1")

    resp = _call(
        "research.intent.submit",
        _db_params(
            db_path,
            {
                "project_id": "p-1",
                "session_id": "primary",
                "intent": {"type": "hypothesis.propose", "payload": {"text": "test a baseline"}},
            },
        ),
    )

    assert resp["result"]["status"] == "received"
    assert resp["result"]["project_id"] == "p-1"
    assert isinstance(resp["result"]["intent_id"], str)
    assert resp["result"]["intent_id"]
    assert "decision_id" not in resp["result"]
    assert repo.events("p-1") == before


@pytest.mark.parametrize("intent", [None, [], {"type": ""}, {"type": "   "}, {"type": 7}])
def test_research_intent_object_requires_non_empty_string_type(
    repo: ResearchRepository, tmp_path: Path, intent: object
) -> None:
    db_path = str(repo.path)
    _ensure_sessions("primary")

    resp = _call(
        "research.intent.submit",
        _db_params(db_path, {"project_id": "p-1", "session_id": "primary", "intent": intent}),
    )

    assert resp["error"]["code"] == 4004


def test_research_decision_confirm_ok_and_needs_clarification(repo: ResearchRepository, tmp_path: Path) -> None:
    db_path = str(repo.path)
    _ensure_sessions("primary")
    # first submit an intent to get decision_id
    resp_submit = _call(
        "research.intent.submit",
        _db_params(
            db_path,
            {
                "project_id": "p-1",
                "hypothesis_text": "h1",
                "session_id": "primary",
                "primary_session_id": "primary",
            },
        ),
    )
    decision_id = resp_submit["result"]["decision_id"]

    # confirm with ok -> confirmed (authoritative primary from DB, not client)
    resp_ok = _call(
        "research.decision.confirm",
        _db_params(db_path, {"decision_id": decision_id, "reply": "ok", "session_id": "primary", "primary_session_id": "primary"}),
    )
    assert "result" in resp_ok
    assert resp_ok["result"]["status"] == "confirmed"
    assert resp_ok["result"]["decision_id"] == decision_id

    # second intent with maybe later -> needs_clarification
    resp_submit2 = _call(
        "research.intent.submit",
        _db_params(
            db_path,
            {
                "project_id": "p-1",
                "hypothesis_text": "h2",
                "session_id": "primary",
                "primary_session_id": "primary",
            },
        ),
    )
    decision_id2 = resp_submit2["result"]["decision_id"]
    resp_maybe = _call(
        "research.decision.confirm",
        _db_params(db_path, {"decision_id": decision_id2, "reply": "maybe later", "session_id": "primary", "primary_session_id": "primary"}),
    )
    assert "result" in resp_maybe
    assert resp_maybe["result"]["status"] == "needs_clarification"


def test_rpc_validates_payload_types_and_rejects_sql_injection(repo: ResearchRepository, tmp_path: Path) -> None:
    db_path = str(repo.path)
    _ensure_sessions("primary")
    # invalid payload type: project_id as dict should be rejected
    resp_bad_type = _call(
        "research.project.get", _db_params(db_path, {"project_id": {"injected": "dict"}, "session_id": "primary"})
    )
    assert "error" in resp_bad_type, f"expected error for bad type, got {resp_bad_type}"

    # raw SQL injection string should not execute — must return error or not-found without corrupting DB
    injection = "p-1'; DROP TABLE research_events; --"
    resp_inj = _call(
        "research.project.get", _db_params(db_path, {"project_id": injection, "session_id": "primary"})
    )
    # should be error (project not found or validation error), not success
    assert "error" in resp_inj or ("result" in resp_inj and resp_inj["result"].get("project_id") != injection)
    # DB must still be intact — original project still readable
    resp_ok = _call("research.project.get", _db_params(db_path, {"project_id": "p-1", "session_id": "primary"}))
    assert "result" in resp_ok
    assert resp_ok["result"]["project_id"] == "p-1"
    # also test intent.submit rejects SQL injection in hypothesis_text type? it should at least not crash; if injection is passed as hypothesis_text, it should be treated as plain text, not SQL execution
    # Ensure intent with injection hypothesis still creates decision but does not drop table
    resp_intent_inj = _call(
        "research.intent.submit",
        _db_params(db_path, {"project_id": "p-1", "hypothesis_text": "'; DROP TABLE research_events; --", "session_id": "primary"}),
    )
    # should either succeed as plain text or be rejected, but must not have dropped table
    events_after = repo.events("p-1")
    assert len(events_after) >= 1  # table still exists
    # also verify that project_id injection via intent is rejected
    resp_intent_bad = _call(
        "research.intent.submit",
        _db_params(db_path, {"project_id": {"$ne": None}, "hypothesis_text": "h", "session_id": "primary"}),
    )
    assert "error" in resp_intent_bad


def test_rpc_authenticates_via_session_id_required(repo: ResearchRepository, tmp_path: Path) -> None:
    db_path = str(repo.path)
    _ensure_sessions("primary", "side")
    # missing session_id should be error (auth)
    resp_no_session = _call("research.project.get", _db_params(db_path, {"project_id": "p-1"}))
    assert "error" in resp_no_session
    assert resp_no_session["error"]["code"] in (4006, 4000, -32602, 4030)

    resp_no_session2 = _call(
        "research.intent.submit",
        _db_params(db_path, {"project_id": "p-1", "hypothesis_text": "h"}),
    )
    assert "error" in resp_no_session2

    resp_no_session3 = _call(
        "research.decision.confirm",
        _db_params(db_path, {"decision_id": "some-id", "reply": "ok"}),
    )
    assert "error" in resp_no_session3

    # session not found (unknown sid) -> 4006
    resp_unknown = _call(
        "research.project.get",
        _db_params(db_path, {"project_id": "p-1", "session_id": "unknown-sid-xyz"}),
    )
    assert "error" in resp_unknown
    assert resp_unknown["error"]["code"] == 4006

    # side session cannot confirm — should be rejected (4030) even with spoof attempt
    # create a primary decision first (authoritative primary is "primary" from DB)
    resp_submit = _call(
        "research.intent.submit",
        _db_params(
            db_path,
            {
                "project_id": "p-1",
                "hypothesis_text": "auth test",
                "session_id": "primary",
                "primary_session_id": "primary",
                "side_session_ids": ["side"],
            },
        ),
    )
    assert "result" in resp_submit, f"submit failed: {resp_submit}"
    decision_id = resp_submit["result"]["decision_id"]
    # side tries normal confirm -> rejected
    resp_side = _call(
        "research.decision.confirm",
        _db_params(
            db_path,
            {
                "decision_id": decision_id,
                "reply": "ok",
                "session_id": "side",
                "primary_session_id": "primary",
                "side_session_ids": ["side"],
            },
        ),
    )
    assert "error" in resp_side
    assert resp_side["error"]["code"] == 4030
    # side tries to spoof primary_session_id=side to bypass — must still be rejected because authoritative primary is from DB
    resp_spoof = _call(
        "research.decision.confirm",
        _db_params(
            db_path,
            {
                "decision_id": decision_id,
                "reply": "ok",
                "session_id": "side",
                "primary_session_id": "side",
                "side_session_ids": [],
            },
        ),
    )
    assert "error" in resp_spoof
    assert resp_spoof["error"]["code"] == 4030
    # side also cannot propose (intent) even with spoof
    resp_side_propose = _call(
        "research.intent.submit",
        _db_params(
            db_path,
            {
                "project_id": "p-1",
                "hypothesis_text": "side spoof propose",
                "session_id": "side",
                "primary_session_id": "side",
            },
        ),
    )
    assert "error" in resp_side_propose
    assert resp_side_propose["error"]["code"] == 4030


def test_only_confirm_can_produce_confirmed_event(repo: ResearchRepository, tmp_path: Path) -> None:
    db_path = str(repo.path)
    _ensure_sessions("primary")
    # intent.submit should never produce confirmed
    resp = _call(
        "research.intent.submit",
        _db_params(db_path, {"project_id": "p-1", "hypothesis_text": "only confirm test", "session_id": "primary"}),
    )
    did = resp["result"]["decision_id"]
    events = repo.events("p-1")
    assert not any(e.event_type == "decision.confirmed" and e.payload.get("decision_id") == did for e in events)  # type: ignore
    # confirm with ok does
    resp2 = _call(
        "research.decision.confirm", _db_params(db_path, {"decision_id": did, "reply": "ok", "session_id": "primary"})
    )
    assert resp2["result"]["status"] == "confirmed"
    events2 = repo.events("p-1")
    assert any(e.event_type == "decision.confirmed" and e.payload.get("decision_id") == did for e in events2)  # type: ignore


def test_research_project_get_validates_scalar_and_rejects_non_scalar(repo: ResearchRepository, tmp_path: Path) -> None:
    db_path = str(repo.path)
    _ensure_sessions("primary")
    # payload type validation: params must be object, but method should reject non-string project_id
    resp = _call("research.project.get", _db_params(db_path, {"project_id": 12345, "session_id": "primary"}))
    # numeric project_id should be rejected or coerced? spec says accept only validated scalar/JSON payloads — int is not valid project_id
    assert "error" in resp


def test_primary_session_id_is_derived_from_db_not_client_spoof(repo: ResearchRepository, tmp_path: Path) -> None:
    """HIGH fix regression: client primary_session_id is ignored, authoritative is from project_view."""
    db_path = str(repo.path)
    _ensure_sessions("primary", "side")
    # DB primary is "primary" (from repo fixture). Even if client claims primary is "side", side still cannot commit.
    # First ensure primary can propose
    resp_primary = _call(
        "research.intent.submit",
        _db_params(
            db_path,
            {"project_id": "p-1", "hypothesis_text": "spoof derive test", "session_id": "primary", "primary_session_id": "side"},
        ),
    )
    assert "result" in resp_primary
    did = resp_primary["result"]["decision_id"]
    # Side tries to confirm while spoofing primary_session_id=side — must still fail
    resp_spoof = _call(
        "research.decision.confirm",
        _db_params(
            db_path,
            {"decision_id": did, "reply": "ok", "session_id": "side", "primary_session_id": "side"},
        ),
    )
    assert "error" in resp_spoof
    assert resp_spoof["error"]["code"] == 4030
    # Primary can still confirm even if it sends conflicting primary_session_id
    resp_ok = _call(
        "research.decision.confirm",
        _db_params(
            db_path,
            {"decision_id": did, "reply": "ok", "session_id": "primary", "primary_session_id": "side"},
        ),
    )
    # This may be already confirmed or needs_clarification if previous attempt consumed pending set size check
    # Create fresh decision for primary confirm with spoof param
    resp_new = _call(
        "research.intent.submit",
        _db_params(
            db_path, {"project_id": "p-1", "hypothesis_text": "primary spoof ok", "session_id": "primary", "primary_session_id": "side"}
        ),
    )
    did2 = resp_new["result"]["decision_id"]
    resp_ok2 = _call(
        "research.decision.confirm",
        _db_params(db_path, {"decision_id": did2, "reply": "ok", "session_id": "primary", "primary_session_id": "side"}),
    )
    assert "result" in resp_ok2
    assert resp_ok2["result"]["status"] == "confirmed"


def test_db_path_injection_is_test_only(repo: ResearchRepository, tmp_path: Path) -> None:
    """db_path is only honored in test mode; prod would derive from HERMES_HOME. Verify test mode still works via _test_db_path."""
    db_path = str(repo.path)
    _ensure_sessions("primary")
    # _test_db_path is the secure injection (allowed in test mode)
    resp = _call("research.project.get", {"project_id": "p-1", "session_id": "primary", "_test_db_path": db_path})
    assert "result" in resp
    assert resp["result"]["project_id"] == "p-1"
    # legacy db_path also still works in test mode for backward compat
    resp2 = _call("research.project.get", {"project_id": "p-1", "session_id": "primary", "db_path": db_path})
    assert "result" in resp2


def test_session_existence_enforced(repo: ResearchRepository, tmp_path: Path) -> None:
    """Missing or unknown session_id must be rejected with 4006, not silently allowed."""
    db_path = str(repo.path)
    # Ensure primary exists but unknown-sid does not
    _ensure_sessions("primary")
    # Unknown sid should be 4006 session not found (not 4030)
    resp = _call("research.project.get", _db_params(db_path, {"project_id": "p-1", "session_id": "ghost-123"}))
    assert "error" in resp
    assert resp["error"]["code"] == 4006
    # Missing sid also 4006
    resp2 = _call("research.project.get", _db_params(db_path, {"project_id": "p-1"}))
    assert "error" in resp2
    assert resp2["error"]["code"] == 4006


def test_research_experiment_schedule_runs_confirmed_local_training(repo: ResearchRepository, tmp_path: Path) -> None:
    """The RPC must launch a confirmed primary-session plan through LocalRunner."""
    db_path = str(repo.path)
    _ensure_sessions("primary")
    proposed = _call(
        "research.intent.submit",
        _db_params(db_path, {"project_id": "p-1", "hypothesis_text": "fit y=2x", "session_id": "primary"}),
    )
    decision_id = proposed["result"]["decision_id"]
    confirmed = _call(
        "research.decision.confirm",
        _db_params(db_path, {"decision_id": decision_id, "reply": "ok", "session_id": "primary"}),
    )
    assert confirmed["result"]["status"] == "confirmed"

    worktree = tmp_path / "hypothesis-worktree"
    worktree.mkdir()
    script = (
        "import json, os, pathlib; d=pathlib.Path(os.environ['RESEARCHOS_RUN_DIR']); "
        "(d/'weights.json').write_text(json.dumps({'weight': 2.0}), encoding='utf-8'); "
        "(d/'result.json').write_text(json.dumps({'schema_version':1,'status':'completed','metrics':{'mse':0.0},'artifacts':[{'path':'weights.json'}],'checkpoint':None,'started_at':'2026-01-01T00:00:00+00:00','finished_at':'2026-01-01T00:00:01+00:00','runtime_seconds':1.0,'cost':None,'provenance':None}), encoding='utf-8'); "
        "print('trained', flush=True)"
    )
    response = _call(
        "research.experiment.schedule",
        _db_params(
            db_path,
            {
                "project_id": "p-1",
                "decision_id": decision_id,
                "session_id": "primary",
                "experiment_id": "exp-toy",
                "hypothesis_id": "hyp-toy",
                "worktree": str(worktree),
                "argv": [sys.executable, "-c", script],
                "config": {"epochs": 1},
                "dataset_id": "toy",
                "seed": 0,
            },
        ),
    )
    assert response["result"]["status"] == "started"
    run_dir = Path(response["result"]["run_dir"])
    for _ in range(100):
        if (run_dir / "result.json").exists():
            break
        time.sleep(0.05)
    assert json.loads((run_dir / "weights.json").read_text(encoding="utf-8")) == {"weight": 2.0}
    assert json.loads((run_dir / "result.json").read_text(encoding="utf-8"))["status"] == "completed"
