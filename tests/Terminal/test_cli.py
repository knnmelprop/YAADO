"""Tests for the ``yaado`` entry point and its bare (``-b``) one-liner mode."""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from Terminal.cli import main

HARPOON_PATH = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml").resolve()
BARE_RUN = ["-b", "--vehicle", str(HARPOON_PATH), "--solver", "point_mass_3dof_boost"]


def _exit_code(argv: list[str]) -> int | str | None:
    with pytest.raises(SystemExit) as exc_info:
        main(argv)
    return exc_info.value.code


def test_bare_list_solvers(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify --list-solvers prints each solver with its tunable parameters."""
    assert _exit_code(["-b", "--list-solvers"]) == 0
    out = capsys.readouterr().out
    assert "point_mass_3dof_boost" in out
    assert "launch_angle_deg" in out
    assert "deg" in out


def test_bare_text_output_without_logging(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the default output lists headline metrics and omits the log line with --no-log."""
    assert _exit_code([*BARE_RUN, "--no-log"]) == 0
    lines = capsys.readouterr().out.splitlines()
    rows = {line.split()[0]: line.split()[1:] for line in lines}
    assert rows["vehicle"] == ["AGM-84_HARPOON"]
    assert rows["burnout_velocity"][1] == "m/s"
    assert float(rows["burnout_mach"][0]) > 0.8
    assert "flightlog" not in rows


def test_bare_json_output_applies_overrides(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify --json prints parseable results and --set overrides reach the solver."""
    argv = [*BARE_RUN, "--no-log", "--json", "--set", "launch_angle_deg=45", "--set", "stop_at_burnout=false"]
    assert _exit_code(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["solver"] == "point_mass_3dof_boost"
    assert payload["params"]["launch_angle_deg"] == 45.0
    assert payload["params"]["stop_at_burnout"] is False
    assert payload["flightlog"] is None
    assert payload["units"]["apogee_altitude"] == "m"
    assert payload["results"]["flight_time"] > payload["results"]["burnout_time"]


def test_bare_logged_run_matches_flight_deck_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify a logged bare run writes the same artifacts as a Flight Deck run."""
    monkeypatch.chdir(tmp_path)
    assert _exit_code(BARE_RUN) == 0

    flightlog_line = capsys.readouterr().out.splitlines()[-1]
    assert flightlog_line.startswith("flightlog")
    run_dir = tmp_path / flightlog_line.split()[1]
    for artifact in (
        "results.json",
        "summary.csv",
        "execution.log",
        "figures/boost_phase.png",
        "figures/launch_angle_sweep.png",
        "artifacts/launch_angle_sweep.csv",
    ):
        assert (run_dir / artifact).is_file(), artifact


@pytest.mark.parametrize(
    "argv",
    [
        ["-b"],
        ["-b", "--vehicle", str(HARPOON_PATH)],
        [*BARE_RUN, "--set", "launch_angle_deg=95"],
        [*BARE_RUN, "--set", "unknown=1"],
        [*BARE_RUN, "--set", "launch_angle_deg"],
        ["--vehicle", str(HARPOON_PATH), "--solver", "point_mass_3dof_boost"],
        [*BARE_RUN, "--port", "9000"],
    ],
)
def test_bare_usage_errors_exit_2(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    """Verify missing, malformed, or out-of-range arguments are rejected before running."""
    assert _exit_code(argv) == 2
    assert "error:" in capsys.readouterr().err


def test_bare_runtime_errors_exit_1(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Verify an unreadable vehicle and an incompatible vehicle both exit 1 with a message."""
    missing = tmp_path / "missing.toml"
    assert _exit_code(["-b", "--vehicle", str(missing), "--solver", "point_mass_3dof_boost"]) == 1
    assert "not found" in capsys.readouterr().err

    no_body = tmp_path / "no_body.toml"
    no_body.write_text('name = "NoBody"\n')
    assert _exit_code(["-b", "--vehicle", str(no_body), "--solver", "point_mass_3dof_boost"]) == 1
    assert "fuselage/body" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("argv", "port", "open_browser"),
    [([], None, True), (["--port", "9000", "--no-browser"], 9000, False)],
)
def test_plain_yaado_opens_the_browser_gui(
    monkeypatch: pytest.MonkeyPatch, argv: list[str], port: int | None, open_browser: bool
) -> None:
    """Verify plain ``yaado`` serves the GUI and passes its options on."""
    calls: list[tuple[int | None, bool]] = []

    def serve(port: int | None, open_browser: bool) -> int:
        calls.append((port, open_browser))
        return 0

    monkeypatch.setattr("Terminal.gui.server.serve", serve)
    assert _exit_code(argv) == 0
    assert calls == [(port, open_browser)]


def test_a_taken_port_exits_1(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify a port in use is reported instead of silently picking another one."""
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        assert _exit_code(["--port", str(port), "--no-browser"]) == 1
    assert f"Port {port} is not free" in capsys.readouterr().err


ALVRJ_PATH = Path("Hangar/examples/ALVRJ/ALVRJ.toml").resolve()
RAMJET_RUN = ["-b", "--vehicle", str(ALVRJ_PATH), "--solver", "heiser_pratt_cycle"]


def test_bare_list_solvers_shows_where_blank_defaults_come_from(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify optional parameters list their source instead of 'None'."""
    assert _exit_code(["-b", "--list-solvers"]) == 0
    out = capsys.readouterr().out
    assert "heiser_pratt_cycle  [L2]" in out
    assert "<TOML/0.874>" in out
    assert "None" not in out


def test_bare_ramjet_text_output(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify a ramjet run reads its design point from the TOML and prints thrust."""
    assert _exit_code([*RAMJET_RUN, "--no-log"]) == 0
    captured = capsys.readouterr()
    assert "Placeholder values used for: inlet_recovery" in captured.err
    rows = {line.split()[0]: line.split()[1:] for line in captured.out.splitlines()}
    assert rows["vehicle"] == ["ALVRJ"]
    assert rows["thrust_real"][1] == "N"
    assert float(rows["thrust_real"][0]) > 10000.0
    assert rows["a_throat"][1] == "m^2"
    assert "warning" not in rows


def test_bare_ramjet_json_applies_overrides(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify overrides reach the cycle, and blank parameters are reported as null."""
    argv = [*RAMJET_RUN, "--no-log", "--json", "--set", "mach=3", "--set", "altitude_m=12000"]
    assert _exit_code(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["params"]["mach"] == 3.0
    assert payload["params"]["tt4"] is None
    assert payload["units"]["thrust_real"] == "N"
    assert payload["results"]["thrust_real"] > 0.0
    assert "inlet_recovery" in payload["warnings"][0]


def test_bare_ramjet_logged_run_writes_flightlog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verify a logged run saves results under the solver's FlightLogs name."""
    monkeypatch.chdir(tmp_path)
    assert _exit_code(RAMJET_RUN) == 0
    rows = {line.split()[0]: line.split()[1:] for line in capsys.readouterr().out.splitlines()}
    run_dir = tmp_path / rows["flightlog"][0]
    assert run_dir.parent.name == "ALVRJ"
    assert run_dir.name.startswith("heiser_pratt_cycle_")
    assert (run_dir / "results.json").is_file()
    assert (run_dir / "summary.csv").is_file()
    assert (run_dir / "figures" / "mach_sweep.png").is_file()


def test_bare_ramjet_rejects_vehicle_without_ramjet(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify a turbojet vehicle fails with status 1 and a clear message."""
    argv = ["-b", "--vehicle", str(HARPOON_PATH), "--solver", "heiser_pratt_cycle", "--no-log"]
    assert _exit_code(argv) == 1
    assert "Missing ramjet" in capsys.readouterr().err


def test_bare_ramjet_rejects_out_of_range_value() -> None:
    """Verify --set applies the parameter bounds as a usage error."""
    assert _exit_code([*RAMJET_RUN, "--no-log", "--set", "mach=0.5"]) == 2


def test_bare_stability_run(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the Barrowman solver runs from the bare CLI with a Mach override."""
    argv = [
        "-b", "--vehicle", str(HARPOON_PATH), "--solver", "barrowman_stability",
        "--no-log", "--json", "--set", "mach=0.5",
    ]
    assert _exit_code(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["params"]["mach"] == 0.5
    assert payload["units"]["static_margin"] == "cal"
    assert payload["results"]["cp"] > payload["results"]["cg"]


def test_bare_ackeret_rejects_subsonic_mach(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the Ackeret check refuses a subsonic Mach with a clear error."""
    argv = [
        "-b", "--vehicle", str(HARPOON_PATH), "--solver", "ackeret_fin_check",
        "--no-log", "--set", "mach=1.0",
    ]
    assert _exit_code(argv) == 1
    assert "supersonic" in capsys.readouterr().err


def test_bare_datcom_run(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the DATCOM-class solver runs from the bare CLI."""
    argv = [
        "-b", "--vehicle", str(HARPOON_PATH), "--solver", "datcom_class_stability",
        "--no-log", "--json", "--set", "mach=2.5",
    ]
    assert _exit_code(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["results"]["mach"] == 2.5
    assert payload["units"]["static_margin"] == "cal"


def test_bare_text_shows_missing_optional_outputs(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify an output with no value prints n/a instead of None."""
    argv = [
        "-b", "--vehicle", str(HARPOON_PATH), "--solver", "barrowman_extended",
        "--no-log", "--set", "sm_required=50",
    ]
    assert _exit_code(argv) == 0
    rows = {line.split()[0]: line.split()[1:] for line in capsys.readouterr().out.splitlines()}
    assert rows["required_tail_span"] == ["n/a"]
    assert rows["tail_span"] == ["0.245", "m"]


def test_bare_conical_inlet_run(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the inlet runs from the bare CLI on the ALVRJ ramjet."""
    alvrj = Path("Hangar/examples/ALVRJ/ALVRJ.toml").resolve()
    argv = [
        "-b", "--vehicle", str(alvrj), "--solver", "conical_inlet",
        "--no-log", "--set", "cone_half_angle_deg=21",
    ]
    assert _exit_code(argv) == 0
    rows = {line.split()[0]: line.split()[1:] for line in capsys.readouterr().out.splitlines()}
    assert 0.5 < float(rows["recovery"][0]) < 1.0
    assert rows["shock_angle"][1] == "deg"


def test_bare_multi_shock_inlet_with_given_ramps(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify ramp angles pass through --set as a comma list."""
    alvrj = Path("Hangar/examples/ALVRJ/ALVRJ.toml").resolve()
    argv = [
        "-b", "--vehicle", str(alvrj), "--solver", "multi_shock_inlet",
        "--no-log", "--json", "--set", "deflections_deg=8,9,10",
    ]
    assert _exit_code(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["params"]["deflections_deg"] == [8.0, 9.0, 10.0]
    assert payload["results"]["total_turning"] == pytest.approx(27.0)


def test_bare_mattingly_cycle_run(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the parametric cycle runs from the bare CLI with overrides."""
    argv = [
        "-b", "--vehicle", str(ALVRJ_PATH), "--solver", "mattingly_cycle",
        "--no-log", "--json", "--set", "mach=3.0", "--set", "tt4=2200",
    ]
    assert _exit_code(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["params"]["mach"] == 3.0
    assert payload["units"]["specific_thrust"] == "N*s/kg"
    assert payload["results"]["specific_thrust"] > 0.0


def test_bare_mattingly_rejects_a_cold_combustor(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify a combustor temperature below the flight total temperature is a clear error."""
    argv = [
        "-b", "--vehicle", str(ALVRJ_PATH), "--solver", "mattingly_cycle",
        "--no-log", "--set", "mach=6", "--set", "tt4=1500",
    ]
    assert _exit_code(argv) == 1
    assert "adds no heat" in capsys.readouterr().err


def test_bare_grzywka_nozzle_with_capture_area(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the nozzle sizing runs from the bare CLI with a capture area."""
    argv = [
        "-b", "--vehicle", str(ALVRJ_PATH), "--solver", "grzywka_nozzle",
        "--no-log", "--json", "--set", "capture_area=0.05",
    ]
    assert _exit_code(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["results"]["capture_area"] == pytest.approx(0.05)
    assert payload["units"]["exit_diameter"] == "m"
    assert payload["results"]["area_ratio"] > 1.0


def test_bare_run_takes_wind_and_rail_options(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify wind and rail options reach the solver from bare mode and show in the results."""
    argv = [
        *BARE_RUN, "--no-log", "--json",
        "--set", "wind_speed_ms=5", "--set", "rail_length_m=6", "--set", "thrust_direction=gravity_turn",
    ]
    assert _exit_code(argv) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["params"]["wind_speed_ms"] == 5.0
    assert payload["params"]["thrust_direction"] == "gravity_turn"
    assert payload["results"]["rail_departure_velocity"] > 0.0


def test_bare_parachute_descent_run(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the parachute descent runs from bare mode: flight to apogee, then both parachutes."""
    argv = [
        "-b", "--vehicle", str(HARPOON_PATH), "--solver", "parachute_descent",
        "--no-log", "--json", "--set", "descent_speed_limit_ms=8",
    ]
    assert _exit_code(argv) == 0
    results = json.loads(capsys.readouterr().out)["results"]
    assert results["descent_time"] > results["main_deployment_time"] > 0.0
    assert 5.0 < results["main_descent_speed"] < 8.0
    assert results["landing_x"] > 0.0


def test_bare_landing_dispersion_run(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the landing dispersion solver runs from bare mode with JSON output."""
    argv = [
        "-b", "--vehicle", str(HARPOON_PATH), "--solver", "landing_dispersion",
        "--no-log", "--json", "--set", "n_runs=4", "--set", "required_apogee_m=1000",
    ]
    assert _exit_code(argv) == 0
    results = json.loads(capsys.readouterr().out)["results"]
    assert results["n_runs"] == 4
    assert results["apogee_mean"] > 0.0
    assert 0.0 <= results["apogee_probability"] <= 1.0


def test_bare_launch_angle_optimizer_run(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the launch angle optimizer runs from bare mode and finds a sensible optimum."""
    argv = [
        "-b", "--vehicle", str(HARPOON_PATH), "--solver", "launch_angle_optimizer",
        "--no-log", "--json", "--set", "initial_angle_deg=45",
    ]
    assert _exit_code(argv) == 0
    results = json.loads(capsys.readouterr().out)["results"]
    assert 35.0 < results["launch_angle_deg"] < 55.0
    assert results["flight_range"] > 1000.0
    assert results["n_simulations"] >= 1


def test_bare_launch_angle_optimizer_takes_wind_and_rail(capsys: pytest.CaptureFixture[str]) -> None:
    """Wind and rail options reach the optimizer: a tailwind gives a longer best range than a headwind."""
    base = [
        "-b", "--vehicle", str(HARPOON_PATH), "--solver", "launch_angle_optimizer",
        "--no-log", "--json", "--set", "rail_length_m=8",
    ]
    ranges = []
    for wind in ("10", "-10"):
        assert _exit_code([*base, "--set", f"wind_speed_ms={wind}"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["params"]["wind_speed_ms"] == float(wind)
        ranges.append(payload["results"]["flight_range"])
    assert ranges[0] > ranges[1]


def test_bare_bates_grain_run(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify the BATES grain runs from bare mode and --set changes the motor."""
    argv = ["-b", "--vehicle", str(HARPOON_PATH), "--solver", "bates_grain", "--no-log", "--json"]
    assert _exit_code(argv) == 0
    base = json.loads(capsys.readouterr().out)["results"]
    assert base["burn_time"] > 0.0 and base["peak_thrust"] > base["average_thrust"] > 0.0
    assert _exit_code([*argv, "--set", "throat_diameter_m=0.016"]) == 0
    smaller_throat = json.loads(capsys.readouterr().out)["results"]
    assert smaller_throat["peak_chamber_pressure"] > base["peak_chamber_pressure"]
    assert _exit_code([*argv, "--set", "throat_diameter_m=0.05"]) not in (0, None)


def test_bare_flight_on_a_motor_file(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify --set motor_file flies the vehicle on a real motor."""
    motor = "Hangar/examples/motors/Cesaroni_O25000.eng"
    argv = [
        "-b", "--vehicle", str(HARPOON_PATH), "--no-log", "--json", "--set", f"motor_file={motor}",
    ]
    assert _exit_code([*argv, "--solver", "point_mass_3dof_boost"]) == 0
    flight = json.loads(capsys.readouterr().out)
    assert flight["params"]["motor_file"] == motor
    assert flight["results"]["nominal_burn_time"] == pytest.approx(1.32)
    assert "O25,000-VM-P" in flight["warnings"][0]
    assert _exit_code([*argv, "--solver", "solid_motor"]) == 0
    impulse = json.loads(capsys.readouterr().out)["results"]["total_impulse"]
    assert impulse == pytest.approx(30794.0, rel=0.02)
