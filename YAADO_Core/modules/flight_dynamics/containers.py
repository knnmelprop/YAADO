"""Typed result containers for flight dynamics analyses.

Provides strongly typed dataclasses for trajectory metrics, samples, and simulation results.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import ClassVar

import numpy as np

from YAADO_Core.Foundation.analysis_base import BaseAnalysisResults
from YAADO_Core.Foundation.units import (
    Degrees,
    Dimensionless,
    Joules,
    Kilograms,
    KilogramsPerSecond,
    Meters,
    MetersPerSecond,
    MetersPerSecond2,
    Newtons,
    Pascals,
    Seconds,
    Watts,
)


@dataclass(frozen=True)
class TrajectorySamples:
    """Dense evaluation arrays and key trajectory indices."""

    t_s: np.ndarray
    x_m: np.ndarray
    h_m: np.ndarray
    v_ms: np.ndarray
    mach: np.ndarray
    q_pa: np.ndarray
    thrust_n: np.ndarray
    mass_kg: np.ndarray
    q_max_idx: int
    apogee_idx: int
    burn_time_s: float
    ground_altitude_m: float = 0.0


@dataclass(frozen=True)
class LaunchAngleSweepPoint:
    """Typed metrics for one launch-angle sweep point.

    Full-flight metrics are None when the sweep stops at motor burnout.
    """

    launch_angle_deg: Degrees
    burnout_mach: Dimensionless
    burnout_altitude: Meters
    burnout_range: Meters
    q_max: Pascals
    ground_impact_flag: bool
    apogee_altitude: Meters | None
    flight_time: Seconds | None
    flight_range: Meters | None


@dataclass(frozen=True)
class PointMassBoostResults(BaseAnalysisResults):
    """Strongly typed outputs for 3-DOF point-mass rocket boost trajectory simulation.

    Every field is a typed attribute with semantic SI unit annotations.
    Scalar metrics and units are reflected automatically via :meth:`BaseAnalysisResults.scalars`
    and :meth:`BaseAnalysisResults.units`.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = (
        "apogee_altitude",
        "burnout_velocity",
        "burnout_mach",
        "q_max",
        "t_end_s",
        "final_x",
    )

    burnout_time: Seconds
    burnout_velocity: MetersPerSecond
    burnout_mach: Dimensionless
    burnout_altitude: Meters
    q_max: Pascals
    range_at_burnout: Meters
    nominal_burn_time: Seconds
    ground_impact_before_burnout: bool
    burnout_vx: MetersPerSecond
    burnout_vh: MetersPerSecond
    stopped_reason: str
    ground_impact: bool
    t_end_s: Seconds
    final_x: Meters
    final_h: Meters
    final_v: MetersPerSecond
    final_mach: Dimensionless
    apogee_altitude: Meters
    apogee_time: Seconds
    apogee_range: Meters
    flight_time: Seconds
    flight_range: Meters
    impact_velocity: MetersPerSecond = 0.0
    samples: TrajectorySamples | None = None
    boost_samples: TrajectorySamples | None = None
    rail_departure_time: Seconds = 0.0
    rail_departure_velocity: MetersPerSecond = 0.0
    left_rail: bool = True
    motor: str = ""
    assumptions: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParachuteConfig:
    """Parachute inputs for the descent analysis (there is no recovery schema yet).

    Attributes:
        drogue_cd: Drag coefficient of the drogue, based on its reference area.
        drogue_diameter: Drogue reference diameter [m]; area is ``pi / 4 * d^2``.
        main_cd: Drag coefficient of the main parachute.
        main_diameter: Main parachute reference diameter [m].
        main_deployment_altitude: Main deployment altitude above the ground plane [m].
        descent_speed_limit: Optional limit for the landing speed [m/s] (for example
            from competition rules); ``None`` means no limit is checked.
    """

    drogue_cd: Dimensionless
    drogue_diameter: Meters
    main_cd: Dimensionless
    main_diameter: Meters
    main_deployment_altitude: Meters
    descent_speed_limit: MetersPerSecond | None = None

    def __post_init__(self) -> None:
        """Validate the parachute inputs.

        Raises:
            ValueError: If a coefficient, diameter or altitude is not positive, or the
                speed limit is given and not positive.
        """
        for name in (
            "drogue_cd",
            "drogue_diameter",
            "main_cd",
            "main_diameter",
            "main_deployment_altitude",
        ):
            if getattr(self, name) <= 0.0:
                raise ValueError(f"{name} must be positive.")
        if self.descent_speed_limit is not None and self.descent_speed_limit <= 0.0:
            raise ValueError("descent_speed_limit must be positive.")


@dataclass(frozen=True)
class DescentSamples:
    """Dense arrays of the descent, from apogee to landing."""

    t_s: np.ndarray
    x_m: np.ndarray
    h_m: np.ndarray
    vx_ms: np.ndarray
    vh_ms: np.ndarray
    speed_ms: np.ndarray
    main_open_idx: int


@dataclass(frozen=True)
class ParachuteDescentResults(BaseAnalysisResults):
    """Outputs of the parachute descent after apogee.

    Attributes:
        mass: Vehicle mass during the descent (burnout mass) [kg].
        apogee_altitude: Altitude where the descent starts [m].
        drogue_descent_speed: Speed just before the main opens [m/s] (equal to the
            speed at the end of the drogue phase).
        main_descent_speed: Speed at touchdown under the main [m/s].
        descent_time: Time from apogee to landing [s].
        main_deployment_time: Time from apogee to main opening [s].
        landing_x: Downrange position at landing [m].
        peak_deceleration: Largest parachute drag deceleration ``D / m`` over the descent,
            usually at main opening, or at drogue opening after a fast apogee [m/s^2].
            With instant opening this is an upper bound, not an opening-shock load.
        landing_speed_within_limit: Whether the touchdown speed is within the user's
            limit; None if no limit was given.
        samples: Dense time history of the descent.
        assumptions: What the flight assumes about a motor from a file.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = (
        "drogue_descent_speed",
        "main_descent_speed",
        "descent_time",
        "landing_x",
        "peak_deceleration",
    )

    mass: Kilograms
    apogee_altitude: Meters
    drogue_descent_speed: MetersPerSecond
    main_descent_speed: MetersPerSecond
    descent_time: Seconds
    main_deployment_time: Seconds
    landing_x: Meters
    peak_deceleration: MetersPerSecond2
    landing_speed_within_limit: bool | None = None
    samples: DescentSamples | None = None
    assumptions: tuple[str, ...] = ()


@dataclass(frozen=True)
class DispersionSpread:
    """Standard deviations for Monte Carlo dispersion sampling.

    Attributes:
        launch_mass_kg: Launch mass spread [kg].
        propellant_mass_kg: Propellant mass spread [kg].
        isp_s: Specific impulse spread [s].
        drag_multiplier: Drag multiplier spread around 1.0 [-].
        launch_angle_deg: Launch elevation angle spread [deg].
        launch_azimuth_deg: Launch azimuth angle spread [deg].
        wind_speed_ms: Wind speed spread [m/s].
    """

    launch_mass_kg: Kilograms = 0.0
    propellant_mass_kg: Kilograms = 0.0
    isp_s: Seconds = 0.0
    drag_multiplier: Dimensionless = 0.0
    launch_angle_deg: Degrees = 0.0
    launch_azimuth_deg: Degrees = 0.0
    wind_speed_ms: MetersPerSecond = 0.0

    def __post_init__(self) -> None:
        """Validate that all standard deviations are non-negative."""
        for field in fields(self):
            if getattr(self, field.name) < 0.0:
                raise ValueError(f"{field.name} must not be negative.")


@dataclass(frozen=True)
class LaunchSite:
    """Geodetic launch site and nominal launch azimuth.

    Attributes:
        latitude_deg: Site geodetic latitude [deg] (within +-89 deg).
        longitude_deg: Site geodetic longitude [deg] (within +-180 deg).
        altitude_m: Site elevation above mean sea level [m].
        azimuth_deg: Nominal launch azimuth clockwise from true north [deg].
    """

    latitude_deg: Degrees
    longitude_deg: Degrees
    altitude_m: Meters
    azimuth_deg: Degrees = 0.0

    def __post_init__(self) -> None:
        """Validate latitude and longitude bounds."""
        if not (-89.0 <= self.latitude_deg <= 89.0):
            raise ValueError(f"latitude_deg must be within [-89, 89], got {self.latitude_deg}.")
        if not (-180.0 <= self.longitude_deg <= 180.0):
            raise ValueError(f"longitude_deg must be within [-180, 180], got {self.longitude_deg}.")


@dataclass(frozen=True)
class DispersionSamples:
    """Apogee and landing point of every flight that reached the ground."""

    apogee_m: np.ndarray
    downrange_m: np.ndarray
    azimuth_deg: np.ndarray
    east_m: np.ndarray
    north_m: np.ndarray
    latitude_deg: np.ndarray
    longitude_deg: np.ndarray


@dataclass(frozen=True)
class ApogeeCurve:
    """Share of the flights that reach at least each altitude."""

    apogee_m: np.ndarray
    share_reaching: np.ndarray


@dataclass(frozen=True)
class NominalPath:
    """Path of the flight without any scatter, from launch to landing."""

    x_m: np.ndarray
    h_m: np.ndarray


@dataclass(frozen=True)
class LandingEllipse:
    """2-D covariance landing dispersion ellipse in local east/north coordinates.

    Attributes:
        center_east_m: Mean east offset from launch site [m].
        center_north_m: Mean north offset from launch site [m].
        semi_major_m: Semi-major axis [m].
        semi_minor_m: Semi-minor axis [m].
        orientation_deg: Major-axis orientation clockwise from north [deg].
    """

    center_east_m: Meters
    center_north_m: Meters
    semi_major_m: Meters
    semi_minor_m: Meters
    orientation_deg: Degrees


@dataclass(frozen=True)
class LandingDispersionResults(BaseAnalysisResults):
    """Spread of apogee and landing point over many flights with random inputs.

    Altitudes are above sea level. The landing ellipse is the 2-sigma ellipse of the landing
    points, which holds about 86% of them; its orientation is that of the major axis,
    clockwise from north.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = (
        "apogee_mean",
        "apogee_std",
        "apogee_p05",
        "apogee_p95",
        "apogee_probability",
        "landing_semi_major",
        "landing_semi_minor",
        "nominal_downrange",
    )

    n_runs: int
    seed: int
    apogee_mean: Meters
    apogee_std: Meters
    apogee_p05: Meters
    apogee_p50: Meters
    apogee_p95: Meters
    required_apogee: Meters
    apogee_probability: Dimensionless
    nominal_apogee: Meters
    nominal_downrange: Meters
    landing_mean_east: Meters
    landing_mean_north: Meters
    landing_semi_major: Meters
    landing_semi_minor: Meters
    landing_orientation: Degrees
    n_failed: int
    recovery: str
    site: LaunchSite
    samples: DispersionSamples
    apogee_curve: ApogeeCurve
    nominal_path: NominalPath
    assumptions: tuple[str, ...] = ()


@dataclass(frozen=True)
class SpeedPoint:
    """Level flight of an aircraft at one airspeed.

    Attributes:
        velocity: Airspeed.
        drag: Drag, which is the thrust that level flight needs.
        max_thrust: Largest thrust of the engines.
        climb_rate: Steady climb rate at the largest thrust; negative where it does not suffice.
        fuel_flow: Fuel flow in level flight, or None with batteries or too little thrust.
        battery_power: Battery power in level flight, or None with fuel or too little thrust.
    """

    velocity: MetersPerSecond
    drag: Newtons
    max_thrust: Newtons
    climb_rate: MetersPerSecond
    fuel_flow: KilogramsPerSecond | None
    battery_power: Watts | None


@dataclass(frozen=True)
class AltitudePoint:
    """Limits of steady flight of an aircraft at one altitude.

    Attributes:
        altitude: ISA altitude.
        stall_speed: Stall speed.
        min_speed: Lowest speed of level flight: the stall, or the thrust.
        max_speed: Highest speed of level flight.
        climb_rate: Best climb rate.
        climb_speed: Speed of the best climb rate.
    """

    altitude: Meters
    stall_speed: MetersPerSecond
    min_speed: MetersPerSecond
    max_speed: MetersPerSecond
    climb_rate: MetersPerSecond
    climb_speed: MetersPerSecond


@dataclass(frozen=True)
class AircraftPerformanceResults(BaseAnalysisResults):
    """Steady flight performance of an aircraft at its takeoff mass.

    Speeds are true airspeeds. Range and endurance are None without fuel or batteries.

    Attributes:
        engines: Names of the engines.
        altitude: ISA altitude of all results but the ceilings.
        mass: Takeoff mass.
        wing_loading: Weight over wing area.
        cl_max: Largest lift coefficient.
        stall_speed: Speed at the largest lift coefficient.
        max_speed: Highest speed of level flight.
        max_mach: Mach number at the highest speed.
        climb_rate: Best climb rate.
        climb_speed: Speed of the best climb rate.
        climb_angle: Angle of the climb at that speed.
        service_ceiling: Altitude where the best climb rate is 100 ft/min.
        absolute_ceiling: Altitude where the aircraft no longer climbs.
        max_lift_to_drag: Best glide ratio.
        glide_speed: Speed of the best glide.
        cruise_speed: Cruise speed.
        cruise_lift_to_drag: Lift over drag at the cruise speed.
        cruise_thrust: Thrust at the cruise speed.
        cruise_throttle: Cruise thrust over the largest thrust at that speed.
        cruise_fuel_flow: Fuel flow at the cruise speed, or None with batteries.
        cruise_power: Battery power at the cruise speed, or None with fuel.
        cruise_range: Range at the cruise speed.
        cruise_endurance: Endurance at the cruise speed.
        best_range: Largest range.
        best_range_speed: Speed of the largest range, at takeoff mass.
        best_endurance: Longest endurance.
        best_endurance_speed: Speed of the longest endurance, at takeoff mass.
        usable_fuel: Fuel without the reserve, or None with batteries.
        usable_energy: Battery energy without the reserve, or None with fuel.
        speeds: Level flight and climb over airspeed.
        envelope: Limits of steady flight over altitude.
        assumptions: Choices made where the vehicle leaves the performance open.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = (
        "stall_speed",
        "max_speed",
        "climb_rate",
        "best_range",
        "best_endurance",
    )

    engines: tuple[str, ...]
    altitude: Meters
    mass: Kilograms
    wing_loading: Pascals
    cl_max: Dimensionless
    stall_speed: MetersPerSecond
    max_speed: MetersPerSecond
    max_mach: Dimensionless
    climb_rate: MetersPerSecond
    climb_speed: MetersPerSecond
    climb_angle: Degrees
    service_ceiling: Meters
    absolute_ceiling: Meters
    max_lift_to_drag: Dimensionless
    glide_speed: MetersPerSecond
    cruise_speed: MetersPerSecond
    cruise_lift_to_drag: Dimensionless
    cruise_thrust: Newtons
    cruise_throttle: Dimensionless
    cruise_fuel_flow: KilogramsPerSecond | None
    cruise_power: Watts | None
    cruise_range: Meters | None
    cruise_endurance: Seconds | None
    best_range: Meters | None
    best_range_speed: MetersPerSecond | None
    best_endurance: Seconds | None
    best_endurance_speed: MetersPerSecond | None
    usable_fuel: Kilograms | None
    usable_energy: Joules | None
    speeds: tuple[SpeedPoint, ...]
    envelope: tuple[AltitudePoint, ...]
    assumptions: tuple[str, ...]
