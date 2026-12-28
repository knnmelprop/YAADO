"""Tests for running SU2 cases and reading their results."""

from __future__ import annotations

import math
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.YAADO_Core.modules.wind_tunnel.su2_samples import FORCES, write_vtu
from YAADO_Core.Foundation.cancellation import CancelToken, RunCancelledError
from YAADO_Core.Foundation.constants import GAMMA_AIR
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.gmsh_process import gmsh_problem
from YAADO_Core.modules.powerplant.inlet_methods.taylor_maccoll import (
    solve_conical_shock,
)
from YAADO_Core.modules.wind_tunnel.containers import SU2Case, SU2Point, SU2Results
from YAADO_Core.modules.wind_tunnel.methods.su2 import su2_runner
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_config_template import (
    DRAG_TOLERANCE,
    DRAG_WINDOW,
)
from YAADO_Core.modules.wind_tunnel.methods.su2.su2_runner import (
    SU2Analysis,
    SU2RunError,
    format_points_csv,
    parse_history,
    plot_coefficients,
    plot_residuals,
    summarize,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
HARPOON = REPO_ROOT / "Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml"
HEADER = (
    '"Time_Iter","Outer_Iter","Inner_Iter",    "rms[Rho]"    ,       "CD"       ,       "CL"       ,'
    '      "CMy"      ,      "CFx"      ,      "CFz"      ,  "CD(airframe)"  ,    "CD(base)"    '
)


needs_both = pytest.mark.skipif(
    su2_runner.su2_problem() is not None or gmsh_problem() is not None,
    reason="needs SU2_CFD and Gmsh",
)


def _history(rows: list[tuple[int, float, float, float]], drag: float = 0.3) -> str:
    """History text with rows of (iteration, log residual, CN, Cm)."""
    lines = [HEADER]
    for iteration, residual, cn, cm in rows:
        lines.append(
            f"0, 0, {iteration}, {residual}, {drag}, {cn}, {cm}, 0.3, {cn}, 0.2, 0.1"
        )
    return "\n".join(lines) + "\n"


def test_history_end_is_read_with_padded_quoted_names() -> None:
    case = SU2Case(mach=2.0, alpha=4.0, filename="case.cfg")
    end = parse_history(_history([(0, -2.0, 0.5, -0.1), (1, -4.5, 0.6, -0.2), (2, -9.0, 0.7, -0.3)]), case, 1.0)
    point = end.point
    assert (point.cd, point.cn, point.cm, point.cd_forebody, point.cd_base) == (0.3, 0.7, -0.3, 0.2, 0.1)
    assert point.iterations == 3 and point.converged and point.convergence == "residual"
    assert point.residual_drop == pytest.approx(7.0)
    assert end.history.iteration == (0, 1, 2)


def test_a_case_converges_by_its_residual_or_by_a_settled_drag() -> None:
    """Residual: 8 orders below the density. Drag: within 0.1% over the last 200 iterations."""
    case = SU2Case(mach=2.0, alpha=0.0, filename="case.cfg")

    def end(drags: list[float], residual: float) -> SU2Point:
        rows = [_history([(i, residual, 0.0, 0.0)], drag).splitlines()[1] for i, drag in enumerate(drags)]
        return parse_history("\n".join([HEADER, *rows]) + "\n", case, 0.4135).point

    assert end([0.3], -8.38).convergence == "residual"
    assert end([0.3] * 200, -4.0).convergence == "none"
    settled = end([0.9] + [0.3 + 0.0002 * (i % 2) for i in range(201)], -4.0)
    assert settled.convergence == "drag" and settled.converged
    assert settled.drag_change == pytest.approx(0.0002 / 0.3, rel=1e-3)
    drifting = end([0.3 + 0.00001 * i for i in range(300)], -4.0)
    assert drifting.convergence == "none" and not drifting.converged
    # A falling drag where SU2's sum of relative steps is just within the tolerance
    falling = [0.4 * (1.0 - 0.999 * DRAG_TOLERANCE / DRAG_WINDOW) ** i for i in range(300)]
    assert end(falling, -4.0).convergence == "drag"


def test_a_history_without_rows_or_columns_is_an_error() -> None:
    case = SU2Case(mach=2.0, alpha=0.0, filename="case.cfg")
    with pytest.raises(SU2RunError, match="no iterations"):
        parse_history(HEADER + "\n", case, 1.0)
    with pytest.raises(SU2RunError, match="HISTORY_OUTPUT"):
        parse_history('"Inner_Iter","rms[Rho]"\n0, -3.0\n', case, 1.0)


def _point(mach: float, alpha: float, cn: float, cm: float) -> SU2Point:
    cd = 0.3 + 0.001 * alpha**2
    return SU2Point(mach, alpha, cd, cn, cm, 0.3, cn, 0.25, 0.05, 100, 6.0, None, "residual")


def test_slopes_place_the_aerodynamic_center() -> None:
    """CN = 12 alpha and Cm = -6 alpha about x = 2 m with L = 0.5 m: center at 2.25 m."""
    points = tuple(
        _point(mach, a, 12.0 * math.radians(a), -6.0 * math.radians(a))
        for mach in (2.0, 3.0)
        for a in (-2.0, 0.0, 4.0)
    )
    first, second = summarize(points, 2.0, 0.5)
    assert first.mach == 2.0 and second.mach == 3.0
    assert first.cn_alpha == pytest.approx(12.0)
    assert first.cm_alpha == pytest.approx(-6.0)
    assert first.x_ac == pytest.approx(2.25)
    assert first.cd0 == pytest.approx(0.3)
    lone = summarize((_point(2.0, 0.0, 0.0, 0.0),), 2.0, 0.5)[0]
    assert lone.cn_alpha is None and lone.x_ac is None


def _script(path: Path, body: str) -> str:
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


@pytest.mark.skipif(os.name == "nt", reason="shell scripts stand in for SU2_CFD")
def test_status_reports_version_old_builds_and_illegal_instructions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = tmp_path / "SU2_CFD"
    monkeypatch.setattr(su2_runner, "su2_executable", lambda: str(executable))
    for body, version, problem in (
        ('echo \'SU2 v8.5.0 "Harrier", The Open-Source CFD Code\'', "8.5.0", None),
        ("echo 'SU2 v7.5.1'", "7.5.1", "too old"),
        ("exit 0", "", su2_runner.INSTALL_URL),
        ("kill -ILL $$", "", "instructions this processor lacks"),
        ("echo hello", "", "does not report an SU2 version. Installing SU2: https://"),
    ):
        _script(executable, body)
        os.utime(executable, (1.0, float(len(body))))
        found, why = su2_runner.su2_status()
        assert found == version
        assert (why is None) if problem is None else (problem in str(why))

    monkeypatch.setattr(su2_runner, "su2_executable", lambda: None)
    assert su2_runner.su2_problem() == su2_runner.MISSING_MESSAGE


def test_su2_run_is_found_through_su2_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _script(tmp_path / "SU2_CFD", "exit 0")
    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.setenv("SU2_RUN", str(tmp_path))
    assert su2_runner.su2_executable() == str(tmp_path / "SU2_CFD")


def _fake_su2(
    calls: list[str], fail_at: float | None = None, y_plus: float = 0.8
) -> Callable[..., subprocess.CompletedProcess[str]]:
    """Stand-in for SU2_CFD: CN = 10 alpha and Cm = -4 alpha, converged in 50 iterations."""

    def run(
        args: list[str], *, cwd: Path, cancel_token: CancelToken, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        deck = (Path(cwd) / args[-1]).read_text(encoding="utf-8")
        values = dict(re.findall(r"^(\w+)= (.*)$", deck, re.MULTILINE))
        calls.append(deck)
        if not (Path(cwd) / values["MESH_FILENAME"]).is_file():
            return subprocess.CompletedProcess(args, 1, "The SU2 mesh file was not found.", "")
        alpha = math.radians(float(values["AOA"]))
        if fail_at is not None and float(values["AOA"]) == fail_at:
            return subprocess.CompletedProcess(args, 1, "Error: diverged", "")
        rows = [(i, -1.0 - 0.15 * i, 10.0 * alpha, -4.0 * alpha) for i in range(50)]
        (Path(cwd) / f"{values['CONV_FILENAME']}.csv").write_text(_history(rows), encoding="utf-8")
        if values["SOLVER"] != "EULER":
            (Path(cwd) / values["BREAKDOWN_FILENAME"]).write_text(FORCES, encoding="utf-8")
            surface = Path(cwd) / f"{values['SURFACE_FILENAME']}.vtu"
            write_vtu(surface, [[0.0, 0.0, 0.0]] * 100, {"Y_Plus": [y_plus] * 96 + [90.0] * 4})
        return subprocess.CompletedProcess(args, 0, "SU2 output", "")

    return run


@pytest.fixture
def fake_su2(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """SU2 found and replaced by :func:`_fake_su2`; returns the decks it was given."""
    calls: list[str] = []
    monkeypatch.setattr(su2_runner, "su2_status", lambda: ("8.5.0", None))
    monkeypatch.setattr(su2_runner, "su2_executable", lambda: "SU2_CFD")
    monkeypatch.setattr(su2_runner, "run_process", _fake_su2(calls))
    return calls


def _mesh(tmp_path: Path, *markers: str, cell: str = "10 0 1 2 3 0") -> str:
    path = tmp_path / "airframe.su2"
    tags = "".join(f"MARKER_TAG= {m}\n" for m in markers)
    path.write_text(f"NELEM= 1\n{cell}\n{tags}", encoding="utf-8")
    return str(path)


def test_cases_run_on_a_saved_half_mesh(tmp_path: Path, fake_su2: list[str]) -> None:
    analysis = SU2Analysis()
    analysis.setup(
        BaseVehicleConfig.from_toml(HARPOON),
        flow_model="euler",
        enable_logging=False,
        mach_list=(1.5, 2.5),
        alpha_list_deg=(0.0, 4.0),
        mesh_file=_mesh(tmp_path, "airframe", "base", "farfield", "symmetry"),
        threads=1,
    )
    results = analysis.execute()

    assert results.n_cases == results.n_converged == 4
    assert results.is_half and results.n_tetrahedra is None
    assert results.cn_alpha == pytest.approx(10.0)
    # x_ac = CG 2.05 m + 0.4 diameters of 0.343 m
    assert results.x_ac == pytest.approx(2.05 + 0.4 * 0.343)
    deck = dict(re.findall(r"^(\w+)= (.*)$", fake_su2[0], re.MULTILINE))
    assert deck["MARKER_SYM"] == "( symmetry )"
    assert float(deck["REF_AREA"]) == pytest.approx(math.pi * 0.343**2 / 8.0, rel=1e-5)
    assert deck["MESH_FILENAME"] == str(tmp_path / "airframe.su2")
    assert deck["OUTPUT_FILES"] == su2_runner.RUN_OUTPUT_FILES
    assert any("Runs on the mesh" in note for note in results.assumptions)
    assert results.units()["cn_alpha"] == "1/rad"

    rows = format_points_csv(results).splitlines()
    assert len(rows) == 5 and rows[0].startswith("mach,alpha_deg,cd")
    import matplotlib.pyplot as plt

    for figure in (plot_coefficients(results), plot_residuals(results)):
        plt.close(figure)


def test_a_rans_run_splits_the_drag_and_reports_y_plus(
    tmp_path: Path, fake_su2: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def run() -> SU2Results:
        analysis = SU2Analysis()
        analysis.setup(
            BaseVehicleConfig.from_toml(HARPOON), flow_model="rans", turbulence_model="sst",
            enable_logging=False, threads=1,
            mesh_file=_mesh(tmp_path, "airframe", "base", "farfield", cell="13 0 1 2 3 4 5 0"),
        )
        return analysis.execute()

    results = run()
    assert (results.flow_model, results.turbulence_model) == ("rans", "sst")
    assert "KIND_TURB_MODEL= SST" in fake_su2[0]
    point = results.points[0]
    assert (point.cd_pressure, point.cd_friction) == (0.368207, 0.032699)
    # The four corner nodes with y+ of 90 are left out
    assert point.y_plus == pytest.approx(0.8)
    assert results.cd0_friction == 0.032699
    assert results.cd0_pressure == pytest.approx(results.cd0 - 0.032699)
    # Harpoon at Mach 2 at sea level: 680.6 m/s, 3.84 m, 1.46e-5 m^2/s
    body = BaseVehicleConfig.from_toml(HARPOON).bodies["fuselage"]
    assert results.reynolds == pytest.approx(680.6 * body.length / 1.4607e-5, rel=1e-3)
    assert any("no transition" in note for note in results.assumptions)
    assert not any("Inviscid" in note or "y+" in note for note in results.assumptions)
    header, first = (line.split(",") for line in format_points_csv(results).splitlines()[:2])
    assert first[header.index("cd_friction")] == "0.032699"

    monkeypatch.setattr(su2_runner, "run_process", _fake_su2([], y_plus=12.0))
    assert any("y+ reaches 12.0" in note for note in run().assumptions)


def test_a_laminar_run_has_no_y_plus(
    tmp_path: Path, fake_su2: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # SU2 writes zeros without a turbulence model
    monkeypatch.setattr(su2_runner, "run_process", _fake_su2([], y_plus=0.0))
    analysis = SU2Analysis()
    analysis.setup(
        BaseVehicleConfig.from_toml(HARPOON), flow_model="navier_stokes",
        enable_logging=False, threads=1,
        mesh_file=_mesh(tmp_path, "airframe", "base", "farfield", cell="13 0 1 2 3 4 5 0"),
    )
    point = analysis.execute().points[0]
    assert point.y_plus is None and point.cd_friction == 0.032699


def test_a_viscous_run_needs_boundary_layer_cells(tmp_path: Path, fake_su2: list[str]) -> None:
    mesh = _mesh(tmp_path, "airframe", "farfield")
    for flow_model, turbulence_model in (("navier_stokes", None), ("rans", "sa")):
        with pytest.raises(ValueError, match="has no boundary-layer cells"):
            SU2Analysis().setup(
                BaseVehicleConfig.from_toml(HARPOON), enable_logging=False, mesh_file=mesh,
                flow_model=flow_model, turbulence_model=turbulence_model,
            )


def test_a_full_mesh_keeps_the_whole_reference_area(tmp_path: Path, fake_su2: list[str]) -> None:
    analysis = SU2Analysis()
    analysis.setup(
        BaseVehicleConfig.from_toml(HARPOON), flow_model="euler", enable_logging=False, alpha_list_deg=(0.0,),
        mesh_file=_mesh(tmp_path, "airframe", "farfield"), threads=1,
    )
    results = analysis.execute()
    deck = dict(re.findall(r"^(\w+)= (.*)$", fake_su2[0], re.MULTILINE))
    assert not results.is_half and "MARKER_SYM" not in deck
    assert float(deck["REF_AREA"]) == pytest.approx(math.pi * 0.343**2 / 4.0, rel=1e-5)
    assert results.cn_alpha is None


def test_a_failed_case_stops_the_run(tmp_path: Path, fake_su2: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(su2_runner, "run_process", _fake_su2([], fail_at=4.0))
    analysis = SU2Analysis()
    analysis.setup(
        BaseVehicleConfig.from_toml(HARPOON), flow_model="euler", enable_logging=False,
        mesh_file=_mesh(tmp_path, "airframe", "farfield"), threads=1,
    )
    with pytest.raises(SU2RunError, match="status 1 at Mach 2, 4 deg:\nError: diverged"):
        analysis.execute()


def test_a_cancelled_run_stops_before_the_next_case(tmp_path: Path, fake_su2: list[str]) -> None:
    token = CancelToken()
    analysis = SU2Analysis()
    analysis.setup(
        BaseVehicleConfig.from_toml(HARPOON), flow_model="euler", enable_logging=False, cancel_token=token,
        mesh_file=_mesh(tmp_path, "airframe", "farfield"), threads=1,
    )
    token.cancel()
    with pytest.raises(RunCancelledError):
        analysis.execute()
    assert fake_su2 == []


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"flow_model": None}, "Set flow_model: one of euler, navier_stokes, rans"),
        ({"flow_model": "rans"}, "needs turbulence_model: one of sa, sst"),
        ({"turbulence_model": "sa"}, "for flow_model=rans only"),
        ({"mach_list": (0.2,)}, "Mach numbers must lie"),
        ({"alpha_list_deg": ()}, "at least one"),
        ({"iterations": 5}, "iterations"),
        ({"threads": 0}, "threads"),
        ({"mesh_file": "missing.su2"}, "does not exist"),
        ({"mach_list": tuple(1.0 + 0.1 * i for i in range(61))}, "more than"),
    ],
)
def test_bad_settings_are_refused(fake_su2: list[str], settings: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        SU2Analysis().setup(
            BaseVehicleConfig.from_toml(HARPOON), enable_logging=False,
            **{"flow_model": "euler", **settings},
        )


def test_a_mesh_without_the_markers_is_refused(tmp_path: Path, fake_su2: list[str]) -> None:
    with pytest.raises(ValueError, match="markers"):
        SU2Analysis().setup(
            BaseVehicleConfig.from_toml(HARPOON), flow_model="euler", enable_logging=False,
            mesh_file=_mesh(tmp_path, "wall", "farfield"),
        )


def test_missing_su2_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(su2_runner, "su2_status", lambda: ("", su2_runner.MISSING_MESSAGE))
    with pytest.raises(RuntimeError, match="SU2_CFD not found"):
        SU2Analysis().setup(BaseVehicleConfig.from_toml(HARPOON), flow_model="euler", enable_logging=False)


@needs_both
def test_a_cone_matches_conical_flow_theory() -> None:
    """A 10 deg cone at Mach 2 with a short afterbody, at 0 and 2 deg.

    The forebody drag is the cone's surface pressure coefficient, Cp = 0.1045 from the
    Taylor-Maccoll solution. Slender-body theory gives a normal-force slope of 2 per rad on
    the base area, acting at 2/3 of the cone length; the short afterbody moves it slightly
    aft. A moment of the wrong sign would put the aerodynamic center ahead of the nose.
    """
    shock = solve_conical_shock(2.0, math.radians(10.0))
    assert shock is not None

    def isentropic(mach: float) -> float:
        return (1.0 + (GAMMA_AIR - 1.0) / 2.0 * mach**2) ** (GAMMA_AIR / (GAMMA_AIR - 1.0))

    pressure_ratio = shock.pt_ratio * isentropic(2.0) / isentropic(shock.mach_cone_surface)
    cp = (pressure_ratio - 1.0) / (GAMMA_AIR / 2.0 * 2.0**2)
    nose = 0.1 / math.tan(math.radians(10.0))
    cone = BaseVehicleConfig.model_validate(
        {"name": "Cone", "bodies": {"cone": {"type": "axisymmetric_body", "length": nose + 0.05,
                                             "diameter": 0.2, "nose_type": "conical", "nose_length": nose}}}
    )
    analysis = SU2Analysis()
    analysis.setup(
        cone, flow_model="euler", enable_logging=False, alpha_list_deg=(0.0, 2.0), cells_per_diameter=10,
        iterations=1500, threads=max(1, (os.cpu_count() or 2) // 2), cg_from_nose=0.0,
    )
    results = analysis.execute()
    level = results.points[0]
    assert all(point.converged for point in results.points)
    assert level.cd_forebody == pytest.approx(cp, rel=0.04)
    assert abs(level.cl) < 0.01
    assert results.cn_alpha == pytest.approx(2.0, rel=0.05)
    assert results.summaries[0].cm_alpha is not None and results.summaries[0].cm_alpha < 0.0
    assert results.x_ac is not None
    assert 2.0 / 3.0 * nose < results.x_ac < 0.76 * nose


@needs_both
def test_su2_runs_rans_on_a_mesh_with_boundary_layers() -> None:
    """A few iterations on a coarse mesh: SU2 takes the prisms and writes the wall values."""
    nose = 0.1 / math.tan(math.radians(10.0))
    cone = BaseVehicleConfig.model_validate(
        {"name": "Cone", "bodies": {"cone": {"type": "axisymmetric_body", "length": nose + 0.05,
                                             "diameter": 0.2, "nose_type": "conical", "nose_length": nose}}}
    )
    analysis = SU2Analysis()
    analysis.setup(
        cone, flow_model="rans", turbulence_model="sa", enable_logging=False,
        alpha_list_deg=(0.0,), cells_per_diameter=6, layer_growth=1.6, iterations=60,
        threads=max(1, (os.cpu_count() or 2) // 2), cg_from_nose=0.0,
    )
    results = analysis.execute()
    point = results.points[0]
    assert results.n_prisms is not None and results.n_prisms > 0
    assert point.cd_friction is not None and point.cd_pressure is not None
    assert 0.0 < point.cd_friction < point.cd_pressure
    assert point.cd_pressure + point.cd_friction == pytest.approx(point.cd, abs=2e-5)
    assert point.y_plus is not None and 0.1 < point.y_plus < 3.0
    assert not point.converged
    assert any("did not converge" in note for note in results.assumptions)
