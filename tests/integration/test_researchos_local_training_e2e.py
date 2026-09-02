"""A real local training smoke test: scheduler -> subprocess -> artifacts.

This deliberately trains a tiny deterministic linear model so CI proves the
ResearchOS runner boundary without downloading a foundation model or requiring
a GPU.  Production experiment commands use the same LocalRunner path.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from researchos.db.repository import ResearchRepository
from researchos.domain.events import ActorRef, ResearchEvent
from researchos.experiments.identity import RunInputs
from researchos.experiments.scheduler import ExperimentPlan, ExperimentScheduler
from researchos.runners.base import RunRequest
from researchos.runners.local import LocalRunner


def test_local_training_runs_end_to_end_and_persists_artifact(tmp_path: Path) -> None:
    project_id = "e2e-training"
    run_id = "toy-linear-v1"
    worktree = tmp_path / "hypothesis-worktree"
    run_dir = tmp_path / ".researchos" / "runs" / run_id
    worktree.mkdir()

    repository = ResearchRepository(tmp_path / ".researchos" / "research.db")
    repository.initialize()
    repository.append(
        ResearchEvent.create(
            project_id,
            "project.created",
            {"question": "Can a toy linear model fit y=2x?", "primary_session_id": "research-primary"},
            ActorRef(kind="desktop", id="e2e"),
        )
    )

    trainer = worktree / "train.py"
    trainer.write_text(
        "import json, pathlib\n"
        "run_dir = pathlib.Path(__import__('sys').argv[1])\n"
        "run_dir.mkdir(parents=True, exist_ok=True)\n"
        "weight = sum(x * (2*x) for x in range(1, 5)) / sum(x*x for x in range(1, 5))\n"
        "artifact = run_dir / 'model.json'\n"
        "artifact.write_text(json.dumps({'weight': weight}), encoding='utf-8')\n"
        "result = {'schema_version': 1, 'status': 'completed', 'metrics': {'mse': 0.0}, 'artifacts': [{'path': 'model.json'}], 'checkpoint': None, 'started_at': '2026-01-01T00:00:00+00:00', 'finished_at': '2026-01-01T00:00:01+00:00', 'runtime_seconds': 1.0, 'cost': None, 'provenance': None}\n"
        "(run_dir / 'result.json').write_text(json.dumps(result), encoding='utf-8')\n"
        "print('trained weight', weight, flush=True)\n",
        encoding="utf-8",
    )

    inputs = RunInputs(
        commit="e2e",
        manifest_hash="toy-manifest",
        config={"epochs": 1},
        dataset_id="toy-y-equals-2x",
        seed=0,
        runner="local",
        environment_hash="test",
    )
    request = RunRequest(
        run_id=run_id,
        project_id=project_id,
        session_id="research-primary",
        worktree=worktree,
        run_dir=run_dir,
        argv=[sys.executable, str(trainer), str(run_dir)],
        inputs=inputs,
        environment={},
    )
    plan = ExperimentPlan("exp-toy-linear", "hyp-toy", 1, "local", request, inputs)

    scheduled = ExperimentScheduler(repository, {"local": LocalRunner()}).enqueue(plan)
    assert scheduled.status == "started"
    assert scheduled.handle is not None
    result = scheduled.handle.wait(timeout=20)

    assert result.status == "completed"
    assert result.metrics == {"mse": 0.0}
    assert json.loads((run_dir / "model.json").read_text(encoding="utf-8")) == {"weight": 2.0}
    assert "trained weight 2.0" in (run_dir / "stdout.log").read_text(encoding="utf-8")
    assert (run_dir / "environment.json").exists()
    assert {event.event_type for event in repository.events(project_id)} >= {"project.created", "run.queued", "run.started"}
