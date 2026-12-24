"""Tests of the constraint analysis."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scipy.integrate import quad

from Terminal.solvers import REPAIRED_SOLVERS, execute_solver
from YAADO_Core.Foundation.constants import G0, RHO0_ISA
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.methods.constraint_analysis.analysis import (
    ConstraintAnalysis,
    ConstraintResults,
    Requirements,
    plot_constraints,
)

REPO_ROOT = Path(__file__).resolve().parents[6]
HARPOON_TOML = REPO_ROOT / "Hangar" / "examples" / "AGM-84_HARPOON" / "AGM-84_HARPOON.toml"
UAV: dict[str, Any] = {"mass": 25.0, "thrust": 180.0, "wing_area": 0.9, "aspect_ratio": 8.0}


def _run(vehicle: BaseVehicleConfig | None = None, **params: Any) -> ConstraintResults:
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


def test_matches_adrpy() -> None:
    """Cruise, turn and take-off against ADRpy 0.2.6 (A. Sobester, University of Southampton).

    ADRpy is a separate implementation of the Gudmundsson constraint relations. The reference
    values are its ``twrequired_crs``, ``thrusttoweight_sustainedturn`` and
    ``thrusttoweight_takeoff`` at W/S = 1500 and 3000 Pa, with k = 0.05, C_Dmin = 0.02, 250 kt
    cruise and 200 kt 2 g turn at 5000 m, and a 1200 m ground run with C_Lmax = 1.6. ADRpy
    averages the ground friction and drag as 0.5 (C_D/C_L + mu), so only the inertial term of
    the take-off is compared, with both set to zero here.
    """
    values = dict(ConstraintAnalysis.DEFAULTS)
    values.update(
        cd0=0.02,
        oswald_efficiency=1.0 / (math.pi * 7.3 * 0.05),
        cl_max_takeoff=1.6,
        cruise_speed=128.6111,
        cruise_altitude=5000.0,
        turn_load_factor=2.0,
        turn_speed=102.88888,
        takeoff_distance=1200.0,
        rolling_friction=0.0,
        cd_takeoff=0.0,
        thrust_lapse_exponent=0.0,
    )
    curves = Requirements(aspect_ratio=7.3, **values).thrust_to_weight(np.array([1500.0, 3000.0]))
    adrpy_friction_and_drag = 0.5 * 0.04 / 0.9 + 0.5 * 0.02

    assert curves["cruise"] == pytest.approx([0.09349237, 0.06522523], rel=1e-3)
    assert curves["turn"] == pytest.approx([0.12894677, 0.17996745], rel=1e-3)
    assert curves["takeoff"] == pytest.approx(
        np.array([0.11091207, 0.18960191]) - adrpy_friction_and_drag, rel=1e-3
    )


def test_climb_matches_adrpy() -> None:
    """``twrequired_clm`` of ADRpy 0.2.6: 100 kt and 2000 ft/min at sea level, k = 0.05."""
    values = dict(ConstraintAnalysis.DEFAULTS)
    values.update(
        cd0=0.02,
        oswald_efficiency=1.0 / (math.pi * 7.3 * 0.05),
        climb_speed=51.44444,
        climb_rate=10.16,
    )

    curves = Requirements(aspect_ratio=7.3, **values).thrust_to_weight(np.array([1500.0, 3000.0]))

    assert curves["climb"] == pytest.approx([0.26357106, 0.29722751], rel=1e-3)


@pytest.mark.parametrize(
    ("wing_loading", "takeoff_distance", "friction", "cd", "cl"),
    [
        (270.0, 100.0, 0.04, 0.05, 0.6),
        (1500.0, 500.0, 0.10, 0.08, 0.3),
        (3000.0, 1200.0, 0.02, 0.04, 0.9),
    ],
)
def test_takeoff_reaches_lift_off_in_the_ground_run(
    wing_loading: float, takeoff_distance: float, friction: float, cd: float, cl: float
) -> None:
    """Integrate the ground run at the required thrust, with friction and drag."""
    values = dict(ConstraintAnalysis.DEFAULTS)
    values.update(
        takeoff_distance=takeoff_distance, rolling_friction=friction, cd_takeoff=cd, cl_takeoff=cl
    )
    req = Requirements(aspect_ratio=8.0, **values)
    thrust_to_weight = req.thrust_to_weight(np.array([wing_loading]))["takeoff"][0]
    lift_off = 1.1 * math.sqrt(2.0 * wing_loading / (RHO0_ISA * req.cl_max_takeoff))

    def distance_per_speed(speed: float) -> float:
        q_over_w = 0.5 * RHO0_ISA * speed**2 / wing_loading
        acceleration = G0 * (thrust_to_weight - q_over_w * cd - friction * (1.0 - q_over_w * cl))
        return speed / acceleration

    distance, _ = quad(distance_per_speed, 0.0, lift_off)

    assert distance == pytest.approx(takeoff_distance, rel=0.02)
