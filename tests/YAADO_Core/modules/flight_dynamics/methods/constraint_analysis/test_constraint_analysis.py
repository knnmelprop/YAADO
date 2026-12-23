"""Tests of the constraint analysis."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from Terminal.solvers import REPAIRED_SOLVERS, execute_solver
from YAADO_Core.Foundation.constants import G0, RHO0_ISA
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.methods.constraint_analysis.analysis import (
    ConstraintAnalysis,
    ConstraintResults,
    plot_constraints,
)

REPO_ROOT = Path(__file__).resolve().parents[6]
HARPOON_TOML = REPO_ROOT / "Hangar" / "examples" / "AGM-84_HARPOON" / "AGM-84_HARPOON.toml"
UAV = {"mass": 25.0, "thrust": 180.0, "wing_area": 0.9, "aspect_ratio": 8.0}


def _run(vehicle: BaseVehicleConfig | None = None, **params: float) -> ConstraintResults:
    analysis = ConstraintAnalysis("constraint_analysis")
    analysis.setup(vehicle or BaseVehicleConfig(name="uav"), enable_logging=False, **params)
    return analysis.execute()


def test_curves_match_hand_calculation() -> None:
    results = _run(**UAV, cruise_altitude=0.0)
    req = results.requirements
    loading = 25.0 * G0 / 0.9
    k = 1.0 / (math.pi * 0.8 * 8.0)
    q = 0.5 * RHO0_ISA * 45.0**2
    turn = q * 0.03 / loading + k * 2.0**2 * loading / q

    curves = req.thrust_to_weight(np.array([loading]))

    assert curves["turn"][0] == pytest.approx(turn, rel=1e-3)
    assert results.max_wing_loading == pytest.approx(0.5 * RHO0_ISA * 20.0**2 * 1.4)
    assert results.thrust_to_weight == pytest.approx(180.0 / (25.0 * G0))


def test_feasible_design_point() -> None:
    results = _run(**UAV)

    assert results.feasible
    assert results.required_thrust <= results.thrust
    assert results.max_mass is not None and results.max_mass >= results.mass


def test_infeasible_is_a_result_that_names_what_binds() -> None:
    results = _run(**{**UAV, "thrust": 40.0})

    assert not results.feasible
    assert results.verdict.startswith("NOT MET")
    assert results.binding_constraint in {"cruise", "climb", "turn", "takeoff"}
    assert results.required_thrust > 40.0


def test_stall_speed_binds_a_small_wing() -> None:
    results = _run(**{**UAV, "wing_area": 0.4, "thrust": 2000.0}, takeoff_distance=1000.0)

    assert not results.feasible
    assert results.binding_constraint == "stall"


def test_max_mass_is_on_the_boundary() -> None:
    first = _run(**UAV)
    assert first.max_mass is not None

    at_limit = _run(**{**UAV, "mass": first.max_mass})
    above = _run(**{**UAV, "mass": 1.02 * first.max_mass})

    assert at_limit.feasible or at_limit.required_thrust == pytest.approx(at_limit.thrust)
    assert not above.feasible


def test_missing_inputs_are_named() -> None:
    with pytest.raises(ValueError, match="mass, thrust, wing_area, aspect_ratio"):
        _run()


def test_reads_the_vehicle_file_and_reports_starting_values() -> None:
    vehicle = BaseVehicleConfig.from_toml(HARPOON_TOML)
    descriptor = next(s for s in REPAIRED_SOLVERS if s.solver_id == "constraint_analysis")

    run = execute_solver(descriptor, vehicle, {"cl_max": 1.2}, enable_logging=False)

    results = run.results
    assert isinstance(results, ConstraintResults)
    assert results.thrust == pytest.approx(2940.0)
    assert results.mass == vehicle.total_mass
    assert any("To meet all requirements" in w for w in run.warnings) is not results.feasible
    assert not any("cl_max =" in a for a in results.assumptions)


def test_plot_marks_the_design_point() -> None:
    figure = plot_constraints(_run(**UAV))

    labels = [line.get_label() for line in figure.axes[0].get_lines()]
    assert "design point" in labels
    assert "takeoff" in labels
