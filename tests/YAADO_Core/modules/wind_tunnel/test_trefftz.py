"""Tests for the Trefftz-plane minimum induced drag."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from Terminal.solvers import REPAIRED_SOLVERS, execute_solver
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.induced_drag.analysis import (
    TrefftzInducedDragResults,
)
from YAADO_Core.modules.wind_tunnel.methods.induced_drag.trefftz import (
    LiftingLine,
    TrefftzSolution,
    minimum_induced_drag,
    wing_line,
)

ALVRJ = Path(__file__).resolve().parents[4] / "Hangar/examples/ALVRJ/ALVRJ.toml"
LIFT, SPEED, RHO, SPAN = 1000.0, 30.0, 1.2, 10.0
# Lateral centre of an elliptic half-wing load, from the plane of symmetry.
ELLIPTIC_ARM = 4.0 / (3.0 * math.pi) * SPAN / 2.0


def solve(*lines: LiftingLine, **kwargs: float) -> TrefftzSolution:
    return minimum_induced_drag(lines, LIFT, SPEED, RHO, **kwargs)  # type: ignore[arg-type]


def test_planar_wing_is_elliptic() -> None:
    result = solve(wing_line(SPAN))
    assert result.span_efficiency_factor == pytest.approx(1.0, abs=1e-9)
    assert result.lift == pytest.approx(LIFT)
    q = 0.5 * RHO * SPEED**2
    assert result.induced_drag == pytest.approx(LIFT**2 / (math.pi * q * SPAN**2))
    ellipse = np.sqrt(1.0 - (2.0 * np.array(result.y) / SPAN) ** 2)
    root = 4.0 * LIFT / (math.pi * RHO * SPEED * SPAN)
    np.testing.assert_allclose(result.circulation, root * ellipse, rtol=1e-4)


@pytest.mark.parametrize(("height_ratio", "expected"), [(0.10, 0.820), (0.14, 0.769), (0.15, 0.757)])
def test_vertical_winglets(height_ratio: float, expected: float) -> None:
    result = solve(wing_line(SPAN, winglet_height=height_ratio * SPAN))
    assert result.span_efficiency_factor == pytest.approx(expected, abs=0.002)


def test_munk_condition_normal_wash_follows_cos_dihedral() -> None:
    # Munk: at minimum drag the normal wash is constant on the wing and zero on a
    # vertical surface.
    result = solve(wing_line(SPAN, winglet_height=1.4))
    wash = np.array(result.normal_wash)
    # Points next to the wing-winglet corner carry the local discretisation error.
    y, z = np.array(result.y), np.array(result.z)
    on_wing = (np.abs(z) < 1e-9) & (np.abs(y) < 0.8 * SPAN / 2.0)
    winglet = z > 0.3
    level = wash[on_wing].mean()
    np.testing.assert_allclose(wash[on_wing], level, rtol=2e-3)
    np.testing.assert_allclose(wash[winglet], 0.0, atol=2e-2 * level)


def test_stagger_does_not_change_drag() -> None:
    assert solve(wing_line(SPAN, sweep_deg=40.0)).induced_drag == pytest.approx(
        solve(wing_line(SPAN)).induced_drag
    )


def test_two_wings_far_apart_halve_the_drag() -> None:
    upper = LiftingLine(((0.0, -5.0, 1000.0), (0.0, 5.0, 1000.0)))
    result = solve(wing_line(SPAN), upper)
    assert result.span_efficiency_factor == pytest.approx(0.5, abs=1e-3)


@pytest.mark.parametrize(("fraction", "expected"), [(0.9, 1.08), (0.8, 1.32)])
def test_swept_wing_with_forced_pitching_moment(fraction: float, expected: float) -> None:
    sweep = 30.0
    elliptic_x = ELLIPTIC_ARM * math.tan(math.radians(sweep))
    result = solve(
        wing_line(SPAN, sweep_deg=sweep), pitching_moment=-fraction * LIFT * elliptic_x
    )
    assert result.pitching_moment == pytest.approx(-fraction * LIFT * elliptic_x)
    assert result.span_efficiency_factor == pytest.approx(expected, abs=0.01)


def test_tail_allows_trim_of_unswept_wing() -> None:
    tail = LiftingLine(((5.0, -1.5, 0.5), (5.0, 1.5, 0.5)))
    result = solve(wing_line(SPAN), tail, pitching_moment=0.0, x_cg=0.3, moment_offset=-200.0)
    assert result.pitching_moment == pytest.approx(0.0, abs=1e-6)
    assert result.lift == pytest.approx(LIFT)


@pytest.mark.parametrize("ratio", [0.95, 0.9])
def test_root_bending_moment_matches_fourier_lifting_line(ratio: float) -> None:
    # Independent solution: circulation sum(A_n sin n*theta), drag ~ sum(n A_n^2).
    theta = np.linspace(0.0, np.pi / 2.0, 20001)
    modes = np.arange(1, 400, 2)
    moments = np.array(
        [np.trapezoid(np.sin(n * theta) * np.cos(theta) * np.sin(theta), theta) for n in modes]
    )
    stiffness = np.sum((moments[1:] / moments[0]) ** 2 / modes[1:])
    expected = 1.0 + (1.0 - ratio) ** 2 / stiffness

    bending = ratio * LIFT / 2.0 * ELLIPTIC_ARM
    result = solve(wing_line(SPAN), root_bending_moment=bending)
    assert result.root_bending_moment_right == pytest.approx(bending)
    assert result.root_bending_moment_left == pytest.approx(bending)
    assert result.span_efficiency_factor == pytest.approx(expected, rel=2e-3)


def test_trim_of_unswept_single_wing_is_rejected() -> None:
    with pytest.raises(ValueError, match="not independent"):
        solve(wing_line(SPAN), pitching_moment=0.0, x_cg=0.5)


@pytest.mark.parametrize(
    "nodes",
    [
        ((0.0, 0.0, 0.0),),
        ((0.0, 1.0, 0.0), (0.0, 0.0, 0.0)),
        ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),
    ],
)
def test_bad_lines_are_rejected(nodes: tuple[tuple[float, float, float], ...]) -> None:
    with pytest.raises(ValueError):
        LiftingLine(nodes)


def test_solver_runs_on_a_vehicle_wing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vehicle = BaseVehicleConfig.from_toml(ALVRJ)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "trefftz_induced_drag")
    monkeypatch.chdir(tmp_path)
    run = execute_solver(descriptor, vehicle, {"winglet_height": 0.1})
    assert run.output_dir is not None
    assert list(Path(run.output_dir).rglob("load_distribution.png"))
    assert any("stall" in warning for warning in run.warnings)
    assert run.results.lift == pytest.approx(vehicle.total_mass * G0)  # type: ignore[attr-defined,operator]
    assert isinstance(run.results, TrefftzInducedDragResults)
    assert run.results.span_efficiency_factor < 1.0
    assert run.results.solution.lift == pytest.approx(run.results.lift)


@pytest.mark.parametrize("width", [0.002, 0.02, 0.1])
def test_collinear_extra_nodes_change_nothing(width: float) -> None:
    ys = (-5.0, -width / 2.0, width / 2.0, 5.0)
    line = LiftingLine(tuple((0.0, y, 0.0) for y in ys))
    assert solve(line).span_efficiency_factor == pytest.approx(1.0, abs=1e-9)


def test_short_step_between_bends() -> None:
    nodes = ((-5.0, 0.0), (-0.5, 0.0), (-0.5, 0.05), (0.5, 0.05), (0.5, 0.0), (5.0, 0.0))
    line = LiftingLine(tuple((0.0, y, z) for y, z in nodes))
    with pytest.raises(ValueError, match="too short"):
        solve(line)
    assert solve(line, panels_per_line=640).span_efficiency_factor == pytest.approx(1.0, abs=2e-3)


@pytest.mark.parametrize("gap", [0.0, 0.001, 0.01, 0.02, 0.05])
def test_wing_and_tail_too_close_are_rejected(gap: float) -> None:
    tail = LiftingLine(((5.0, -1.5, gap), (5.0, 1.5, gap)))
    with pytest.raises(ValueError, match="closer"):
        solve(wing_line(SPAN), tail)


@pytest.mark.parametrize("gap", [0.1, 0.2])
def test_wing_and_tail_one_panel_apart(gap: float) -> None:
    tail = LiftingLine(((5.0, -1.5, gap), (5.0, 1.5, gap)))
    assert solve(wing_line(SPAN), tail).span_efficiency_factor == pytest.approx(1.0, abs=0.01)


@pytest.mark.parametrize(("winglet", "ratio"), [(0.0, 1.5), (1.0, 1.5)])
def test_solver_bending_limit_never_raises_the_load(winglet: float, ratio: float) -> None:
    vehicle = BaseVehicleConfig.from_toml(ALVRJ)
    descriptor = next(d for d in REPAIRED_SOLVERS if d.solver_id == "trefftz_induced_drag")

    def factor(**params: float) -> float:
        run = execute_solver(
            descriptor, vehicle, {"winglet_height": winglet * 0.05, **params}, enable_logging=False
        )
        assert isinstance(run.results, TrefftzInducedDragResults)
        return run.results.span_efficiency_factor

    assert factor(root_bending_ratio=ratio) == pytest.approx(factor())
    assert factor(root_bending_ratio=0.8) > factor()
