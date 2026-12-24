"""Tests of the multi-point twist optimisation."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from Terminal.solvers import REPAIRED_SOLVERS, execute_solver
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import avl_problem
from YAADO_Core.modules.wind_tunnel.methods.twist_optimization.analysis import (
    TwistOptimization,
    TwistResults,
    fit_quadratic,
    mean_line_of,
    optimum_twist,
)

REPO_ROOT = Path(__file__).resolve().parents[6]
HARPOON_TOML = REPO_ROOT / "Hangar" / "examples" / "AGM-84_HARPOON" / "AGM-84_HARPOON.toml"
needs_avl = pytest.mark.skipif(avl_problem() is not None, reason=str(avl_problem()))


def _wing(**changes: Any) -> BaseVehicleConfig:
    wing = {
        "type": "wing",
        "aspect_ratio": 8.0,
        "sweep": 25.0,
        "taper_ratio": 1.0,
        "span": 2.4,
        "dihedral": 0.0,
        "airfoil_root": "NACA0009",
        **changes,
    }
    return BaseVehicleConfig.model_validate(
        {"name": "swept_demo", "aero_surfaces": {"wing": wing}}
    )


def _run(vehicle: BaseVehicleConfig, **params: Any) -> TwistResults:
    analysis = TwistOptimization("wing_twist")
    analysis.setup(vehicle, enable_logging=False, **params)
    return analysis.execute()


def test_fit_quadratic_recovers_a_quadratic() -> None:
    x = np.random.default_rng(0).uniform(-1.0, 1.0, (20, 2))
    h = np.array([[2.0, 0.5], [0.5, 1.0]])
    values = 3.0 + x @ np.array([1.0, -1.0]) + 0.5 * np.einsum("ni,ij,nj->n", x, h, x)

    c, g, hessian = fit_quadratic(x, values)

    assert c == pytest.approx(3.0)
    assert g == pytest.approx([1.0, -1.0])
    assert hessian == pytest.approx(h)


def test_optimum_meets_every_lift_coefficient() -> None:
    cl_slopes = np.array([0.1, 0.02])
    cl = np.array([0.3, 0.8])

    twist, alphas = optimum_twist(
        np.zeros(2), np.diag([2.0, 1.0]), 0.0, cl_slopes, cl, np.array([0.5, 0.5])
    )

    assert cl_slopes[0] * alphas + cl_slopes[1] * twist[0] == pytest.approx(cl)


@needs_avl
def test_swept_wing_gains_from_washout() -> None:
    results = _run(_wing())

    assert results.twist_tip < -3.0
    assert results.drag_saving > 3.0
    assert results.span_efficiency > results.span_efficiency_untwisted
    for point in results.points:
        assert point.cl_achieved == pytest.approx(point.cl, abs=1e-6)
        assert point.cdi_own_optimum <= point.cdi * 1.001


@needs_avl
def test_single_point_has_nothing_to_compromise() -> None:
    results = _run(_wing(), cl_points=(0.5,), weights=(1.0,))

    assert results.compromise_cost == pytest.approx(0.0, abs=0.01)


def test_weights_must_match_the_points() -> None:
    with pytest.raises((ValueError, RuntimeError), match="one weight per|optvl|OptVL"):
        _run(_wing(), cl_points=(0.3, 0.5), weights=(1.0,))


@needs_avl
def test_runs_on_a_hangar_vehicle_through_the_flight_deck() -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_TOML)
    descriptor = next(s for s in REPAIRED_SOLVERS if s.solver_id == "wing_twist")

    run = execute_solver(descriptor, vehicle, enable_logging=False)

    assert isinstance(run.results, TwistResults)
    # This low-aspect-ratio wing has nothing to gain; the fit is then good to about 0.1 %.
    assert run.results.drag_saving > -0.1
    assert "does not help" in run.results.verdict
    assert run.warnings == run.results.assumptions
    assert run.results.trim_cost is None


@needs_avl
def test_unswept_twist_matches_lifting_line_for_an_elliptic_load() -> None:
    """Rectangular wing, high aspect ratio: elliptic loading needs, from lifting-line theory,
    theta(eta) - theta(0) = 2 CL / pi^2 * (sqrt(1 - eta^2) - 1) [rad].

    Three linear segments cannot follow the root of the square root at the tip, so the tip is
    only bounded.
    """
    results = _run(
        _wing(aspect_ratio=20.0, span=6.0, sweep=0.0),
        cl_points=(0.5,),
        weights=(1.0,),
        mach=0.0,
    )

    def lifting_line(eta: float) -> float:
        return math.degrees(2.0 * 0.5 / math.pi**2 * (math.sqrt(1.0 - eta**2) - 1.0))

    assert results.twist_third == pytest.approx(lifting_line(1.0 / 3.0), abs=0.15)
    assert results.twist_two_thirds == pytest.approx(lifting_line(2.0 / 3.0), abs=0.15)
    assert lifting_line(1.0) < results.twist_tip < 0.5 * lifting_line(1.0)
    assert results.span_efficiency > 0.99 > results.span_efficiency_untwisted


@needs_avl
def test_unswept_optimum_twist_scales_with_the_lift_coefficient() -> None:
    wing = _wing(sweep=0.0)

    low = _run(wing, cl_points=(0.3,), weights=(1.0,))
    high = _run(wing, cl_points=(0.6,), weights=(1.0,))

    assert high.twist_tip == pytest.approx(2.0 * low.twist_tip, rel=0.05)


@needs_avl
def test_trim_zeroes_the_moment_at_the_chosen_point() -> None:
    free = _run(_wing())
    trimmed = _run(_wing(), static_margin=0.05, trim_cl=0.5)

    moments = {point.cl: point.cm for point in trimmed.points if point.cm is not None}
    assert moments[0.5] == pytest.approx(0.0, abs=2e-4)
    assert moments[0.3] > 2e-3 > -2e-3 > moments[0.8]
    assert trimmed.trim_cost is not None and trimmed.trim_cost >= -0.1
    assert free.cg_from_apex is None and trimmed.cg_from_apex is not None


def test_trim_cl_needs_a_static_margin() -> None:
    with pytest.raises((ValueError, RuntimeError), match="static margin|optvl|OptVL"):
        _run(_wing(), trim_cl=0.5)


def test_mean_line_of_the_airfoil() -> None:
    line, camber = mean_line_of("NACA2412")
    symmetric, none = mean_line_of("NACA0009")

    assert camber == pytest.approx(2.0, rel=0.01)
    assert max(line.z) == pytest.approx(0.01, rel=0.01)
    assert none == 0.0 and max(symmetric.z) > 0.0


@needs_avl
def test_camber_changes_the_twist_that_trims() -> None:
    flat = _run(_wing(), static_margin=0.05, camber=0.0)
    cambered = _run(_wing(), static_margin=0.05, camber=2.0)

    # Camber pitches the nose down, so the wing needs more washout to trim.
    assert cambered.twist_tip < flat.twist_tip - 0.5
    assert cambered.points[1].cm == pytest.approx(0.0, abs=2e-4)


@needs_avl
def test_optimised_camber_is_no_worse_than_a_fixed_one() -> None:
    fixed = _run(_wing(), static_margin=0.05, camber=2.0)
    free = _run(_wing(), static_margin=0.05, camber=2.0, optimize_camber=True)

    assert free.span_efficiency >= fixed.span_efficiency - 1e-3
    assert free.points[1].cm == pytest.approx(0.0, abs=5e-4)


def test_camber_is_only_optimised_with_trim() -> None:
    with pytest.raises((ValueError, RuntimeError), match="static margin|optvl|OptVL"):
        _run(_wing(), optimize_camber=True)


def test_profile_drag_adds_to_the_induced_drag_and_stays_optimal():
    pytest.importorskip("neuralfoil")
    induced = _run(_wing(sweep=25.0))
    total = _run(_wing(sweep=25.0), profile_drag=True)

    assert induced.profile_cd is None
    assert total.profile_cd is not None
    assert 0.003 < total.profile_cd < 0.03
    assert total.drag_saving > -0.1
    for p in total.points:
        assert p.cdp is not None
        assert p.cdp > 0.0
    # The shared twist pays a little induced drag only if profile drag pays it back.
    best = sum(p.weight * (p.cdi + p.cdp) for p in total.points)
    pairs = zip(total.points, induced.points, strict=True)
    other = sum(p.weight * (q.cdi + p.cdp) for p, q in pairs)
    assert best <= other * 1.01
