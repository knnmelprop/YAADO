"""Tests of the multi-point twist optimisation."""

from __future__ import annotations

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
    return BaseVehicleConfig(name="swept_demo", aero_surfaces={"wing": wing})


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
