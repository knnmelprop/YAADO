"""Saved runs: metrics, plots, tables and files."""

from __future__ import annotations

import json
from itertools import pairwise
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from Terminal.gui.flightlogs import FlightLogLibrary
from Terminal.gui.models import FlightLogDetail, Series
from Terminal.solvers import REPAIRED_SOLVERS, execute_solver
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

SOLVERS = {d.solver_id: d for d in REPAIRED_SOLVERS}


def _run(
    workspace: Path, solver_id: str, example: str = "ALVRJ", **params: object
) -> tuple[str, FlightLogDetail]:
    """Run a real solver on an example vehicle and read its log back."""
    vehicle = BaseVehicleConfig.from_toml(workspace / f"Hangar/examples/{example}/{example}.toml")
    run = execute_solver(SOLVERS[solver_id], vehicle, params)
    assert run.output_dir is not None
    library = FlightLogLibrary(workspace / "FlightLogs")
    log_id = library.id_of(run.output_dir)
    return log_id, library.detail(log_id)


def _series(detail: FlightLogDetail, name: str) -> Series:
    return next(s for s in detail.series if s.name == name)


def test_trajectory_is_swept_over_time_with_events(workspace: Path) -> None:
    _, detail = _run(workspace, "point_mass_3dof_boost", stop_at_burnout=False)
    samples = _series(detail, "samples")
    assert samples.x == "t_s"
    units = {c.name: c.unit for c in samples.columns}
    assert units["h_m"] == "m"
    assert units["q_pa"] == "Pa"
    events = {m.label: m.x for m in samples.markers}
    assert list(events) == ["Ignition", "Burnout", "Max q", "Apogee", "Landing"]
    metrics = {m.name: m for m in detail.metrics}
    assert metrics["burnout_mach"].headline
    sweep = _series(detail, "launch_angle_sweep")
    assert sweep.x == "launch_angle_deg"
    assert samples.flight and not sweep.flight


def test_events_of_a_flight_are_within_one_sample_of_the_results(workspace: Path) -> None:
    _, detail = _run(workspace, "point_mass_3dof_boost", stop_at_burnout=False)
    samples = _series(detail, "samples")
    columns = {c.name: [v for v in c.values if v is not None] for c in samples.columns}
    times, pressure = columns["t_s"], columns["q_pa"]
    step = max(b - a for a, b in pairwise(times))
    assert {len(values) for values in columns.values()} == {len(times)}
    events = {m.label: m.x for m in samples.markers}
    results = {m.name: m.value for m in detail.metrics}
    assert events["Ignition"] == 0.0
    assert events["Burnout"] == results["burnout_time"]
    assert events["Apogee"] == pytest.approx(results["apogee_time"], abs=step)
    assert events["Landing"] == pytest.approx(results["flight_time"], abs=1e-9)
    assert pressure[times.index(events["Max q"])] == max(pressure)


def test_a_flight_that_ends_at_burnout_has_no_apogee_or_landing(workspace: Path) -> None:
    _, detail = _run(workspace, "point_mass_3dof_boost", stop_at_burnout=True)
    assert [m.label for m in _series(detail, "samples").markers] == ["Ignition", "Burnout", "Max q"]


def test_descent_is_swept_over_time(workspace: Path) -> None:
    _, detail = _run(workspace, "parachute_descent")
    samples = _series(detail, "samples")
    assert samples.x == "t_s"
    assert samples.flight
    assert [m.label for m in samples.markers] == ["Apogee", "Drogue parachute", "Main parachute", "Landing"]
    assert samples.markers[0].x > 0.0


def test_two_tables_in_one_csv_are_two_plots(workspace: Path) -> None:
    _, detail = _run(workspace, "multi_shock_inlet")
    assert [s.name for s in detail.series] == ["inlet_design_1", "inlet_design_2"]


def test_a_list_of_files_is_a_table(workspace: Path) -> None:
    _, detail = _run(workspace, "su2_decks", flow_model="euler")
    assert detail.series == []
    cases = next(r for r in detail.records if r.name == "cases")
    assert "filename" in [c.name for c in cases.columns]


def test_stability_run_has_a_sweep_a_table_and_assumptions(workspace: Path) -> None:
    _, detail = _run(workspace, "barrowman_stability")
    assert [s.name for s in detail.series] == ["cp_vs_mach"]
    assert detail.series[0].x == "mach"
    components = next(r for r in detail.records if r.name == "components")
    assert components.columns[0].name == "name"
    assert len(components.rows) >= 2
    assert detail.notes[0].items


def test_aircraft_speeds_have_units_and_keep_columns_with_gaps(workspace: Path) -> None:
    _, detail = _run(workspace, "aircraft_performance", example="VELIS_ELECTRO")
    assert [s.name for s in detail.series] == ["speeds", "envelope"]
    speeds, envelope = detail.series
    assert (speeds.x, envelope.x) == ("velocity", "altitude")
    assert {c.name: c.unit for c in speeds.columns} == {
        "velocity": "m/s", "drag": "N", "max_thrust": "N", "climb_rate": "m/s", "battery_power": "W",
    }
    assert all(c.unit for c in envelope.columns)
    power = next(c.values for c in speeds.columns if c.name == "battery_power")
    # Level flight is not possible at the highest speeds of the sweep.
    assert power[0] is not None and power[-1] is None


def test_the_same_samples_are_listed_once(tmp_path: Path) -> None:
    folder = tmp_path / "FlightLogs" / "Test" / "xfoil_polar_2026-01-02_030405"
    (folder / "artifacts").mkdir(parents=True)
    alpha, lift = [0.0, 1.0, 2.0, 3.0], [0.1, 0.2, float("nan"), 0.4]
    payload = {
        "fidelity": "LEVEL_1", "data": {"cl_max": float("inf")}, "units": {"cl_max": "-"},
        "details": {"polar": {"alpha": alpha, "cl": lift}, "geometry": {"x": [1, 0, 0, 1], "y": [0, 1, -1, 0]}},
    }
    (folder / "results.json").write_text(json.dumps(payload), encoding="utf-8")
    rows = "".join(f"{a},{c}\n" for a, c in zip(alpha, lift, strict=True))
    (folder / "artifacts" / "polar.csv").write_text(f"alpha_deg,cl\n{rows}", encoding="utf-8")
    detail = FlightLogLibrary(tmp_path / "FlightLogs").detail("Test/xfoil_polar_2026-01-02_030405")
    assert [(s.name, s.x) for s in detail.series] == [("polar", "alpha"), ("geometry", None)]
    assert detail.series[0].columns[1].values == [0.1, 0.2, None, 0.4]
    assert detail.metrics[0].value is None
    assert detail.summary.time == "2026-01-02T03:04:05"


def test_a_run_without_results_still_opens(client: TestClient, workspace: Path) -> None:
    folder = workspace / "FlightLogs" / "Test" / "old_run"
    folder.mkdir(parents=True)
    (folder / "execution.log").write_text("hello\n", encoding="utf-8")
    detail = client.get("/api/flightlog", params={"id": "Test/old_run"}).json()
    assert detail["problem"]
    assert [f["path"] for f in detail["summary"]["files"]] == ["execution.log"]
    (folder / "results.json").write_text("{", encoding="utf-8")
    assert "not readable" in client.get("/api/flightlog", params={"id": "Test/old_run"}).json()["problem"]


def test_padded_su2_histories_have_clean_names(tmp_path: Path) -> None:
    folder = tmp_path / "FlightLogs" / "Test" / "su2_2026-01-02_030405"
    (folder / "artifacts").mkdir(parents=True)
    payload = {"fidelity": "LEVEL_2", "data": {}, "units": {}, "details": {}}
    (folder / "results.json").write_text(json.dumps(payload), encoding="utf-8")
    rows = "".join(f"          {i},      -{i}.5\n" for i in range(20))
    text = f'"Inner_Iter",    "rms[Rho]"    \n{rows}'
    (folder / "artifacts" / "history.csv").write_text(text, encoding="utf-8")
    (series,) = FlightLogLibrary(tmp_path / "FlightLogs").detail("Test/su2_2026-01-02_030405").series
    assert [c.name for c in series.columns] == ["Inner_Iter", "rms[Rho]"]


def test_files_tables_and_delete(client: TestClient, workspace: Path) -> None:
    log_id, detail = _run(workspace, "barrowman_stability")
    kinds = {f.path: f.kind for f in detail.summary.files}
    assert kinds["figures/cp_vs_mach.png"] == "image"
    assert kinds["artifacts/cp_vs_mach.csv"] == "table"

    image = client.get("/api/flightlog/file", params={"id": log_id, "path": "figures/cp_vs_mach.png"})
    assert image.headers["content-type"] == "image/png"
    assert image.headers["content-security-policy"] == "sandbox"
    table = client.get("/api/flightlog/table", params={"id": log_id, "path": "artifacts/cp_vs_mach.csv"}).json()
    assert table["columns"][0]["name"] == "mach"
    assert all(isinstance(row[0], float) for row in table["rows"])
    for path in ("../../../Hangar/examples/ALVRJ/ALVRJ.toml", "/etc/passwd", "figures"):
        assert client.get("/api/flightlog/file", params={"id": log_id, "path": path}).status_code == 404

    assert client.get("/api/flightlogs").json()[0]["runs"][0]["id"] == log_id
    for bad in ("..", "ALVRJ", "../Hangar/examples", "."):
        assert client.delete("/api/flightlog", params={"id": bad}).status_code == 404
    assert client.delete("/api/flightlog", params={"id": log_id}).status_code == 200
    assert client.get("/api/flightlogs").json() == []


def test_files_open_in_the_system_viewer(
    client: TestClient, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = workspace / "FlightLogs" / "Test" / "old_run"
    folder.mkdir(parents=True)
    for name in ("polar.csv", "airframe.step", "setup.bat"):
        (folder / name).write_text("1", encoding="utf-8")
    opened: list[Path] = []

    def record(path: Path) -> tuple[bool, str]:
        opened.append(path)
        return True, "Opened"

    monkeypatch.setattr("Terminal.gui.server.open_path_in_system", record)
    monkeypatch.setattr("Terminal.gui.server.open_folder_in_system", record)
    monkeypatch.setattr("Terminal.gui.server._has_display", lambda: True)

    def ask(**params: str) -> int:
        return client.post("/api/flightlog/open", params={"id": "Test/old_run", **params}).status_code

    assert [ask(), ask(path="polar.csv"), ask(path="airframe.step")] == [200] * 3
    assert opened == [folder, folder / "polar.csv", folder / "airframe.step"]
    assert ask(path="setup.bat") == 400
    assert ask(path="../../../Hangar/examples/ALVRJ/ALVRJ.toml") == 404
    monkeypatch.setattr("Terminal.gui.server._has_display", lambda: False)
    assert ask(path="polar.csv") == 400
    assert len(opened) == 3
