"""Background runs: progress, results, failures and cancellation."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from Terminal.gui import runs as runs_module
from Terminal.gui.models import RunStatus
from Terminal.solvers import PipelineStage, StageOutcome
from tests.Terminal.gui.conftest import ALVRJ, HARPOON, wait_for_run
from YAADO_Core.Foundation.cancellation import CancelToken
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig


def _start(client: TestClient, vehicle: str, *stages: tuple[str, dict[str, str]]) -> RunStatus:
    body = {"vehicle_id": vehicle, "stages": [{"solver_id": s, "params": p} for s, p in stages]}
    response = client.post("/api/run", json=body)
    assert response.status_code == 202, response.text
    return RunStatus.model_validate(response.json())


def test_pipeline_runs_in_order_and_saves_logs(client: TestClient, workspace: Path) -> None:
    assert client.get("/api/run").json() is None
    _start(
        client,
        ALVRJ,
        ("barrowman_stability", {"mach": "0.5"}),
        ("bates_grain", {}),
    )
    status = wait_for_run(client)
    assert status.state == "finished"
    assert [s.state for s in status.stages] == ["finished", "finished"]
    first, second = status.stages
    assert first.finished_at is not None
    assert second.started_at is not None
    assert first.finished_at <= second.started_at
    assert first.log_id is not None
    detail = client.get("/api/flightlog", params={"id": first.log_id}).json()
    assert next(m["value"] for m in detail["metrics"] if m["name"] == "mach") == 0.5
    assert (workspace / "FlightLogs" / first.log_id / "results.json").is_file()


def test_a_failed_stage_reports_why_and_the_next_one_runs(client: TestClient) -> None:
    _start(client, HARPOON, ("heiser_pratt_cycle", {}), ("barrowman_stability", {}))
    status = wait_for_run(client)
    assert status.state == "failed"
    assert [s.state for s in status.stages] == ["failed", "finished"]
    assert "ramjet" in (status.stages[0].error or "").lower()


def test_an_unexpected_error_ends_the_run(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: object, **__: object) -> StageOutcome:
        raise ZeroDivisionError("oops")

    monkeypatch.setattr(runs_module, "run_stage", broken)
    _start(client, ALVRJ, ("barrowman_stability", {}))
    status = wait_for_run(client)
    assert status.state == "failed"
    assert status.stages[0].error == "ZeroDivisionError: oops"


def test_cancel_skips_the_rest_and_blocks_a_second_run(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = threading.Event()

    def slow(vehicle: BaseVehicleConfig, stage: PipelineStage, cancel_token: CancelToken) -> StageOutcome:
        stopped = threading.Event()
        with cancel_token.on_cancel(stopped.set):
            started.set()
            assert stopped.wait(10)
        return StageOutcome(stage.descriptor, vehicle.name, None, cancelled=True)

    monkeypatch.setattr(runs_module, "run_stage", slow)
    _start(client, ALVRJ, ("barrowman_stability", {}), ("bates_grain", {}))
    assert started.wait(10)
    body = {"vehicle_id": ALVRJ, "stages": [{"solver_id": "bates_grain"}]}
    assert client.post("/api/run", json=body).status_code == 409
    assert client.post("/api/run/cancel").json()["cancelling"]
    status = wait_for_run(client)
    assert status.state == "cancelled"
    assert [s.state for s in status.stages] == ["cancelled", "skipped"]
    assert client.post("/api/run/cancel").status_code == 409


def test_live_updates_end_with_the_result(client: TestClient) -> None:
    with client.websocket_connect("ws://127.0.0.1:8765/api/run/live") as socket:
        _start(client, ALVRJ, ("point_mass_3dof_boost", {}))
        seen: list[RunStatus] = []
        while not seen or seen[-1].state == "running":
            seen.append(RunStatus.model_validate_json(socket.receive_text()))
    assert seen[-1].state == "finished"
    assert seen[-1].stages[0].log_id is not None


@pytest.mark.parametrize(
    ("solver", "params", "problem"),
    [
        ("point_mass_3dof_boost", {"launch_angle_deg": "steep"}, "launch_angle_deg"),
        ("point_mass_3dof_boost", {"launch_angle_deg": "900"}, "launch_angle_deg"),
        ("point_mass_3dof_boost", {"unknown": "1"}, "unknown"),
    ],
)
def test_invalid_parameters_name_the_field(
    client: TestClient, solver: str, params: dict[str, str], problem: str
) -> None:
    body = {"vehicle_id": ALVRJ, "stages": [{"solver_id": solver, "params": params}]}
    response = client.post("/api/run", json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "stages", 0, "params", problem]


def test_unknown_solver(client: TestClient) -> None:
    body = {"vehicle_id": ALVRJ, "stages": [{"solver_id": "magic"}]}
    assert client.post("/api/run", json=body).status_code == 404
