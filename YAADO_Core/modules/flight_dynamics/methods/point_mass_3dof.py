"""Low-order 3-DOF boost-phase trajectory point-mass integrator.

This module integrates a point-mass, vertical-plane (3-DOF: range, altitude,
and their rates) equation of motion for the solid-propellant booster stage
of a rocket vehicle, from ignition to nominal burnout
(``burn_time`` from the vehicle config) or ground impact, whichever comes
first.
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel

if TYPE_CHECKING:
    from matplotlib.figure import Figure

import numpy as np
from scipy.integrate import solve_ivp
from scipy.optimize import OptimizeResult

import YAADO_Core.Foundation.constants as const
from YAADO_Core.ComponentStore import (
    AERO_COMPONENTS,
    BODY_COMPONENTS,
    BOOSTER_COMPONENTS,
)
from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    FidelityLevel,
)
from YAADO_Core.Foundation.atmosphere import isa_atmosphere, isa_atmosphere_array
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.containers import (
    LaunchAngleSweepPoint,
    PointMassBoostResults,
    TrajectorySamples,
)
from YAADO_Core.modules.powerplant.containers import ThrustCurve
from YAADO_Core.modules.powerplant.motor_methods.thrust_curve import (
    curve_assumptions,
    read_eng,
)

ThrustDirectionMode = Literal["fixed", "gravity_turn", "pitch_schedule"]
"""Thrust direction after the vehicle leaves the launch rail (see :func:`thrust_elevation_rad`)."""

THRUST_DIRECTION_MODES: tuple[str, ...] = ("fixed", "gravity_turn", "pitch_schedule")


class PointMass3DOFBoostAnalysis(BaseAnalysis[PointMassBoostResults]):
    """3-DOF point-mass boost-phase trajectory analysis.

    Wraps the ISA atmosphere, drag build-up and boost-phase
    ODE integration as a :class:`BaseAnalysis`. Point-mass analytical
    integration with empirical drag/Isp correlations ->
    ``FidelityLevel.LEVEL_0``.

    Example:
        analysis = PointMass3DOFBoostAnalysis()
        analysis.setup(vehicle)
        results = analysis.execute()
        burnout_mach = results.burnout_mach
    """

    fidelity = FidelityLevel.LEVEL_0

    # Default launch conditions
    DEFAULT_LAUNCH_ANGLE_DEG: float = 83.0
    DEFAULT_ALTITUDE_M: float = 100.0
    DEFAULT_X0_M: float = 0.0
    DEFAULT_V0_MS: float = 0.0
    DEFAULT_GROUND_ALTITUDE_M: float = 0.0

    # Wind (planar: signed component along +x, positive = tailwind) and launch rail
    DEFAULT_WIND_SPEED_MS: float = 0.0
    DEFAULT_WIND_REF_HEIGHT_M: float = 10.0
    DEFAULT_WIND_SHEAR_EXPONENT: float = 0.0
    DEFAULT_RAIL_LENGTH_M: float = 0.0
    DEFAULT_THRUST_DIRECTION: ThrustDirectionMode = "fixed"
    DEFAULT_PITCH_OVER_TIME_S: float = 0.0

    # Empirical drag parameters (can be calibrated per vehicle via kwargs)
    CD_BODY_SUBSONIC: float = 0.20
    CD_BODY_TRANSONIC: float = 0.35
    CD_BODY_SUPERSONIC: float = 0.25
    MACH_TRANSONIC_LO: float = 0.8
    MACH_SUPERSONIC_LO: float = 1.5
    CD_WAVE_PER_FIN: float = 0.012
    DEFAULT_AERO_SURFACE_COUNT: int = 2

    # Propulsion & numerical solver settings
    ISP_ALT_REF_M: float = 30000.0
    RTOL: float = 1e-8
    ATOL: float = 1e-10
    N_DENSE_SAMPLES: int = 4001
    VELOCITY_EPS_MS: float = 1e-6
    DEFAULT_SWEEP_ANGLES_DEG: tuple[float, ...] = (
        60.0,
        70.0,
        75.0,
        80.0,
        83.0,
        85.0,
        88.0,
    )

    DEFAULT_STOP_AT_BURNOUT: bool = True
    DEFAULT_T_MAX_S: float = 300.0
    IGNITION_PAD_CLEAR_TIME_S: float = 0.5
    IGNITION_PAD_CLEAR_ALTITUDE_MARGIN_M: float = 1.0

    def __init__(
        self,
        name: str = "point_mass_3dof_boost",
    ) -> None:
        super().__init__(name)
        self._stop_at_burnout: bool = self.DEFAULT_STOP_AT_BURNOUT
        self._params: BoosterParams | None = None

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        launch_angle_deg: float = DEFAULT_LAUNCH_ANGLE_DEG,
        altitude_m: float = DEFAULT_ALTITUDE_M,
        ground_altitude_m: float = DEFAULT_GROUND_ALTITUDE_M,
        fins_name: str | None = None,
        motor_name: str | None = None,
        body_name: str | None = None,
        t_max_s: float = DEFAULT_T_MAX_S,
        stop_at_burnout: bool = DEFAULT_STOP_AT_BURNOUT,
        cd_body_subsonic: float = CD_BODY_SUBSONIC,
        cd_body_transonic: float = CD_BODY_TRANSONIC,
        cd_body_supersonic: float = CD_BODY_SUPERSONIC,
        mach_transonic_lo: float = MACH_TRANSONIC_LO,
        mach_supersonic_lo: float = MACH_SUPERSONIC_LO,
        cd_wave_per_fin: float = CD_WAVE_PER_FIN,
        isp_alt_ref_m: float = ISP_ALT_REF_M,
        wind_speed_ms: float = DEFAULT_WIND_SPEED_MS,
        wind_ref_height_m: float = DEFAULT_WIND_REF_HEIGHT_M,
        wind_shear_exponent: float = DEFAULT_WIND_SHEAR_EXPONENT,
        rail_length_m: float = DEFAULT_RAIL_LENGTH_M,
        thrust_direction: ThrustDirectionMode = DEFAULT_THRUST_DIRECTION,
        pitch_over_time_s: float = DEFAULT_PITCH_OVER_TIME_S,
        burnout_elevation_deg: float | None = None,
        motor_file: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Bind the analysis to a vehicle config and operating conditions."""
        self._stop_at_burnout = stop_at_burnout

        self._params = resolve_booster_params_from_vehicle(
            vehicle,
            launch_angle_deg=launch_angle_deg,
            altitude_m=altitude_m,
            ground_altitude_m=ground_altitude_m,
            fins_name=fins_name,
            motor_name=motor_name,
            body_name=body_name,
            stop_at_burnout=self._stop_at_burnout,
            t_max_s=t_max_s,
            cd_body_subsonic=cd_body_subsonic,
            cd_body_transonic=cd_body_transonic,
            cd_body_supersonic=cd_body_supersonic,
            mach_transonic_lo=mach_transonic_lo,
            mach_supersonic_lo=mach_supersonic_lo,
            cd_wave_per_fin=cd_wave_per_fin,
            isp_alt_ref_m=isp_alt_ref_m,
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

        self.logger.info(
            "Configured PointMass3DOFBoostAnalysis for vehicle '%s' (launch_angle=%.1f deg, h0=%.1f m, stop_at_burnout=%s)",
            vehicle.name,
            self._params.launch_angle_deg,
            self._params.initial_altitude_m,
            self._stop_at_burnout,
        )
        self.logger.debug(
            "Booster parameters: m_launch=%.1f kg, m_prop=%.1f kg, m_burnout=%.1f kg, t_burn=%.1f s, Isp_sl=%.1f s",
            self._params.launch_mass_kg,
            self._params.propellant_mass_kg,
            self._params.burnout_mass_kg,
            self._params.burn_time_s,
            self._params.isp_sl_s,
        )

    def _compute(self, **kwargs: Any) -> PointMassBoostResults:
        """Integrate the trajectory and return typed results."""
        if self._params is None:
            raise RuntimeError(
                f"Analysis '{self.name}' must be setup before computation. Call setup() first."
            )

        self.logger.info(
            "Starting boost trajectory integration (ODE solve_ivp RK45, stop_at_burnout=%s)...",
            self._stop_at_burnout,
        )
        sol = integrate_boost_phase(self._params)
        metrics, boost_samples, full_samples = derive_trajectory_metrics(sol, self._params)

        results = PointMassBoostResults(
            name=self.name,
            fidelity=self.fidelity,
            burnout_time=metrics.burnout_time,
            burnout_velocity=metrics.burnout_velocity,
            burnout_mach=metrics.burnout_mach,
            burnout_altitude=metrics.burnout_altitude,
            q_max=metrics.q_max,
            range_at_burnout=metrics.range_at_burnout,
            nominal_burn_time=self._params.burn_time_s,
            ground_impact_before_burnout=metrics.ground_impact_before_burnout,
            burnout_vx=metrics.burnout_vx,
            burnout_vh=metrics.burnout_vh,
            stopped_reason=metrics.stopped_reason,
            ground_impact=metrics.ground_impact,
            t_end_s=metrics.t_end_s,
            final_x=metrics.final_x,
            final_h=metrics.final_h,
            final_v=metrics.final_v,
            final_mach=metrics.final_mach,
            apogee_altitude=metrics.apogee_altitude,
            apogee_time=metrics.apogee_time,
            apogee_range=metrics.apogee_range,
            flight_time=metrics.t_end_s,
            flight_range=metrics.final_x,
            impact_velocity=metrics.impact_velocity,
            rail_departure_time=metrics.rail_departure_time,
            rail_departure_velocity=metrics.rail_departure_velocity,
            left_rail=metrics.left_rail,
            samples=full_samples,
            boost_samples=boost_samples,
            motor=self._params.motor,
            assumptions=self._params.assumptions,
        )

        if results.ground_impact_before_burnout:
            self.logger.warning(
                "Trajectory impacted ground at t=%.3f s before nominal %.1f s burnout!",
                results.burnout_time,
                self._params.burn_time_s,
            )
        else:
            self.logger.info(
                "Burnout reached at t=%.3f s: velocity=%.1f m/s (Mach %.2f), altitude=%.1f m, q_max=%.0f Pa",
                results.burnout_time,
                results.burnout_velocity,
                results.burnout_mach,
                results.burnout_altitude,
                results.q_max,
            )

        if not self._stop_at_burnout:
            self.logger.info(
                "Full flight finished at t=%.3f s (%s): apogee=%.1f m (at t=%.1f s), flight_range=%.1f m%s",
                results.flight_time or 0.0,
                results.stopped_reason,
                results.apogee_altitude or 0.0,
                results.apogee_time or 0.0,
                results.flight_range or 0.0,
                f", impact_velocity={results.impact_velocity:.1f} m/s" if results.impact_velocity is not None else "",
            )

        return results

    def validate_results(self, results: PointMassBoostResults) -> bool:
        """Sanity-check the trajectory state against physical bounds.

        Checks that ``burnout_time``, ``burnout_velocity`` and
        ``q_max`` are non-negative and finite, and that
        ``burnout_altitude`` is not below ground level. For full flight
        simulations (``stop_at_burnout=False``), also checks
        ``apogee_altitude``, ``flight_time`` and ``flight_range``.

        Args:
            results: Results produced by :meth:`execute`.

        Returns:
            True if all checks pass.
        """
        if self._params is None:
            return False

        for val in (results.burnout_time, results.burnout_velocity, results.q_max):
            if not math.isfinite(val) or val < 0.0:
                return False

        ground_alt = self._params.ground_altitude_m
        if (
            not math.isfinite(results.burnout_altitude)
            or results.burnout_altitude < ground_alt - 1e-6
        ):
            return False

        if not self._stop_at_burnout:
            for val in (results.apogee_altitude, results.flight_time, results.flight_range):
                if val is not None and (not math.isfinite(val) or val < 0.0):
                    return False

        return True


@dataclass(frozen=True)
class BoosterParams:
    """Resolved stage-1 booster parameters used by the trajectory ODE.

    Attributes:
        launch_mass_kg: Total vehicle mass at ignition [kg].
        propellant_mass_kg: Propellant mass consumed over the burn [kg].
        burn_time_s: Nominal burn duration [s].
        isp_sl_s: Sea-level specific impulse [s].
        isp_vacuum_s: Vacuum specific impulse [s].
        thrust_mean_config_N: Mean thrust from vehicle configuration [N] (informational).
        a_ref_m2: Reference (body cross-section) area for drag [m^2].
        cd_fins: Constant fin-drag contribution to CD (count * per-fin CD).
        launch_angle_deg: Fixed thrust/body angle above horizontal [deg].
        initial_altitude_m: Launch-site initial altitude [m].
        ground_altitude_m: Ground impact plane altitude [m].
        cd_body_subsonic: Body drag coefficient for Mach < mach_transonic_lo.
        cd_body_transonic: Body drag coefficient for transonic regime.
        cd_body_supersonic: Body drag coefficient for Mach >= mach_supersonic_lo.
        mach_transonic_lo: Lower Mach bound of the transonic CD step.
        mach_supersonic_lo: Lower Mach bound of the supersonic CD step.
        isp_alt_ref_m: Reference altitude for linear sea-level -> vacuum Isp.
        stop_at_burnout: Whether simulation stops at booster motor burnout.
        t_max_s: Maximum simulation duration [s].
        wind_speed_ms: Horizontal wind along +x at ``wind_ref_height_m`` [m/s];
            positive is a tailwind, negative a headwind. The model is planar, so
            crosswind is not modelled.
        wind_ref_height_m: Reference height above the ground plane for the wind [m].
        wind_shear_exponent: Power-law exponent ``alpha`` of the wind profile
            ``v_w(h) = wind_speed_ms * (h_agl / wind_ref_height_m) ** alpha``;
            0 gives a constant wind.
        rail_length_m: Launch rail length [m]; 0 means no rail.
        thrust_direction: Thrust direction once the vehicle has left the rail:
            ``"fixed"`` (launch angle), ``"gravity_turn"`` (along the velocity
            relative to the air) or ``"pitch_schedule"`` (smooth change to
            ``burnout_elevation_deg``, starting at ``pitch_over_time_s``).
        pitch_over_time_s: Start of the pitch schedule [s after ignition].
        burnout_elevation_deg: Thrust elevation at burnout for ``"pitch_schedule"`` [deg].
        motor: Name of the motor.
        thrust_curve: Thrust over the burn at sea level; None is the constant ``thrust_sl_N``.
    """

    launch_mass_kg: float
    propellant_mass_kg: float
    burn_time_s: float
    isp_sl_s: float
    isp_vacuum_s: float
    thrust_mean_config_N: float
    a_ref_m2: float
    cd_fins: float
    launch_angle_deg: float
    initial_altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M
    ground_altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M
    cd_body_subsonic: float = PointMass3DOFBoostAnalysis.CD_BODY_SUBSONIC
    cd_body_transonic: float = PointMass3DOFBoostAnalysis.CD_BODY_TRANSONIC
    cd_body_supersonic: float = PointMass3DOFBoostAnalysis.CD_BODY_SUPERSONIC
    mach_transonic_lo: float = PointMass3DOFBoostAnalysis.MACH_TRANSONIC_LO
    mach_supersonic_lo: float = PointMass3DOFBoostAnalysis.MACH_SUPERSONIC_LO
    isp_alt_ref_m: float = PointMass3DOFBoostAnalysis.ISP_ALT_REF_M
    stop_at_burnout: bool = PointMass3DOFBoostAnalysis.DEFAULT_STOP_AT_BURNOUT
    t_max_s: float = PointMass3DOFBoostAnalysis.DEFAULT_T_MAX_S
    wind_speed_ms: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SPEED_MS
    wind_ref_height_m: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_REF_HEIGHT_M
    wind_shear_exponent: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SHEAR_EXPONENT
    rail_length_m: float = PointMass3DOFBoostAnalysis.DEFAULT_RAIL_LENGTH_M
    thrust_direction: ThrustDirectionMode = PointMass3DOFBoostAnalysis.DEFAULT_THRUST_DIRECTION
    pitch_over_time_s: float = PointMass3DOFBoostAnalysis.DEFAULT_PITCH_OVER_TIME_S
    burnout_elevation_deg: float | None = None
    motor: str = ""
    thrust_curve: ThrustCurve | None = None

    def __post_init__(self) -> None:
        """Validate the masses, wind, rail and thrust-direction settings.

        Raises:
            ValueError: If a value is out of range or ``thrust_direction`` is unknown.
        """
        if self.propellant_mass_kg >= self.launch_mass_kg:
            raise ValueError(
                f"The propellant ({self.propellant_mass_kg:g} kg) weighs as much as the vehicle "
                f"at launch ({self.launch_mass_kg:g} kg)."
            )
        if self.wind_ref_height_m <= 0.0:
            raise ValueError("wind_ref_height_m must be positive.")
        if self.wind_shear_exponent < 0.0:
            raise ValueError("wind_shear_exponent must not be negative.")
        if self.rail_length_m < 0.0:
            raise ValueError("rail_length_m must not be negative.")
        if self.pitch_over_time_s < 0.0:
            raise ValueError("pitch_over_time_s must not be negative.")
        if self.thrust_direction not in THRUST_DIRECTION_MODES:
            raise ValueError(
                f"thrust_direction must be one of {THRUST_DIRECTION_MODES}, got {self.thrust_direction!r}."
            )
        if self.thrust_direction == "pitch_schedule" and self.burnout_elevation_deg is None:
            raise ValueError("burnout_elevation_deg is required for the 'pitch_schedule' mode.")
        if self.thrust_direction == "pitch_schedule" and self.pitch_over_time_s >= self.burn_time_s:
            raise ValueError(
                f"pitch_over_time_s ({self.pitch_over_time_s:g} s) must be before burnout "
                f"({self.burn_time_s:g} s) for the 'pitch_schedule' mode."
            )

    @property
    def burnout_mass_kg(self) -> float:
        """Burnout mass: launch_mass_kg - propellant_mass_kg [kg]."""
        return self.launch_mass_kg - self.propellant_mass_kg

    @property
    def mdot_kg_s(self) -> float:
        """Constant propellant mass flow rate: propellant_mass_kg / burn_time_s [kg/s]."""
        return self.propellant_mass_kg / self.burn_time_s

    @property
    def thrust_sl_N(self) -> float:
        """Impulse-consistent thrust at sea level, ``Isp_sl * mdot * g0`` [N]."""
        return self.isp_sl_s * self.mdot_kg_s * const.G0

    @property
    def assumptions(self) -> tuple[str, ...]:
        """What the flight assumes about a motor from a file."""
        if self.thrust_curve is None:
            return ()
        return curve_assumptions(self.thrust_curve, self.launch_mass_kg)


def resolve_booster_params_from_vehicle(
    vehicle: BaseVehicleConfig,
    *,
    launch_angle_deg: float = PointMass3DOFBoostAnalysis.DEFAULT_LAUNCH_ANGLE_DEG,
    altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
    ground_altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M,
    motor_name: str | None = None,
    body_name: str | None = None,
    fins_name: str | None = None,
    stop_at_burnout: bool = PointMass3DOFBoostAnalysis.DEFAULT_STOP_AT_BURNOUT,
    t_max_s: float = PointMass3DOFBoostAnalysis.DEFAULT_T_MAX_S,
    cd_body_subsonic: float = PointMass3DOFBoostAnalysis.CD_BODY_SUBSONIC,
    cd_body_transonic: float = PointMass3DOFBoostAnalysis.CD_BODY_TRANSONIC,
    cd_body_supersonic: float = PointMass3DOFBoostAnalysis.CD_BODY_SUPERSONIC,
    mach_transonic_lo: float = PointMass3DOFBoostAnalysis.MACH_TRANSONIC_LO,
    mach_supersonic_lo: float = PointMass3DOFBoostAnalysis.MACH_SUPERSONIC_LO,
    cd_wave_per_fin: float = PointMass3DOFBoostAnalysis.CD_WAVE_PER_FIN,
    isp_alt_ref_m: float = PointMass3DOFBoostAnalysis.ISP_ALT_REF_M,
    wind_speed_ms: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SPEED_MS,
    wind_ref_height_m: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_REF_HEIGHT_M,
    wind_shear_exponent: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SHEAR_EXPONENT,
    rail_length_m: float = PointMass3DOFBoostAnalysis.DEFAULT_RAIL_LENGTH_M,
    thrust_direction: ThrustDirectionMode = PointMass3DOFBoostAnalysis.DEFAULT_THRUST_DIRECTION,
    pitch_over_time_s: float = PointMass3DOFBoostAnalysis.DEFAULT_PITCH_OVER_TIME_S,
    burnout_elevation_deg: float | None = None,
    motor_file: str | None = None,
) -> BoosterParams:
    """Resolve stage-1 booster parameters from a validated vehicle config.

    All mass, propulsion and geometry data is read from ``vehicle``
    (composition of components belonging to :data:`~YAADO_Core.ComponentStore.PROPULSION_COMPONENTS`,
    :data:`~YAADO_Core.ComponentStore.BODY_COMPONENTS`,
    :data:`~YAADO_Core.ComponentStore.AERO_COMPONENTS`, and
    :class:`~YAADO_Core.ComponentStore.mass.MassProperties`). Launch-site
    and operating conditions are passed via explicit keyword arguments.

    Args:
        vehicle: Validated, vehicle-agnostic configuration providing the
            propulsion, body, aero_surfaces (fins) and mass_properties
            components.
        launch_angle_deg: Launch elevation angle above horizontal [deg].
            Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_LAUNCH_ANGLE_DEG`.
        altitude_m: Initial launch altitude [m]. Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M`.
        ground_altitude_m: Ground/impact plane altitude [m]. Defaults to 0.0.
        motor_name: Optional explicit name of the solid motor in ``vehicle.propulsion``.
        body_name: Optional explicit name of the body in ``vehicle.bodies``.
        fins_name: Optional explicit name of the fin set in ``vehicle.aero_surfaces``.
        stop_at_burnout: If True, trajectory ends at motor depletion. If False,
            simulation runs full test through unpowered coast to impact/apogee.
        t_max_s: Maximum flight duration [s] for full flight simulation.
        cd_body_subsonic: Subsonic body drag coefficient.
        cd_body_transonic: Transonic body drag coefficient.
        cd_body_supersonic: Supersonic body drag coefficient.
        mach_transonic_lo: Lower Mach boundary for transonic regime.
        mach_supersonic_lo: Lower Mach boundary for supersonic regime.
        cd_wave_per_fin: Wave drag coefficient contribution per fin.
        isp_alt_ref_m: Reference altitude [m] for Isp vacuum interpolation.
        wind_speed_ms: Horizontal wind along +x at ``wind_ref_height_m`` [m/s]
            (positive = tailwind). See :class:`BoosterParams`.
        wind_ref_height_m: Reference height above ground for the wind [m].
        wind_shear_exponent: Power-law wind-shear exponent (0 = constant wind).
        rail_length_m: Launch rail length [m] (0 = no rail).
        thrust_direction: ``"fixed"``, ``"gravity_turn"`` or ``"pitch_schedule"``.
        pitch_over_time_s: Start of the pitch schedule [s].
        burnout_elevation_deg: Burnout thrust elevation for ``"pitch_schedule"`` [deg].
        motor_file: RASP ``.eng`` file with a thrust curve to fly instead of the vehicle's
            motor. The launch mass stays that of the vehicle.

    Returns:
        Resolved :class:`BoosterParams` with the impulse-consistent thrust
        caveat already computed (see :attr:`BoosterParams.thrust_sl_N`).

    Raises:
        FileNotFoundError: If there is no ``motor_file``.
        ValueError: If ``motor_file`` is not readable or its motor cannot lift the vehicle.
        ValueError: If ``vehicle`` has no boost-capable propulsion component,
            no body component, no ``mass_properties.total_mass``, or if multiple
            components of a subsystem exist without specifying the component name.
        TypeError: If a specified component name refers to an unregistered component type.
    """
    curve = read_eng(motor_file) if motor_file else None
    body = vehicle.find_single_component(BODY_COMPONENTS, name=body_name)

    fins: BaseModel | None
    if fins_name is not None:
        fins = vehicle.get_component(fins_name, expected_type=AERO_COMPONENTS)
    else:
        candidate_fins = vehicle.get_components_by_type(AERO_COMPONENTS)
        if len(candidate_fins) > 1:
            raise ValueError(
                f"Multiple aero surfaces found: {list(candidate_fins.keys())}. "
                "Please specify 'fins_name'."
            )
        fins = next(iter(candidate_fins.values()), None)

    if vehicle.total_mass is None:
        raise ValueError("vehicle.mass_properties.total_mass is required")

    launch_mass_kg = vehicle.total_mass
    if curve is None:
        propulsion = vehicle.find_single_component(BOOSTER_COMPONENTS, name=motor_name)
        motor = motor_name or next(iter(vehicle.get_components_by_type(BOOSTER_COMPONENTS)))
        propellant_mass_kg, burn_time_s = propulsion.propellant_mass, propulsion.burn_time
        isp_sl_s, isp_vacuum_s = propulsion.isp_sl, propulsion.isp_vacuum
        thrust_mean_N = propulsion.thrust_mean
    else:
        motor = curve.designation
        propellant_mass_kg, burn_time_s = curve.propellant_mass, curve.burn_time
        isp_sl_s = isp_vacuum_s = curve.specific_impulse
        thrust_mean_N = curve.average_thrust
        weight_N = launch_mass_kg * const.G0
        if curve.peak_thrust * math.sin(math.radians(launch_angle_deg)) <= weight_N:
            raise ValueError(
                f"The motor {motor} cannot lift the vehicle: its peak thrust is "
                f"{curve.peak_thrust:.0f} N, and the vehicle weighs {weight_N:.0f} N."
            )

    d_ref_m = getattr(body, "diameter", None)
    if d_ref_m is None:
        raise ValueError(
            f"Body component '{type(body).__name__}' does not define a 'diameter' attribute"
        )
    a_ref_m2 = math.pi / 4.0 * d_ref_m**2
    if fins is not None:
        fin_count = getattr(
            fins, "count", PointMass3DOFBoostAnalysis.DEFAULT_AERO_SURFACE_COUNT
        )
        cd_fins = fin_count * cd_wave_per_fin
    else:
        cd_fins = 0.0

    return BoosterParams(
        launch_mass_kg=launch_mass_kg,
        propellant_mass_kg=propellant_mass_kg,
        burn_time_s=burn_time_s,
        isp_sl_s=isp_sl_s,
        isp_vacuum_s=isp_vacuum_s,
        thrust_mean_config_N=thrust_mean_N,
        a_ref_m2=a_ref_m2,
        cd_fins=cd_fins,
        launch_angle_deg=launch_angle_deg,
        initial_altitude_m=altitude_m,
        ground_altitude_m=ground_altitude_m,
        cd_body_subsonic=cd_body_subsonic,
        cd_body_transonic=cd_body_transonic,
        cd_body_supersonic=cd_body_supersonic,
        mach_transonic_lo=mach_transonic_lo,
        mach_supersonic_lo=mach_supersonic_lo,
        isp_alt_ref_m=isp_alt_ref_m,
        stop_at_burnout=stop_at_burnout,
        t_max_s=t_max_s,
        wind_speed_ms=wind_speed_ms,
        wind_ref_height_m=wind_ref_height_m,
        wind_shear_exponent=wind_shear_exponent,
        rail_length_m=rail_length_m,
        thrust_direction=thrust_direction,
        pitch_over_time_s=pitch_over_time_s,
        burnout_elevation_deg=burnout_elevation_deg,
        motor=motor,
        thrust_curve=curve,
    )


def specific_impulse_s(altitude_m: float, params: BoosterParams) -> float:
    """Interpolate Isp linearly from sea-level toward vacuum with altitude.

    Args:
        altitude_m: Geometric altitude [m] (clamped to ``>= 0``).
        params: Booster parameters (``isp_sl_s``, ``isp_vacuum_s``, ``isp_alt_ref_m``).

    Returns:
        Specific impulse [s] at the given altitude.
    """
    h = max(altitude_m, 0.0)
    frac = min(h / params.isp_alt_ref_m, 1.0)
    return params.isp_sl_s + (params.isp_vacuum_s - params.isp_sl_s) * frac


def drag_coefficient(mach: float, params: BoosterParams) -> float:
    """Total drag coefficient: stepped body CD(Mach) plus constant fin CD.

    Args:
        mach: Free-stream Mach number.
        params: Booster parameters (for ``cd_fins`` and body CD thresholds).

    Returns:
        ``CD_total = CD_body(mach) + CD_fins``.
    """
    if mach < params.mach_transonic_lo:
        cd_body = params.cd_body_subsonic
    elif mach < params.mach_supersonic_lo:
        cd_body = params.cd_body_transonic
    else:
        cd_body = params.cd_body_supersonic
    return cd_body + params.cd_fins


def thrust_at(t_s: float, altitude_m: float, params: BoosterParams) -> float:
    """Thrust [N] at a time and altitude, zero after burnout.

    The mass flow follows the thrust curve, or is constant without one, and the Isp grows
    from its sea-level to its vacuum value with altitude.

    Args:
        t_s: Time since ignition [s].
        altitude_m: Geometric altitude [m].
        params: Booster parameters.
    """
    if t_s > params.burn_time_s:
        return 0.0
    isp_s = specific_impulse_s(altitude_m, params)
    if params.thrust_curve is None:
        return params.mdot_kg_s * const.G0 * isp_s
    return params.thrust_curve.thrust_at(t_s) * isp_s / params.isp_sl_s


def mass_at_time(t_s: float, params: BoosterParams) -> float:
    """Instantaneous vehicle mass; the propellant burns in proportion to the thrust.

    Args:
        t_s: Time since ignition [s].
        params: Booster parameters.

    Returns:
        Mass [kg], clamped to ``burnout_mass_kg`` for ``t_s >= burn_time_s``.
    """
    if t_s >= params.burn_time_s:
        return params.burnout_mass_kg
    if params.thrust_curve is not None:
        return params.burnout_mass_kg + params.thrust_curve.propellant_left_at(t_s)
    return params.launch_mass_kg - params.mdot_kg_s * t_s


def flow_state(
    velocity_ms: tuple[float, float], altitude_m: float
) -> tuple[float, float, float, float]:
    """Compute speed, Mach, dynamic pressure, and density at a state point.

    Args:
        velocity_ms: ``(vx, vh)`` velocity components [m/s].
        altitude_m: Geometric altitude [m].

    Returns:
        Tuple ``(speed_ms, mach, dynamic_pressure_pa, density_kg_m3)``.
    """
    vx, vh = velocity_ms
    speed_ms = math.hypot(vx, vh)
    atm = isa_atmosphere(altitude_m)
    mach = speed_ms / atm.speed_of_sound if atm.speed_of_sound > 0.0 else 0.0
    dynamic_pressure_pa = 0.5 * atm.density * speed_ms**2
    return speed_ms, mach, dynamic_pressure_pa, atm.density


def wind_velocity_ms(altitude_m: float, params: BoosterParams) -> float:
    """Horizontal wind component along +x at a given altitude (positive = tailwind).

    Power-law profile ``v_w = v_ref * (h_agl / h_ref) ** alpha`` with ``h_agl`` the height
    above the ground plane; ``alpha = 0`` gives a constant wind.

    Args:
        altitude_m: Geometric altitude [m].
        params: Booster parameters (wind settings and ground altitude).

    Returns:
        Wind speed component along +x [m/s].
    """
    if params.wind_speed_ms == 0.0:
        return 0.0
    height_agl_m = max(altitude_m - params.ground_altitude_m, 0.0)
    return params.wind_speed_ms * (height_agl_m / params.wind_ref_height_m) ** params.wind_shear_exponent


def rail_distance_m(x_m: float, h_m: float, params: BoosterParams) -> float:
    """Distance travelled from the launch point [m]."""
    return math.hypot(x_m - PointMass3DOFBoostAnalysis.DEFAULT_X0_M, h_m - params.initial_altitude_m)


def thrust_elevation_rad(
    t_s: float, velocity_ms: tuple[float, float], params: BoosterParams, on_rail: bool
) -> float:
    """Thrust elevation angle above horizontal [rad].

    On the rail, or in the ``"fixed"`` mode, it is the launch angle. After the rail:
    ``"gravity_turn"`` aligns thrust with the velocity relative to the air, as a stable
    vehicle at zero angle of attack weathercocks into the wind; without wind this is
    ``atan2(vh, vx)`` (the launch angle is kept while the speed is below ``VELOCITY_EPS_MS``), and ``"pitch_schedule"`` changes the
    angle from the launch angle to ``burnout_elevation_deg`` with a smoothstep between
    ``pitch_over_time_s`` and the burn time.

    Args:
        t_s: Time since ignition [s].
        velocity_ms: Velocity relative to the air ``(vx - v_w(h), vh)`` [m/s].
        params: Booster parameters.
        on_rail: True while the vehicle is still on the launch rail.

    Returns:
        Thrust elevation [rad].
    """
    launch_rad = math.radians(params.launch_angle_deg)
    if on_rail or params.thrust_direction == "fixed":
        return launch_rad
    if params.thrust_direction == "gravity_turn":
        vx, vh = velocity_ms
        if math.hypot(vx, vh) > PointMass3DOFBoostAnalysis.VELOCITY_EPS_MS:
            return math.atan2(vh, vx)
        return launch_rad
    # pitch_schedule: burnout_elevation_deg is guaranteed by BoosterParams validation
    assert params.burnout_elevation_deg is not None
    span_s = params.burn_time_s - params.pitch_over_time_s
    if span_s <= 0.0:
        return launch_rad
    frac = min(max((t_s - params.pitch_over_time_s) / span_s, 0.0), 1.0)
    smooth = frac * frac * (3.0 - 2.0 * frac)
    return launch_rad + (math.radians(params.burnout_elevation_deg) - launch_rad) * smooth


def boost_dynamics(t_s: float, state: np.ndarray, params: BoosterParams) -> list[float]:
    """3-DOF point-mass equations of motion for the boost phase.

    State vector ``[x_range_m, h_m, vx_ms, vh_ms]``. Drag acts on the velocity relative
    to the air, ``v_rel = (vx - v_w(h), vh)``, and opposes it; gravity acts along ``-h``.

    Launch rail: while the distance from the launch point is below
    ``rail_length_m``, the motion is constrained to the rail at the launch angle, so only
    the components of thrust, drag and gravity along the rail accelerate the vehicle
    (it cannot slide back down the rail).

    Thrust direction after the rail: see :func:`thrust_elevation_rad`. With the defaults
    (no wind, no rail, ``"fixed"``) thrust acts along the fixed launch angle, and the
    trajectory arcs over under gravity (zero-lift, angle-of-attack effects neglected).

    A measured thrust curve starts from zero: without a rail, the vehicle stands still until
    the thrust lifts it.

    Args:
        t_s: Time since ignition [s].
        state: Current state ``[x, h, vx, vh]``.
        params: Booster parameters.

    Returns:
        State derivative ``[vx, vh, ax, ah]``.
    """
    x, h, vx, vh = state
    wind_ms = wind_velocity_ms(h, params)
    vx_rel = vx - wind_ms
    speed_ms, mach, q_pa, _density_kg_m3 = flow_state((vx_rel, vh), h)

    cd_total = drag_coefficient(mach, params)
    drag_N = q_pa * cd_total * params.a_ref_m2

    if speed_ms > PointMass3DOFBoostAnalysis.VELOCITY_EPS_MS:
        ux, uh = vx_rel / speed_ms, vh / speed_ms
    else:
        ux, uh = 0.0, 0.0

    thrust_N = thrust_at(t_s, h, params)
    mass_kg = mass_at_time(t_s, params)
    on_rail = params.rail_length_m > 0.0 and rail_distance_m(x, h, params) < params.rail_length_m
    angle_rad = thrust_elevation_rad(t_s, (vx_rel, vh), params, on_rail)

    if on_rail:
        rail_x, rail_h = math.cos(angle_rad), math.sin(angle_rad)
        v_along_ms = vx * rail_x + vh * rail_h
        drag_along_N = drag_N * (ux * rail_x + uh * rail_h)
        a_along_ms2 = (thrust_N - drag_along_N) / mass_kg - const.G0 * rail_h
        if v_along_ms <= PointMass3DOFBoostAnalysis.VELOCITY_EPS_MS and a_along_ms2 < 0.0:
            a_along_ms2 = 0.0
        return [vx, vh, a_along_ms2 * rail_x, a_along_ms2 * rail_h]

    thrust_x_N = thrust_N * math.cos(angle_rad)
    thrust_h_N = thrust_N * math.sin(angle_rad)
    if (
        params.thrust_curve is not None
        and vx == vh == 0.0
        and thrust_h_N <= mass_kg * const.G0
    ):
        return [0.0, 0.0, 0.0, 0.0]

    ax_ms2 = (thrust_x_N - drag_N * ux) / mass_kg
    ah_ms2 = (thrust_h_N - drag_N * uh) / mass_kg - const.G0

    return [vx, vh, ax_ms2, ah_ms2]


def _ground_impact_event(t_s: float, state: np.ndarray, params: BoosterParams) -> float:
    """Zero-crossing event: altitude reaching ground level (terminal, decreasing).

    A vehicle that still waits on the pad for its thrust to build up has not landed.

    Note:
        solve_ivp appends `args` to every callable passed via `events` as
        well as `fun`, so `_ground_impact_event` must accept `params` as a
        positional arg directly.
    """
    waiting = params.thrust_curve is not None and state[2] == state[3] == 0.0
    if waiting or t_s < PointMass3DOFBoostAnalysis.IGNITION_PAD_CLEAR_TIME_S:
        return PointMass3DOFBoostAnalysis.IGNITION_PAD_CLEAR_ALTITUDE_MARGIN_M
    return state[1] - params.ground_altitude_m


setattr(_ground_impact_event, "terminal", True)  # noqa: B010
setattr(_ground_impact_event, "direction", -1.0)  # noqa: B010


def _rail_departure_event(t_s: float, state: np.ndarray, params: BoosterParams) -> float:
    """Zero-crossing event: distance from the launch point reaching ``rail_length_m``."""
    return rail_distance_m(state[0], state[1], params) - params.rail_length_m


setattr(_rail_departure_event, "terminal", False)  # noqa: B010
setattr(_rail_departure_event, "direction", 1.0)  # noqa: B010


def integrate_boost_phase(params: BoosterParams) -> OptimizeResult:
    """Integrate the boost or full trajectory from ignition to burnout/impact.

    Args:
        params: Booster parameters resolved by
            :func:`resolve_booster_params_from_vehicle`.

    Returns:
        The ``scipy.integrate.solve_ivp`` result, with dense output enabled.
    """
    t_end = (
        params.burn_time_s
        if params.stop_at_burnout
        else max(params.burn_time_s, params.t_max_s)
    )

    y0 = [
        PointMass3DOFBoostAnalysis.DEFAULT_X0_M,
        params.initial_altitude_m,
        PointMass3DOFBoostAnalysis.DEFAULT_V0_MS,
        PointMass3DOFBoostAnalysis.DEFAULT_V0_MS,
    ]
    events = [_ground_impact_event]
    if params.rail_length_m > 0.0:
        events.append(_rail_departure_event)
    sol = solve_ivp(
        fun=boost_dynamics,
        t_span=(0.0, t_end),
        y0=y0,
        method="RK45",
        args=(params,),
        rtol=PointMass3DOFBoostAnalysis.RTOL,
        atol=PointMass3DOFBoostAnalysis.ATOL,
        dense_output=True,
        events=events,
    )
    if not sol.success:
        raise RuntimeError(f"solve_ivp failed: {sol.message}")
    return sol


@dataclass(frozen=True)
class TrajectoryMetrics:
    """Scalar metrics derived from a 3-DOF trajectory solution."""

    burnout_time: float
    burnout_velocity: float
    burnout_mach: float
    burnout_altitude: float
    range_at_burnout: float
    q_max: float
    burnout_vx: float
    burnout_vh: float
    stopped_reason: str
    ground_impact_before_burnout: bool
    ground_impact: bool
    t_end_s: float
    final_x: float
    final_h: float
    final_v: float
    final_mach: float
    apogee_altitude: float
    apogee_time: float
    apogee_range: float
    impact_velocity: float = 0.0
    rail_departure_time: float = 0.0
    rail_departure_velocity: float = 0.0
    left_rail: bool = True


def _evaluate_samples(
    sol: OptimizeResult,
    t_eval: np.ndarray,
    params: BoosterParams,
) -> TrajectorySamples:
    """Sample the ODE solution densely and compute aerodynamic flow state.

    Args:
        sol: OptimizeResult object from scipy.integrate.solve_ivp with dense_output=True.
        t_eval: Monotonically increasing time evaluation points [s].
        params: Booster parameters of the flight.

    Returns:
        TrajectorySamples instance containing dense arrays and trajectory metrics.
    """
    y_eval = sol.sol(t_eval)
    x_eval, h_eval, vx_eval, vh_eval = y_eval
    speed_eval = np.hypot(vx_eval, vh_eval)

    atm = isa_atmosphere_array(h_eval)
    sos = atm.speed_of_sound
    rho = atm.density

    mach_eval = np.where(sos > 0.0, speed_eval / sos, 0.0)
    q_eval = 0.5 * rho * speed_eval**2

    curve = params.thrust_curve
    if curve is None:
        thrust_sl_N = np.where(t_eval <= params.burn_time_s, params.thrust_sl_N, 0.0)
        burned = np.minimum(t_eval / params.burn_time_s, 1.0)
        mass_kg = params.launch_mass_kg - params.propellant_mass_kg * burned
    else:
        thrust_sl_N = np.interp(t_eval, curve.time, curve.thrust, right=0.0)
        mass_kg = params.burnout_mass_kg + curve.propellant_left(t_eval)
    isp_growth = params.isp_vacuum_s / params.isp_sl_s - 1.0
    thrust_N = thrust_sl_N * (1.0 + isp_growth * np.clip(h_eval / params.isp_alt_ref_m, 0.0, 1.0))

    q_max_idx = int(np.argmax(q_eval))
    apogee_idx = int(np.argmax(h_eval))
    return TrajectorySamples(
        t_s=t_eval,
        x_m=x_eval,
        h_m=h_eval,
        v_ms=speed_eval,
        mach=mach_eval,
        q_pa=q_eval,
        thrust_n=thrust_N,
        mass_kg=mass_kg,
        q_max_idx=q_max_idx,
        apogee_idx=apogee_idx,
        burn_time_s=params.burn_time_s,
        ground_altitude_m=params.ground_altitude_m,
    )


def derive_trajectory_metrics(
    sol: OptimizeResult,
    params: BoosterParams,
) -> tuple[TrajectoryMetrics, TrajectorySamples, TrajectorySamples]:
    """Derive scalar trajectory metrics and sample arrays from an ODE solution.

    Args:
        sol: Result from :func:`integrate_boost_phase` (dense output).
        params: Booster parameters.

    Returns:
        Tuple of ``(metrics, boost_samples, full_samples)``.
    """
    t_end_s = float(sol.t[-1])
    ground_impact = bool(len(sol.t_events[0]) > 0)
    ground_impact_before_burnout = ground_impact and (t_end_s < params.burn_time_s - 1e-6)

    t_burnout_nominal = min(t_end_s, params.burn_time_s)

    # Dense samples specifically for the boost phase (0 to t_burnout_nominal)
    t_boost = np.linspace(0.0, t_burnout_nominal, PointMass3DOFBoostAnalysis.N_DENSE_SAMPLES)
    boost_samples = _evaluate_samples(sol, t_boost, params)

    # Dense samples for full flight (0 to t_end_s)
    if not params.stop_at_burnout and (t_end_s > t_burnout_nominal + 1e-3):
        t_fine = np.linspace(0.0, t_end_s, PointMass3DOFBoostAnalysis.N_DENSE_SAMPLES)
        full_samples = _evaluate_samples(sol, t_fine, params)
    else:
        full_samples = boost_samples

    q_max_idx = full_samples.q_max_idx
    q_max_pa = float(full_samples.q_pa[q_max_idx])

    # State at motor burnout (t = t_burnout_nominal)
    y_bo = sol.sol(t_burnout_nominal)
    x_bo, h_bo, vx_bo, vh_bo = [float(v) for v in y_bo]
    v_bo = math.hypot(vx_bo, vh_bo)
    _, mach_bo, _, _ = flow_state((vx_bo, vh_bo), h_bo)

    # Full trajectory / coast metrics
    apogee_idx = full_samples.apogee_idx
    apogee_altitude = float(full_samples.h_m[apogee_idx])
    apogee_time = float(full_samples.t_s[apogee_idx])
    apogee_range = float(full_samples.x_m[apogee_idx])

    final_x = float(full_samples.x_m[-1])
    final_h = float(full_samples.h_m[-1])
    final_v = float(full_samples.v_ms[-1])
    final_mach = float(full_samples.mach[-1])

    if ground_impact_before_burnout:
        stopped_reason = "ground_impact" if params.stop_at_burnout else "ground_impact_before_burnout"
    elif ground_impact:
        stopped_reason = "ground_impact"
    elif params.stop_at_burnout or abs(t_end_s - params.burn_time_s) < 1e-6:
        stopped_reason = "burnout"
    else:
        stopped_reason = "max_time"

    rail_departure_time = 0.0
    rail_departure_velocity = 0.0
    left_rail = True
    if params.rail_length_m > 0.0:
        left_rail = len(sol.t_events[1]) > 0
        if left_rail:
            rail_departure_time = float(sol.t_events[1][0])
            rail_departure_velocity = float(math.hypot(*sol.y_events[1][0][2:]))
        else:
            rail_departure_time = t_end_s

    metrics = TrajectoryMetrics(
        burnout_time=t_burnout_nominal,
        burnout_velocity=v_bo,
        burnout_mach=mach_bo,
        burnout_altitude=h_bo,
        range_at_burnout=x_bo,
        q_max=q_max_pa,
        burnout_vx=vx_bo,
        burnout_vh=vh_bo,
        stopped_reason=stopped_reason,
        ground_impact_before_burnout=ground_impact_before_burnout,
        ground_impact=ground_impact,
        t_end_s=t_end_s,
        final_x=final_x,
        final_h=final_h,
        final_v=final_v,
        final_mach=final_mach,
        apogee_altitude=apogee_altitude,
        apogee_time=apogee_time,
        apogee_range=apogee_range,
        impact_velocity=final_v if ground_impact else 0.0,
        rail_departure_time=rail_departure_time,
        rail_departure_velocity=rail_departure_velocity,
        left_rail=left_rail,
    )
    return metrics, boost_samples, full_samples




def plot_boost_phase(
    samples: TrajectorySamples,
    *,
    burn_time_s: float | None = None,
    ground_altitude_m: float | None = None,
) -> Figure:
    """Plot V(t), h(t), Mach(t), q(t) for the boost phase in a 2x2 grid.

    Depicts the powered boost trajectory from ignition to motor burnout.
    All figure saving is handled by :class:`~YAADO_Core.Foundation.flight_logger.FlightLogger`.

    Args:
        samples: The :class:`TrajectorySamples` object returned by :func:`derive_trajectory_metrics`.
            If samples extend beyond burnout, they are sliced to the boost phase.
        burn_time_s: Optional motor burn time [s]. Overrides the burn time in ``samples``.
        ground_altitude_m: Ground impact plane altitude [m]. Overrides the ground altitude in ``samples``.

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt

    t_s = samples.t_s
    v_ms = samples.v_ms
    h_m = samples.h_m
    mach = samples.mach
    q_pa = samples.q_pa

    burn_time = burn_time_s if burn_time_s is not None else samples.burn_time_s
    ground_alt = ground_altitude_m if ground_altitude_m is not None else samples.ground_altitude_m

    if burn_time is not None and len(t_s) > 0 and t_s[-1] > burn_time + 1e-3:
        mask = t_s <= (burn_time + 1e-6)
        t_s = t_s[mask]
        v_ms = v_ms[mask]
        h_m = h_m[mask]
        mach = mach[mask]
        q_pa = q_pa[mask]

    fig, axes = plt.subplots(2, 2, figsize=(10, 7))

    ax = axes[0, 0]
    ax.plot(t_s, v_ms, color="tab:blue")
    ax.set_ylim(bottom=0.0)
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Velocity [m/s]")
    ax.set_title("Speed vs. time")
    ax.grid(True, alpha=0.3)

    ax = axes[0, 1]
    ax.plot(t_s, h_m, color="tab:green")
    ax.axhline(ground_alt, color="k", linewidth=0.8, linestyle="--")
    min_h = min(h_m) if len(h_m) > 0 else ground_alt
    ax.set_ylim(bottom=min(ground_alt, min_h))
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Altitude [m]")
    ax.set_title("Altitude vs. time")
    ax.grid(True, alpha=0.3)

    ax = axes[1, 0]
    ax.plot(t_s, mach, color="tab:red")
    ax.set_ylim(bottom=0.0)
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Mach number [-]")
    ax.set_title("Mach vs. time")
    ax.grid(True, alpha=0.3)

    ax = axes[1, 1]
    ax.plot(t_s, q_pa, color="tab:purple")
    ax.set_ylim(bottom=0.0)
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Dynamic pressure [Pa]")
    ax.set_title("Dynamic pressure vs. time")
    ax.grid(True, alpha=0.3)

    if len(t_s) > 0:
        for ax in axes.flat:
            ax.set_xlim(left=0.0)

    fig.suptitle("Stage-1 booster boost-phase trajectory (3-DOF point mass)")
    fig.tight_layout()
    return fig


def plot_full_flight(
    samples: TrajectorySamples,
    *,
    burn_time_s: float | None = None,
    ground_altitude_m: float | None = None,
) -> Figure:
    """Plot full-flight V(t), h(t), Mach(t), q(t) with burnout and apogee markers in a 2x2 grid.

    Depicts the entire trajectory including powered boost and unpowered coasting
    to apogee and ground impact.
    All figure saving is handled by :class:`~YAADO_Core.Foundation.flight_logger.FlightLogger`.

    Args:
        samples: The :class:`TrajectorySamples` object representing full trajectory simulation.
        burn_time_s: Optional motor burn time [s]. Overrides the burn time in ``samples``.
        ground_altitude_m: Ground impact plane altitude [m]. Overrides the ground altitude in ``samples``.

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt

    t_s = samples.t_s
    v_ms = samples.v_ms
    h_m = samples.h_m
    mach = samples.mach
    q_pa = samples.q_pa
    ap_idx = samples.apogee_idx
    q_max_idx = samples.q_max_idx

    burn_time = burn_time_s if burn_time_s is not None else samples.burn_time_s
    ground_alt = ground_altitude_m if ground_altitude_m is not None else samples.ground_altitude_m

    fig, axes = plt.subplots(2, 2, figsize=(10, 7))

    ax = axes[0, 0]
    ax.plot(t_s, v_ms, color="tab:blue", label="Speed")
    ax.set_ylim(bottom=0.0)
    if burn_time is not None and len(t_s) > 0 and t_s[-1] >= burn_time - 1e-3:
        ax.axvline(burn_time, color="gray", linestyle=":", linewidth=1.2, label="Burnout")
        ax.legend()
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Velocity [m/s]")
    ax.set_title("Speed vs. time")
    ax.grid(True, alpha=0.3)

    ax = axes[0, 1]
    ax.plot(t_s, h_m, color="tab:green", label="Altitude")
    ax.axhline(ground_alt, color="k", linewidth=0.8, linestyle="--")
    min_h = min(h_m) if len(h_m) > 0 else ground_alt
    ax.set_ylim(bottom=min(ground_alt, min_h))
    if burn_time is not None and len(t_s) > 0 and t_s[-1] >= burn_time - 1e-3:
        ax.axvline(burn_time, color="gray", linestyle=":", linewidth=1.2, label="Burnout")
    if len(h_m) > 0 and 0 <= ap_idx < len(h_m):
        ax.scatter(
            [t_s[ap_idx]],
            [h_m[ap_idx]],
            color="tab:olive",
            zorder=5,
            label=f"Apogee ({h_m[ap_idx]:.0f} m)",
        )
    ax.legend()
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Altitude [m]")
    ax.set_title("Altitude vs. time")
    ax.grid(True, alpha=0.3)

    ax = axes[1, 0]
    ax.plot(t_s, mach, color="tab:red", label="Mach")
    ax.set_ylim(bottom=0.0)
    if burn_time is not None and len(t_s) > 0 and t_s[-1] >= burn_time - 1e-3:
        ax.axvline(burn_time, color="gray", linestyle=":", linewidth=1.2, label="Burnout")
        ax.legend()
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Mach number [-]")
    ax.set_title("Mach vs. time")
    ax.grid(True, alpha=0.3)

    ax = axes[1, 1]
    ax.plot(t_s, q_pa, color="tab:purple", label="Dynamic pressure")
    ax.set_ylim(bottom=0.0)
    if len(q_pa) > 0 and 0 <= q_max_idx < len(q_pa):
        ax.scatter(
            [t_s[q_max_idx]],
            [q_pa[q_max_idx]],
            color="k",
            zorder=5,
            label="q_max",
        )
    if burn_time is not None and len(t_s) > 0 and t_s[-1] >= burn_time - 1e-3:
        ax.axvline(burn_time, color="gray", linestyle=":", linewidth=1.2, label="Burnout")
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Dynamic pressure [Pa]")
    ax.set_title("Dynamic pressure vs. time")
    ax.legend()
    ax.grid(True, alpha=0.3)

    if len(t_s) > 0:
        for ax in axes.flat:
            ax.set_xlim(left=0.0)

    fig.suptitle("Full-flight trajectory simulation (3-DOF point mass)")
    fig.tight_layout()
    return fig


def run_launch_angle_sweep(
    vehicle: BaseVehicleConfig,
    angles_deg: Sequence[float] = PointMass3DOFBoostAnalysis.DEFAULT_SWEEP_ANGLES_DEG,
    *,
    altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
    ground_altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M,
    fins_name: str | None = None,
    motor_name: str | None = None,
    body_name: str | None = None,
    stop_at_burnout: bool = PointMass3DOFBoostAnalysis.DEFAULT_STOP_AT_BURNOUT,
    t_max_s: float = PointMass3DOFBoostAnalysis.DEFAULT_T_MAX_S,
    wind_speed_ms: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SPEED_MS,
    wind_ref_height_m: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_REF_HEIGHT_M,
    wind_shear_exponent: float = PointMass3DOFBoostAnalysis.DEFAULT_WIND_SHEAR_EXPONENT,
    rail_length_m: float = PointMass3DOFBoostAnalysis.DEFAULT_RAIL_LENGTH_M,
    thrust_direction: ThrustDirectionMode = PointMass3DOFBoostAnalysis.DEFAULT_THRUST_DIRECTION,
    pitch_over_time_s: float = PointMass3DOFBoostAnalysis.DEFAULT_PITCH_OVER_TIME_S,
    burnout_elevation_deg: float | None = None,
    motor_file: str | None = None,
) -> list[LaunchAngleSweepPoint]:
    """Sweep the fixed launch angle and report burnout/impact metrics per angle.

    For each angle, the trajectory is integrated from ignition with
    overridden ``launch_angle_deg``, then post-processed.

    Args:
        vehicle: Validated BaseVehicleConfig instance.
        angles_deg: Launch angles [deg] to sweep. Defaults to
            :attr:`PointMass3DOFBoostAnalysis.DEFAULT_SWEEP_ANGLES_DEG`.
        altitude_m: Launch altitude [m]. Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M`.
        ground_altitude_m: Ground impact plane altitude [m]. Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M`.
        fins_name: Explicit name of fin set in ``vehicle.aero_surfaces``.
        motor_name: Explicit name of motor in ``vehicle.propulsion``.
        body_name: Explicit name of body in ``vehicle.bodies``.
        stop_at_burnout: Whether simulation terminates at booster depletion.
            Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_STOP_AT_BURNOUT`.
        t_max_s: Maximum simulation time [s]. Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_T_MAX_S`.
        wind_speed_ms: Wind along +x at ``wind_ref_height_m`` [m/s].
        wind_ref_height_m: Reference height above ground for the wind [m].
        wind_shear_exponent: Power-law wind-shear exponent.
        rail_length_m: Launch rail length [m] (0 = no rail).
        thrust_direction: ``"fixed"``, ``"gravity_turn"`` or ``"pitch_schedule"``.
        pitch_over_time_s: Start of the pitch schedule [s after ignition].
        burnout_elevation_deg: Thrust elevation at burnout for ``"pitch_schedule"`` [deg].
        motor_file: RASP ``.eng`` file with a motor to fly instead of the vehicle's.

    Returns:
        One typed result per launch angle. Full-flight metrics are None
        when stop_at_burnout is True.

    Raises:
        TypeError: If ``vehicle`` is not a BaseVehicleConfig instance.
    """
    if not isinstance(vehicle, BaseVehicleConfig):
        raise TypeError(
            f"vehicle must be a BaseVehicleConfig instance, got {type(vehicle).__name__}"
        )

    sweep_results: list[LaunchAngleSweepPoint] = []
    base_params = resolve_booster_params_from_vehicle(
        vehicle,
        altitude_m=altitude_m,
        ground_altitude_m=ground_altitude_m,
        fins_name=fins_name,
        motor_name=motor_name,
        body_name=body_name,
        stop_at_burnout=stop_at_burnout,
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

    for angle_deg in angles_deg:
        angle_float = float(angle_deg)
        params = replace(
            base_params,
            launch_angle_deg=angle_float,
        )
        sol = integrate_boost_phase(params)
        metrics, _, _ = derive_trajectory_metrics(sol, params)
        sweep_results.append(
            LaunchAngleSweepPoint(
                launch_angle_deg=angle_float,
                burnout_mach=metrics.burnout_mach,
                burnout_altitude=metrics.burnout_altitude,
                burnout_range=metrics.range_at_burnout,
                q_max=metrics.q_max,
                ground_impact_flag=metrics.ground_impact_before_burnout,
                apogee_altitude=metrics.apogee_altitude if not stop_at_burnout else None,
                flight_time=metrics.t_end_s if not stop_at_burnout else None,
                flight_range=metrics.final_x if not stop_at_burnout else None,
            )
        )
    return sweep_results


def format_sweep_csv(sweep_results: list[LaunchAngleSweepPoint]) -> str:
    """Format typed launch-angle sweep results using the established CSV columns.

    Args:
        sweep_results: Output of :func:`run_launch_angle_sweep`.

    Returns:
        String containing CSV-formatted sweep data.
    """
    if not sweep_results:
        return ""
    fieldnames = [
        "launch_angle_deg",
        "burnout_mach",
        "burnout_altitude",
        "burnout_range",
        "q_max",
        "ground_impact_flag",
    ]
    if sweep_results[0].apogee_altitude is not None:
        fieldnames.extend(("apogee_altitude", "flight_time", "flight_range"))
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(fieldnames)
    for point in sweep_results:
        writer.writerow(getattr(point, name) for name in fieldnames)
    return buf.getvalue()


def plot_launch_angle_sweep(
    sweep_results: list[LaunchAngleSweepPoint],
    *,
    ground_altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M,
) -> Figure:
    """Plot burnout Mach and burnout/apogee altitude vs. launch angle.

    All figure saving is handled by :class:`~YAADO_Core.Foundation.flight_logger.FlightLogger`.

    Args:
        sweep_results: Output of :func:`run_launch_angle_sweep`.
        ground_altitude_m: Ground impact plane altitude [m].

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt

    if not sweep_results:
        fig, _ = plt.subplots(figsize=(6, 4))
        return fig

    angles_deg = [point.launch_angle_deg for point in sweep_results]
    mach_vals = [point.burnout_mach for point in sweep_results]
    alt_vals = [point.burnout_altitude for point in sweep_results]
    has_apogee = any(point.apogee_altitude is not None for point in sweep_results)

    n_cols = 3 if has_apogee else 2
    fig, axes = plt.subplots(1, n_cols, figsize=(5 * n_cols, 4))

    # 1. Burnout Mach vs launch angle (auto-scaled to highlight sensitivity)
    ax_mach = axes[0]
    ax_mach.plot(angles_deg, mach_vals, marker="o", color="tab:red")
    ax_mach.set_xlabel("Launch angle [deg]")
    ax_mach.set_ylabel("Burnout Mach [-]")
    ax_mach.set_title("Burnout Mach vs. launch angle")
    ax_mach.grid(True, alpha=0.3)

    # 2. Burnout altitude vs launch angle
    ax_burnout = axes[1]
    ax_burnout.plot(angles_deg, alt_vals, marker="o", color="tab:green")
    ax_burnout.axhline(ground_altitude_m, color="k", linewidth=0.8, linestyle="--")
    min_burnout = min(alt_vals) if alt_vals else ground_altitude_m
    ax_burnout.set_ylim(bottom=min(ground_altitude_m, min_burnout))
    ax_burnout.set_xlabel("Launch angle [deg]")
    ax_burnout.set_ylabel("Burnout altitude [m]")
    ax_burnout.set_title("Burnout altitude vs. launch angle")
    ax_burnout.grid(True, alpha=0.3)

    # 3. Apogee altitude vs launch angle (if full flight simulated)
    if has_apogee:
        ax_apogee = axes[2]
        apogee_points = [
            (point.launch_angle_deg, point.apogee_altitude)
            for point in sweep_results
            if point.apogee_altitude is not None
        ]
        ax_apogee.plot(
            [angle for angle, _ in apogee_points],
            [altitude for _, altitude in apogee_points],
            marker="^",
            color="tab:olive",
            linestyle="--",
        )
        ax_apogee.axhline(ground_altitude_m, color="k", linewidth=0.8, linestyle="--")
        min_apogee = min(
            (altitude for _, altitude in apogee_points), default=ground_altitude_m
        )
        ax_apogee.set_ylim(bottom=min(ground_altitude_m, min_apogee))
        ax_apogee.set_xlabel("Launch angle [deg]")
        ax_apogee.set_ylabel("Apogee altitude [m]")
        ax_apogee.set_title("Apogee altitude vs. launch angle")
        ax_apogee.grid(True, alpha=0.3)

    fig.suptitle("Stage-1 booster: launch-angle sensitivity sweep")
    fig.tight_layout()
    return fig


def run_boost_study(
    vehicle: BaseVehicleConfig,
    *,
    launch_angle_deg: float = PointMass3DOFBoostAnalysis.DEFAULT_LAUNCH_ANGLE_DEG,
    altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M,
    ground_altitude_m: float = PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M,
    fins_name: str | None = None,
    motor_name: str | None = None,
    body_name: str | None = None,
    stop_at_burnout: bool = PointMass3DOFBoostAnalysis.DEFAULT_STOP_AT_BURNOUT,
    t_max_s: float = PointMass3DOFBoostAnalysis.DEFAULT_T_MAX_S,
    enable_logging: bool = True,
    show_figures: bool = False,
    sweep_angles_deg: Sequence[float] = PointMass3DOFBoostAnalysis.DEFAULT_SWEEP_ANGLES_DEG,
) -> PointMassBoostResults:
    """Run a complete trajectory study with sensitivity sweep and visual artifacts.

    Orchestrates the 3-DOF trajectory integration, generates visual trajectory
    plots, runs a launch-angle sensitivity sweep, writes the sweep CSV artifact,
    and serializes the results checkpoint via :class:`FlightLogger`.

    Args:
        vehicle: Validated :class:`~YAADO_Core.Foundation.vehicle_base.BaseVehicleConfig` instance.
        launch_angle_deg: Launch elevation angle above horizontal [deg].
            Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_LAUNCH_ANGLE_DEG`.
        altitude_m: Launch altitude [m]. Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_ALTITUDE_M`.
        ground_altitude_m: Ground impact plane altitude [m]. Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_GROUND_ALTITUDE_M`.
        fins_name: Explicit name of fin set in ``vehicle.aero_surfaces``.
        motor_name: Explicit name of motor in ``vehicle.propulsion``.
        body_name: Explicit name of body in ``vehicle.bodies``.
        stop_at_burnout: Boolean controlling whether the simulation ends
            when the booster is depleted (True, default) or continues through
            unpowered coast to ground impact/apogee (False).
        t_max_s: Maximum simulation time [s]. Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_T_MAX_S`.
        enable_logging: Whether FlightLogger generates disk logs, figures, and checkpoints.
            Defaults to True. Set to False for zero-disk-I/O in sweeps/tests.
        show_figures: Whether FlightLogger shows interactive pop-up figure windows.
            Defaults to False.
        sweep_angles_deg: Sequence of launch angles [deg] to sweep for ground-impact
            sensitivity. Defaults to :attr:`PointMass3DOFBoostAnalysis.DEFAULT_SWEEP_ANGLES_DEG`.

    Returns:
        The baseline :class:`~YAADO_Core.Foundation.analysis_base.AnalysisResults`.

    Raises:
        TypeError: If ``vehicle`` is not a BaseVehicleConfig instance.
    """
    if not isinstance(vehicle, BaseVehicleConfig):
        raise TypeError(
            f"vehicle must be a BaseVehicleConfig instance, got {type(vehicle).__name__}"
        )

    # 1. Baseline analysis
    analysis = PointMass3DOFBoostAnalysis()
    analysis.setup(
        vehicle,
        launch_angle_deg=launch_angle_deg,
        altitude_m=altitude_m,
        ground_altitude_m=ground_altitude_m,
        fins_name=fins_name,
        motor_name=motor_name,
        body_name=body_name,
        stop_at_burnout=stop_at_burnout,
        t_max_s=t_max_s,
        enable_logging=enable_logging,
        show_figures=show_figures,
    )
    results = analysis.execute()
    logger = analysis.logger

    # 2. Visual figure(s)
    ground_alt = ground_altitude_m
    if results.boost_samples is not None:
        fig_boost = plot_boost_phase(
            results.boost_samples,
            burn_time_s=results.nominal_burn_time,
            ground_altitude_m=ground_alt,
        )
        logger.save_figure(fig_boost, "boost_phase.png", show=True)
    if not stop_at_burnout and results.samples is not None:
        fig_full = plot_full_flight(
            results.samples,
            burn_time_s=results.nominal_burn_time,
            ground_altitude_m=ground_alt,
        )
        logger.save_figure(fig_full, "full_flight.png")

    # 3. Parameter sweep: launch angle sensitivity
    logger.info(
        "Running launch-angle sensitivity sweep over %s deg (stop_at_burnout=%s)...",
        list(sweep_angles_deg),
        stop_at_burnout,
    )
    sweep_results = run_launch_angle_sweep(
        vehicle,
        angles_deg=sweep_angles_deg,
        altitude_m=altitude_m,
        ground_altitude_m=ground_altitude_m,
        fins_name=fins_name,
        motor_name=motor_name,
        body_name=body_name,
        stop_at_burnout=stop_at_burnout,
        t_max_s=t_max_s,
    )
    sweep_fig = plot_launch_angle_sweep(sweep_results, ground_altitude_m=ground_alt)
    logger.save_figure(sweep_fig, "launch_angle_sweep.png")

    # 4. Auxiliary artifact: sweep CSV
    logger.save_artifact("launch_angle_sweep.csv", format_sweep_csv(sweep_results))

    # 5. Check for nominal ground impact
    if results.ground_impact_before_burnout:
        logger.warning(
            "Nominal trajectory hit ground before burnout. Check launch angle and initial conditions."
        )

    # Save results checkpoint with study metadata
    logger.save_results(results)
    return results
