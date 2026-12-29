"""Launch angle for maximum range, found with OpenMDAO.

This is the first OpenMDAO loop in ``FlightDeck``. It follows the "hidden OpenMDAO"
rule of the FlightDeck README: the caller passes a vehicle and gets a typed result, and
never builds an ``openmdao.api.Problem`` themselves.

The simulation has no analytic derivatives, so the driver is SLSQP with finite
differences (step ``fd_step_deg``, default 0.5 deg). SLSQP needs far fewer simulations
than a gradient-free method such as COBYLA for one smooth design variable, and the range
is smooth in the launch angle: the ODE is integrated with tight tolerances, so a 0.5 deg
step is well above the numerical noise.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, ClassVar

import numpy as np
import openmdao.api as om

from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.units import Degrees, Meters
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
    BoosterParams,
    PointMass3DOFBoostAnalysis,
    ThrustDirectionMode,
    derive_trajectory_metrics,
    integrate_boost_phase,
    resolve_booster_params_from_vehicle,
)

DEFAULT_ANGLE_BOUNDS_DEG: tuple[float, float] = (5.0, 85.0)
DEFAULT_INITIAL_ANGLE_DEG: float = 30.0
"""Start below the usual optimum (about 35-50 deg): at 45 deg the gradient is often
already near zero and SLSQP stops at once."""
DEFAULT_FD_STEP_DEG: float = 0.5
DEFAULT_TOLERANCE: float = 1e-6
DEFAULT_MAX_ITERATIONS: int = 50
RANGE_SCALER: float = 1.0e-4
"""Scales the range [m] to order 1 for the optimizer (the sign is set by the maximization)."""


@dataclass(frozen=True)
class LaunchAngleSearch:
    """Settings of the launch-angle search.

    Attributes:
        bounds_deg: Lower and upper bound of the launch angle [deg].
        initial_angle_deg: Starting angle for the optimizer [deg], inside the bounds.
        fd_step_deg: Forward finite-difference step of the gradient [deg].
        tolerance: SLSQP convergence tolerance (on the scaled range).
        max_iterations: Maximum number of SLSQP iterations.
    """

    bounds_deg: tuple[float, float] = DEFAULT_ANGLE_BOUNDS_DEG
    initial_angle_deg: float = DEFAULT_INITIAL_ANGLE_DEG
    fd_step_deg: float = DEFAULT_FD_STEP_DEG
    tolerance: float = DEFAULT_TOLERANCE
    max_iterations: int = DEFAULT_MAX_ITERATIONS

    def __post_init__(self) -> None:
        """Validate the bounds, the starting angle and the step.

        Raises:
            ValueError: If the bounds are not ordered inside 0-90 deg (the forward
                difference step included), or the initial angle is outside them.
        """
        lower, upper = self.bounds_deg
        if self.fd_step_deg <= 0.0:
            raise ValueError("fd_step_deg must be positive.")
        if not 0.0 <= lower < upper <= 90.0 - self.fd_step_deg:
            raise ValueError(
                f"bounds_deg must satisfy 0 <= lower < upper <= {90.0 - self.fd_step_deg:g} "
                "(90 deg minus the finite-difference step)."
            )
        if not lower <= self.initial_angle_deg <= upper:
            raise ValueError("initial_angle_deg must lie inside bounds_deg.")


@dataclass(frozen=True)
class LaunchAngleOptimum:
    """Result of the launch-angle optimization.

    Attributes:
        launch_angle_deg: Launch angle that gives the maximum range [deg].
        flight_range: Maximum ground range at that angle [m].
        n_simulations: Number of 3-DOF simulations run, finite-difference ones included.
    """

    launch_angle_deg: Degrees
    flight_range: Meters
    n_simulations: int


class LaunchAngleRangeComponent(om.ExplicitComponent):  # type: ignore[misc]
    """OpenMDAO component: launch angle in, full-flight ground range out.

    Runs the same integration as :class:`PointMass3DOFBoostAnalysis` with
    ``stop_at_burnout=False``. The partial derivative is a finite difference.
    """

    def initialize(self) -> None:
        """Declare the options: the resolved booster parameters and the FD step."""
        self.options.declare("params", types=BoosterParams)
        self.options.declare("fd_step_deg", types=float, default=DEFAULT_FD_STEP_DEG)
        self.n_simulations: int = 0

    def setup(self) -> None:
        """Declare the input, the output and the finite-difference partial."""
        self.add_input("launch_angle_deg", val=DEFAULT_INITIAL_ANGLE_DEG)
        self.add_output("flight_range", val=0.0)
        self.declare_partials(
            "flight_range",
            "launch_angle_deg",
            method="fd",
            step=self.options["fd_step_deg"],
        )

    def compute(self, inputs: Any, outputs: Any) -> None:
        """Simulate the flight at the given launch angle and return its range."""
        params = replace(
            self.options["params"],
            launch_angle_deg=float(inputs["launch_angle_deg"][0]),
        )
        solution = integrate_boost_phase(params)
        metrics, _, _ = derive_trajectory_metrics(solution, params)
        if not metrics.ground_impact:
            raise RuntimeError(
                f"The flight at {params.launch_angle_deg:.2f} deg does not reach the ground "
                f"within t_max_s = {params.t_max_s:g} s, so its range is not known. "
                "Increase t_max_s."
            )
        outputs["flight_range"] = metrics.final_x
        self.n_simulations += 1


def optimize_launch_angle(
    vehicle: BaseVehicleConfig,
    *,
    bounds_deg: tuple[float, float] = DEFAULT_ANGLE_BOUNDS_DEG,
    initial_angle_deg: float = DEFAULT_INITIAL_ANGLE_DEG,
    altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
    ground_altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M,
    fins_name: str | None = None,
    motor_name: str | None = None,
    body_name: str | None = None,
    t_max_s: float = PointMass3DOFBoostAnalysis.DEFAULT_T_MAX_S,
    wind_speed_ms: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SPEED_MS,
    wind_ref_height_m: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_REF_HEIGHT_M,
    wind_shear_exponent: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SHEAR_EXPONENT,
    rail_length_m: float = PointMass3DOFBoostAnalysis.DEFAULT_RAIL_LENGTH_M,
    thrust_direction: ThrustDirectionMode = PointMass3DOFBoostAnalysis.DEFAULT_THRUST_DIRECTION,
    pitch_over_time_s: float = PointMass3DOFBoostAnalysis.DEFAULT_PITCH_OVER_TIME_S,
    burnout_elevation_deg: float | None = None,
    motor_file: str | None = None,
    fd_step_deg: float = DEFAULT_FD_STEP_DEG,
    tolerance: float = DEFAULT_TOLERANCE,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
) -> LaunchAngleOptimum:
    """Find the launch angle that maximizes the ground range of the 3-DOF flight.

    Args:
        vehicle: Validated vehicle configuration.
        bounds_deg: Lower and upper bound of the launch angle [deg].
        initial_angle_deg: Starting angle for the optimizer [deg], inside the bounds.
        altitude_m: Launch altitude [m].
        ground_altitude_m: Ground plane altitude [m].
        fins_name: Optional fin set name, as for the 3-DOF analysis.
        motor_name: Optional motor name.
        body_name: Optional body name.
        t_max_s: Maximum flight duration [s].
        wind_speed_ms: Wind at the reference height, positive is a tailwind [m/s].
        wind_ref_height_m: Height above ground of the reference wind [m].
        wind_shear_exponent: Power-law exponent of the wind profile.
        rail_length_m: Launch rail length [m]; 0 means no rail.
        thrust_direction: ``"fixed"``, ``"gravity_turn"`` or ``"pitch_schedule"``.
        pitch_over_time_s: Start of the pitch schedule [s after ignition].
        burnout_elevation_deg: Thrust elevation at burnout for the pitch schedule [deg].
        motor_file: RASP ``.eng`` file with a motor to fly instead of the vehicle's.
        fd_step_deg: Finite-difference step of the gradient [deg].
        tolerance: SLSQP convergence tolerance (on the scaled range).
        max_iterations: Maximum number of SLSQP iterations.

    Returns:
        The optimal angle, the maximum range and the number of simulations run.

    Raises:
        TypeError: If ``vehicle`` is not a :class:`BaseVehicleConfig`.
        ValueError: If the bounds are not ordered or the initial angle is outside them.
        RuntimeError: If the optimizer fails or a flight does not reach the ground.
    """
    if not isinstance(vehicle, BaseVehicleConfig):
        raise TypeError(
            f"vehicle must be a BaseVehicleConfig, got {type(vehicle).__name__}"
        )
    search = LaunchAngleSearch(
        bounds_deg=bounds_deg,
        initial_angle_deg=initial_angle_deg,
        fd_step_deg=fd_step_deg,
        tolerance=tolerance,
        max_iterations=max_iterations,
    )
    params = resolve_booster_params_from_vehicle(
        vehicle,
        launch_angle_deg=initial_angle_deg,
        altitude_m=altitude_m,
        ground_altitude_m=ground_altitude_m,
        fins_name=fins_name,
        motor_name=motor_name,
        body_name=body_name,
        stop_at_burnout=False,
        t_max_s=t_max_s,
        wind_speed_ms=wind_speed_ms,
        wind_ref_height_m=wind_ref_height_m,
        wind_shear_exponent=wind_shear_exponent,
        rail_length_m=rail_length_m,
        thrust_direction=thrust_direction,
        pitch_over_time_s=pitch_over_time_s,
        burnout_elevation_deg=burnout_elevation_deg,
        motor_file=motor_file,
    )
    return optimize_launch_angle_for_params(params, search)


def optimize_launch_angle_for_params(
    params: BoosterParams, search: LaunchAngleSearch
) -> LaunchAngleOptimum:
    """Find the launch angle for maximum range from already resolved booster parameters.

    Args:
        params: Booster parameters (``stop_at_burnout=False``); the launch angle is varied.
        search: Bounds, starting angle and driver settings.

    Returns:
        The optimal angle, the maximum range and the number of simulations run.

    Raises:
        RuntimeError: If the optimizer fails or a flight does not reach the ground.
    """
    lower, upper = search.bounds_deg
    params = replace(params, launch_angle_deg=search.initial_angle_deg, stop_at_burnout=False)
    component = LaunchAngleRangeComponent(params=params, fd_step_deg=search.fd_step_deg)
    problem = om.Problem(reports=False)
    problem.model.add_subsystem("range", component, promotes=["*"])
    problem.model.add_design_var("launch_angle_deg", lower=lower, upper=upper)
    problem.model.add_objective("flight_range", scaler=-RANGE_SCALER)
    problem.driver = om.ScipyOptimizeDriver(
        optimizer="SLSQP",
        tol=search.tolerance,
        maxiter=search.max_iterations,
        disp=False,
    )
    problem.setup(check=False)
    problem.set_val("launch_angle_deg", search.initial_angle_deg)
    driver_result = problem.run_driver()
    if not driver_result.success:
        raise RuntimeError("Launch angle optimization did not converge.")

    return LaunchAngleOptimum(
        launch_angle_deg=float(np.squeeze(problem.get_val("launch_angle_deg"))),
        flight_range=float(np.squeeze(problem.get_val("flight_range"))),
        n_simulations=component.n_simulations,
    )


@dataclass(frozen=True)
class LaunchAngleOptimizerResults(BaseAnalysisResults):
    """Launch angle for maximum range, as an analysis result.

    Attributes:
        launch_angle_deg: Launch angle that gives the maximum range.
        flight_range: Maximum ground range at that angle.
        n_simulations: Number of 3-DOF simulations run, finite-difference ones included.
        assumptions: What the flight assumes about a motor from a file.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = (
        "launch_angle_deg",
        "flight_range",
        "n_simulations",
    )

    launch_angle_deg: Degrees
    flight_range: Meters
    n_simulations: int
    assumptions: tuple[str, ...] = ()


class LaunchAngleOptimizerAnalysis(BaseAnalysis[LaunchAngleOptimizerResults]):
    """Launch angle for maximum range, run through the common analysis interface.

    This lets the Flight Deck and the bare mode run :func:`optimize_launch_angle`.

    Example:
        analysis = LaunchAngleOptimizerAnalysis()
        analysis.setup(vehicle, fins_name="aft_control_fins")
        optimum = analysis.execute()
    """

    fidelity = FidelityLevel.LEVEL_0

    def __init__(self, name: str = "launch_angle_optimizer") -> None:
        super().__init__(name)
        self._params: BoosterParams | None = None
        self._search: LaunchAngleSearch | None = None

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        lower_bound_deg: float = DEFAULT_ANGLE_BOUNDS_DEG[0],
        upper_bound_deg: float = DEFAULT_ANGLE_BOUNDS_DEG[1],
        initial_angle_deg: float = DEFAULT_INITIAL_ANGLE_DEG,
        altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
        ground_altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M,
        t_max_s: float = PointMass3DOFBoostAnalysis.DEFAULT_T_MAX_S,
        fins_name: str | None = None,
        motor_name: str | None = None,
        body_name: str | None = None,
        wind_speed_ms: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SPEED_MS,
        wind_ref_height_m: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_REF_HEIGHT_M,
        wind_shear_exponent: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SHEAR_EXPONENT,
        rail_length_m: float = PointMass3DOFBoostAnalysis.DEFAULT_RAIL_LENGTH_M,
        thrust_direction: ThrustDirectionMode = PointMass3DOFBoostAnalysis.DEFAULT_THRUST_DIRECTION,
        pitch_over_time_s: float = PointMass3DOFBoostAnalysis.DEFAULT_PITCH_OVER_TIME_S,
        burnout_elevation_deg: float | None = None,
        motor_file: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Resolve the booster parameters and the search settings.

        Args:
            vehicle: Validated vehicle configuration.
            lower_bound_deg: Lowest launch angle searched [deg].
            upper_bound_deg: Highest launch angle searched [deg].
            initial_angle_deg: Starting angle [deg], inside the bounds.
            altitude_m: Launch altitude [m].
            ground_altitude_m: Ground plane altitude [m].
            t_max_s: Maximum flight duration [s].
            fins_name: Optional fin set name.
            motor_name: Optional motor name.
            body_name: Optional body name.
            wind_speed_ms: Wind at the reference height, positive is a tailwind [m/s].
            wind_ref_height_m: Height above ground of the reference wind [m].
            wind_shear_exponent: Power-law exponent of the wind profile.
            rail_length_m: Launch rail length [m]; 0 means no rail.
            thrust_direction: ``"fixed"``, ``"gravity_turn"`` or ``"pitch_schedule"``.
            pitch_over_time_s: Start of the pitch schedule [s after ignition].
            burnout_elevation_deg: Thrust elevation at burnout for the pitch schedule [deg].
            motor_file: RASP ``.eng`` file with a motor to fly instead of the vehicle's.
            **kwargs: Not used.

        Raises:
            ValueError: If the bounds or the starting angle are invalid.
        """
        self._search = LaunchAngleSearch(
            bounds_deg=(lower_bound_deg, upper_bound_deg),
            initial_angle_deg=initial_angle_deg,
        )
        self._params = resolve_booster_params_from_vehicle(
            vehicle,
            launch_angle_deg=initial_angle_deg,
            altitude_m=altitude_m,
            ground_altitude_m=ground_altitude_m,
            fins_name=fins_name,
            motor_name=motor_name,
            body_name=body_name,
            stop_at_burnout=False,
            t_max_s=t_max_s,
            wind_speed_ms=wind_speed_ms,
            wind_ref_height_m=wind_ref_height_m,
            wind_shear_exponent=wind_shear_exponent,
            rail_length_m=rail_length_m,
            thrust_direction=thrust_direction,
            pitch_over_time_s=pitch_over_time_s,
            burnout_elevation_deg=burnout_elevation_deg,
            motor_file=motor_file,
        )
        for assumption in self._params.assumptions:
            self.logger.info(assumption)

    def _compute(self) -> LaunchAngleOptimizerResults:
        """Run the optimizer and return typed results."""
        if self._params is None or self._search is None:
            raise RuntimeError(f"Analysis '{self.name}' must be setup before computation.")
        optimum = optimize_launch_angle_for_params(self._params, self._search)
        return LaunchAngleOptimizerResults(
            name=self.name,
            fidelity=self.fidelity,
            launch_angle_deg=optimum.launch_angle_deg,
            flight_range=optimum.flight_range,
            n_simulations=optimum.n_simulations,
            assumptions=self._params.assumptions,
        )
