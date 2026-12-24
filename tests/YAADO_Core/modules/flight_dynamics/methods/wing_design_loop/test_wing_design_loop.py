"""Tests of the loop from requirements to a twisted wing."""

from __future__ import annotations

from typing import Any

import pytest

from Terminal.solvers import REPAIRED_SOLVERS, execute_solver
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.methods.wing_design_loop.analysis import (
    WingDesignResults,
    sized_vehicle,
)
from YAADO_Core.modules.flight_dynamics.methods.wing_design_loop.mass import (
    airframe_mass,
    converge_mass,
)
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import avl_problem

pytestmark = pytest.mark.skipif(avl_problem() is not None, reason="AVL is not available")

SOLVER = next(s for s in REPAIRED_SOLVERS if s.solver_id == "wing_design_loop")


def _vehicle() -> BaseVehicleConfig:
    return BaseVehicleConfig(name="uav")


def _run(**params: Any) -> WingDesignResults:
    given = {"mass": 20.0, "thrust": 100.0, "aspect_ratio": 8.0, **params}
    run = execute_solver(SOLVER, _vehicle(), given, enable_logging=False)
    assert isinstance(run.results, WingDesignResults)
    return run.results


def test_planform_carries_the_design_wing_loading() -> None:
    results = _run(wing_loading=250.0, iterate_mass=False)

    assert results.wing_area == pytest.approx(20.0 * G0 / 250.0)
    assert results.span**2 / results.wing_area == pytest.approx(8.0)
    assert results.cl_turn > results.cl_cruise > 0.0
    assert results.twist.points[0].cl == pytest.approx(results.cl_cruise)


def test_sized_vehicle_has_the_new_wing() -> None:
    results = _run()

    vehicle = sized_vehicle(_vehicle(), results.planform)

    wing = vehicle.aero_surfaces["wing"]
    assert wing.span == pytest.approx(results.span)


def test_weights_are_one_per_condition() -> None:
    with pytest.raises(ValueError, match="three weights"):
        _run(weights=(0.5, 0.5))


def test_an_unswept_cambered_wing_cannot_be_trimmed_by_twist() -> None:
    with pytest.raises(ValueError, match="cannot trim"):
        _run(static_margin=0.05)


def test_airframe_mass_matches_the_published_fit() -> None:
    assert airframe_mass(1.0, 1.0, 1.0) == pytest.approx(5.58 / G0)


def test_mass_and_wing_area_agree_when_converged() -> None:
    results = _run(wing_loading=250.0)

    assert results.airframe_mass is not None
    assert results.mass == pytest.approx(20.0 + results.airframe_mass, rel=1e-3)
    assert results.wing_area == pytest.approx(results.mass * G0 / 250.0)
    assert len(results.mass_passes) > 1
    assert results.planform.mass == results.mass


def test_a_mass_that_runs_away_is_an_error() -> None:
    with pytest.raises(ValueError, match="does not converge"):
        converge_mass(200.0, 50.0, 30.0, 3.0)
