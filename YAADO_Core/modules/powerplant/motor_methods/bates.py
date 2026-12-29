"""Internal ballistics of a BATES solid-propellant grain, and the nozzle thrust coefficient.

A BATES grain is a stack of ``N`` cylindrical segments with a central core. The outer
wall is inhibited, so the propellant burns on the core wall and on both segment ends.
After a web thickness ``w`` has burned, the core diameter is ``Di + 2 w`` and the
segment length is ``L - 2 w``.

The solver is quasi-steady. At each web ``w`` the chamber pressure is the one at which
the propellant gas generation equals the nozzle mass flow, and the burn rate follows
from Saint-Robert's law ``r = a Pc^n``. The thrust is ``F = C_F Pc At``, with ``C_F``
from :func:`nozzle_thrust_coefficient`.

References:
    * Sutton and Biblarz, *Rocket Propulsion Elements*, Ch. 11 (burn rate, grain).
    * NACA Report 1135, *Equations, Tables, and Charts for Compressible Flow*,
      Eq. 44 and Eq. 80.
    * NASA TM-105176, Eq. 7 (conical nozzle divergence loss).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, ClassVar

import numpy as np
from scipy.optimize import brentq

from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.constants import P0_ISA
from YAADO_Core.Foundation.units import (
    Dimensionless,
    Kilograms,
    KilogramsPerCubicMeter,
    Meters,
    MetersPerSecond,
    Newtons,
    Pascals,
    Radians,
    Seconds,
    SquareMeters,
)
from YAADO_Core.modules.powerplant.containers import ThrustCurve

if TYPE_CHECKING:
    from matplotlib.figure import Figure

#: Number of web steps used by :func:`solve_bates_burn` when the caller gives none.
DEFAULT_WEB_STEPS: int = 400

#: Summerfield criterion: the flow separates in the divergent part of the nozzle when the
#: exit pressure falls below about 0.25-0.4 of the ambient pressure (Sutton and Biblarz,
#: *Rocket Propulsion Elements*, Ch. 3). The upper bound is used, so the ideal ``C_F`` is
#: only trusted where the nozzle surely flows full.
SEPARATION_PRESSURE_RATIO: float = 0.4


@dataclass(frozen=True)
class BatesGrainConfig:
    """Grain, propellant and nozzle data for a BATES motor.

    The burn rate is ``r = a * Pc**n`` with ``Pc`` in Pa and ``r`` in m/s, so ``a`` has
    the units ``m/s / Pa**n``.

    Attributes:
        outer_diameter: Grain outer diameter ``Do``.
        core_diameter: Initial core diameter ``Di`` (< ``Do``).
        segment_length: Length ``L`` of one segment (> ``Do - Di``).
        n_segments: Number of segments ``N`` (>= 1).
        burn_rate_coefficient: Saint-Robert coefficient ``a`` [m/s/Pa^n].
        burn_rate_exponent: Pressure exponent ``n`` (0 <= n < 1).
        propellant_density: Propellant density ``rho_prop``.
        characteristic_velocity: Characteristic velocity ``c*``.
        throat_area: Nozzle throat area ``At``.
        nozzle_area_ratio: Exit-to-throat area ratio ``epsilon`` (> 1).
        nozzle_half_angle: Half-angle ``alpha`` of the conical divergent section.
        gamma: Ratio of specific heats of the exhaust (> 1).
        ambient_pressure: Ambient pressure ``pa``, taken as constant over the burn.
    """

    outer_diameter: Meters
    core_diameter: Meters
    segment_length: Meters
    n_segments: int
    burn_rate_coefficient: float
    burn_rate_exponent: Dimensionless
    propellant_density: KilogramsPerCubicMeter
    characteristic_velocity: MetersPerSecond
    throat_area: SquareMeters
    nozzle_area_ratio: Dimensionless
    nozzle_half_angle: Radians
    gamma: Dimensionless
    ambient_pressure: Pascals = 0.0

    def __post_init__(self) -> None:
        """Validate the configuration.

        Raises:
            ValueError: If a dimension, rate or ratio is outside its valid range.
        """
        if not 0.0 < self.core_diameter < self.outer_diameter:
            raise ValueError("Need 0 < core_diameter < outer_diameter.")
        if self.segment_length <= self.outer_diameter - self.core_diameter:
            raise ValueError("segment_length must be larger than the web (Do - Di).")
        if self.n_segments < 1:
            raise ValueError("n_segments must be at least 1.")
        if not 0.0 <= self.burn_rate_exponent < 1.0:
            raise ValueError("burn_rate_exponent must satisfy 0 <= n < 1.")
        for name in (
            "burn_rate_coefficient",
            "propellant_density",
            "characteristic_velocity",
            "throat_area",
        ):
            if getattr(self, name) <= 0.0:
                raise ValueError(f"{name} must be positive.")
        if self.ambient_pressure < 0.0:
            raise ValueError("ambient_pressure must not be negative.")
        if self.throat_area >= 0.25 * math.pi * self.core_diameter**2:
            raise ValueError(
                "throat_area must be smaller than the initial core (port) area; otherwise the "
                "core, not the nozzle throat, chokes the flow."
            )
        if self.nozzle_area_ratio <= 1.0:
            raise ValueError("nozzle_area_ratio must be greater than 1.")
        if self.gamma <= 1.0:
            raise ValueError("gamma must be greater than 1.")

    @property
    def web(self) -> Meters:
        """Web thickness ``(Do - Di) / 2``."""
        return 0.5 * (self.outer_diameter - self.core_diameter)

    @property
    def propellant_mass(self) -> Kilograms:
        """Total propellant mass of all segments."""
        volume = (
            self.n_segments
            * 0.25
            * math.pi
            * (self.outer_diameter**2 - self.core_diameter**2)
            * self.segment_length
        )
        return self.propellant_density * volume


@dataclass(frozen=True, eq=False)
class SolidMotorBurnProfile:
    """Time history of a burning solid motor.

    All arrays have the same length and start at ignition (``t = 0``). The last point is
    burnout, when the web is consumed.

    Attributes:
        t: Time [s].
        web_burned: Web thickness burned [m].
        burn_area: Total burning surface area [m^2].
        chamber_pressure: Chamber pressure ``Pc`` [Pa].
        thrust: Thrust ``F`` [N].
        propellant_mass: Propellant mass left in the grain [kg].
    """

    t: np.ndarray
    web_burned: np.ndarray
    burn_area: np.ndarray
    chamber_pressure: np.ndarray
    thrust: np.ndarray
    propellant_mass: np.ndarray


def nozzle_exit_pressure_ratio(area_ratio: float, gamma: float) -> float:
    """Exit-to-chamber pressure ratio ``pe / Pc`` of an ideal nozzle flowing full.

    Finds the supersonic exit Mach number ``Me`` from the area ratio (NACA 1135, Eq. 80)
    and returns the isentropic pressure ratio (Eq. 44).

    Args:
        area_ratio: Exit-to-throat area ratio ``epsilon`` (> 1).
        gamma: Ratio of specific heats (> 1).

    Returns:
        The pressure ratio ``pe / Pc``.

    Raises:
        ValueError: If ``area_ratio`` or ``gamma`` is 1 or less.
    """
    if area_ratio <= 1.0:
        raise ValueError("area_ratio must be greater than 1.")
    if gamma <= 1.0:
        raise ValueError("gamma must be greater than 1.")

    gm1 = gamma - 1.0
    gp1 = gamma + 1.0

    def area_ratio_residual(mach: float) -> float:
        """Isentropic area ratio at ``mach`` minus the nozzle area ratio."""
        return (1.0 / mach) * (2.0 / gp1 * (1.0 + 0.5 * gm1 * mach * mach)) ** (
            0.5 * gp1 / gm1
        ) - area_ratio

    upper = 2.0
    while area_ratio_residual(upper) < 0.0:
        upper *= 2.0
    exit_mach = brentq(area_ratio_residual, 1.0 + 1e-12, upper, xtol=1e-14)
    return float((1.0 + 0.5 * gm1 * exit_mach * exit_mach) ** (-gamma / gm1))


def nozzle_thrust_coefficient(
    area_ratio: float,
    half_angle_rad: float,
    gamma: float,
    ambient_pressure_ratio: float = 0.0,
) -> float:
    """Thrust coefficient of a conical nozzle (ideal isentropic flow, cone loss).

    It finds the supersonic exit Mach number ``Me`` from the area ratio (NACA 1135,
    Eq. 80), then the exit pressure ratio (Eq. 44), the momentum part of ``C_F``, and
    adds the pressure term. The cone loss ``(1 + cos(alpha)) / 2`` (NASA TM-105176,
    Eq. 7) applies to the momentum part only. Viscous losses and flow separation are
    not included, so for a strongly overexpanded nozzle the result is not physical and
    can even be negative; :func:`solve_bates_burn` refuses such cases.

    Args:
        area_ratio: Exit-to-throat area ratio ``epsilon`` (> 1).
        half_angle_rad: Half-angle ``alpha`` of the divergent cone [rad], 0 <= alpha < pi/2.
        gamma: Ratio of specific heats (> 1).
        ambient_pressure_ratio: Ambient to chamber pressure ``pa / Pc`` (>= 0).

    Returns:
        The thrust coefficient ``C_F``.

    Raises:
        ValueError: If ``area_ratio`` or ``gamma`` is 1 or less, if ``half_angle_rad`` is
            negative or at least 90 deg, or if ``ambient_pressure_ratio`` is negative.
    """
    if area_ratio <= 1.0:
        raise ValueError("area_ratio must be greater than 1.")
    if gamma <= 1.0:
        raise ValueError("gamma must be greater than 1.")
    if not 0.0 <= half_angle_rad < 0.5 * math.pi:
        raise ValueError("half_angle_rad must satisfy 0 <= alpha < 90 deg.")
    if ambient_pressure_ratio < 0.0:
        raise ValueError("ambient_pressure_ratio must not be negative.")

    gm1 = gamma - 1.0
    gp1 = gamma + 1.0
    pe_over_pc = nozzle_exit_pressure_ratio(area_ratio, gamma)
    momentum = math.sqrt(
        2.0
        * gamma**2
        / gm1
        * (2.0 / gp1) ** (gp1 / gm1)
        * (1.0 - pe_over_pc ** (gm1 / gamma))
    )
    divergence = 0.5 * (1.0 + math.cos(half_angle_rad))
    return divergence * momentum + (pe_over_pc - ambient_pressure_ratio) * area_ratio


def bates_burn_area(
    config: BatesGrainConfig, web_burned: float | np.ndarray
) -> np.ndarray:
    """Burning surface area of the grain after a web thickness has burned.

    ``Ab(w) = N [pi (Di + 2w)(L - 2w) + (pi / 2)(Do^2 - (Di + 2w)^2)]``: the core wall
    plus the two ends of each segment.

    Args:
        config: Grain configuration.
        web_burned: Web thickness burned ``w`` [m], scalar or array.

    Returns:
        Burning area [m^2], same shape as ``web_burned``.
    """
    w = np.asarray(web_burned, dtype=float)
    core = config.core_diameter + 2.0 * w
    length = config.segment_length - 2.0 * w
    core_wall = math.pi * core * length
    ends = 0.5 * math.pi * (config.outer_diameter**2 - core**2)
    return np.asarray(config.n_segments * (core_wall + ends))


def neutral_segment_length(outer_diameter: Meters, core_diameter: Meters) -> Meters:
    """Segment length for which the burning area at ignition equals that at burnout.

    ``L = (3 Do + Di) / 2``.
    """
    return 0.5 * (3.0 * outer_diameter + core_diameter)


def bates_thrust_curve(config: BatesGrainConfig, profile: SolidMotorBurnProfile) -> ThrustCurve:
    """Thrust curve of a solved burn, for the flight and motor analyses."""
    return ThrustCurve(
        time=profile.t,
        thrust=profile.thrust,
        propellant_mass=config.propellant_mass,
        designation=f"BATES-{config.n_segments}x{config.outer_diameter * 1e3:.0f}mm",
        manufacturer="YAADO",
        diameter=config.outer_diameter,
        length=config.n_segments * config.segment_length,
    )


def solve_bates_burn(
    config: BatesGrainConfig, n_steps: int = DEFAULT_WEB_STEPS
) -> SolidMotorBurnProfile:
    """Compute the pressure, thrust and mass history of a BATES motor.

    The web is stepped from 0 to the full web. At each step the chamber pressure comes
    from the mass balance ``rho Ab a Pc^n = Pc At / c*``:

        ``Pc = (a rho c* Ab / At)^(1 / (1 - n))``.

    The burn rate ``r = a Pc^n`` converts web steps to time, ``dt = dw / r``. The
    thrust is ``F = C_F Pc At``, with ``C_F`` recomputed at each step because
    ``pa / Pc`` changes with ``Pc``. Tail-off after burnout is not modelled.

    The ideal ``C_F`` assumes that the nozzle flows full. If the exit pressure falls
    below ``SEPARATION_PRESSURE_RATIO`` times the ambient pressure at any step, the flow
    would separate and the ideal ``C_F`` (which can then even turn negative) is not
    valid, so the solver raises instead of returning a wrong thrust.

    Args:
        config: Grain, propellant and nozzle data.
        n_steps: Number of web intervals (>= 2).

    Returns:
        The burn profile, from ignition to burnout.

    Raises:
        ValueError: If ``n_steps`` is less than 2, or if the nozzle is so overexpanded
            that the flow would separate (Summerfield criterion).
    """
    if n_steps < 2:
        raise ValueError("n_steps must be at least 2.")

    n = config.burn_rate_exponent
    web = np.linspace(0.0, config.web, n_steps + 1)
    area = bates_burn_area(config, web)
    chamber = (
        config.burn_rate_coefficient
        * config.propellant_density
        * config.characteristic_velocity
        * area
        / config.throat_area
    ) ** (1.0 / (1.0 - n))
    pe_over_pc = nozzle_exit_pressure_ratio(config.nozzle_area_ratio, config.gamma)
    lowest_exit_pressure = pe_over_pc * float(chamber.min())
    if lowest_exit_pressure < SEPARATION_PRESSURE_RATIO * config.ambient_pressure:
        raise ValueError(
            f"Nozzle flow would separate: the exit pressure falls to {lowest_exit_pressure:.0f} Pa "
            f"(chamber {float(chamber.min()):.0f} Pa), below {SEPARATION_PRESSURE_RATIO:g} x the "
            f"ambient {config.ambient_pressure:.0f} Pa (Summerfield criterion). Use a smaller "
            "throat or area ratio, or a lower ambient pressure."
        )
    burn_rate = config.burn_rate_coefficient * chamber**n
    dt = np.diff(web) / (0.5 * (burn_rate[1:] + burn_rate[:-1]))
    time = np.concatenate(([0.0], np.cumsum(dt)))

    thrust_coeff = np.array(
        [
            nozzle_thrust_coefficient(
                config.nozzle_area_ratio,
                config.nozzle_half_angle,
                config.gamma,
                config.ambient_pressure / float(pc),
            )
            for pc in chamber
        ]
    )
    thrust = thrust_coeff * chamber * config.throat_area

    core = config.core_diameter + 2.0 * web
    length = config.segment_length - 2.0 * web
    remaining_volume = (
        config.n_segments
        * 0.25
        * math.pi
        * (config.outer_diameter**2 - core**2)
        * length
    )
    return SolidMotorBurnProfile(
        t=time,
        web_burned=web,
        burn_area=area,
        chamber_pressure=chamber,
        thrust=thrust,
        propellant_mass=config.propellant_density * remaining_volume,
    )


@dataclass(frozen=True)
class BatesGrainResults(BaseAnalysisResults):
    """Headline numbers of one BATES burn, with the full time history.

    Attributes:
        burn_time: Time from ignition to burnout.
        peak_thrust: Largest thrust over the burn.
        average_thrust: Total impulse divided by burn time.
        total_impulse: Total impulse [N*s].
        specific_impulse: Delivered specific impulse.
        peak_chamber_pressure: Largest chamber pressure.
        propellant_mass: Propellant mass at ignition.
        profile: Time history of the burn.
        grain: Grain, propellant and nozzle of the run.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = (
        "burn_time",
        "peak_thrust",
        "average_thrust",
        "total_impulse",
        "specific_impulse",
        "peak_chamber_pressure",
        "propellant_mass",
    )

    burn_time: Seconds
    peak_thrust: Newtons
    average_thrust: Newtons
    total_impulse: Annotated[float, "N*s"]
    specific_impulse: Seconds
    peak_chamber_pressure: Pascals
    propellant_mass: Kilograms
    profile: SolidMotorBurnProfile
    grain: BatesGrainConfig


class BatesGrainAnalysis(BaseAnalysis[BatesGrainResults]):
    """Internal ballistics of a BATES grain, from scalar options.

    The vehicle is only passed through: the grain, propellant and nozzle come from the
    options, because ``SolidMotor`` describes a motor by its thrust and burn time. Fly the
    computed thrust curve with the 3-DOF analysis: it reads the ``motor.eng`` of a saved run.

    Example:
        analysis = BatesGrainAnalysis()
        analysis.setup(vehicle, outer_diameter_m=0.0762, core_diameter_m=0.0254)
        results = analysis.execute()
    """

    fidelity = FidelityLevel.LEVEL_0

    # Editable starting values (a small APCP-like motor), to be replaced by the user's own.
    DEFAULT_OUTER_DIAMETER_M: ClassVar[float] = 0.0762
    DEFAULT_CORE_DIAMETER_M: ClassVar[float] = 0.0254
    DEFAULT_N_SEGMENTS: ClassVar[int] = 4
    DEFAULT_BURN_RATE_REF_MS: ClassVar[float] = 0.0075
    DEFAULT_BURN_RATE_REF_PRESSURE_PA: ClassVar[float] = 6.9e6
    DEFAULT_BURN_RATE_EXPONENT: ClassVar[float] = 0.35
    DEFAULT_PROPELLANT_DENSITY: ClassVar[float] = 1750.0
    DEFAULT_CHARACTERISTIC_VELOCITY: ClassVar[float] = 1500.0
    DEFAULT_THROAT_DIAMETER_M: ClassVar[float] = 0.019
    DEFAULT_AREA_RATIO: ClassVar[float] = 6.0
    DEFAULT_HALF_ANGLE_DEG: ClassVar[float] = 12.0
    DEFAULT_GAMMA: ClassVar[float] = 1.22
    DEFAULT_AMBIENT_PRESSURE_PA: ClassVar[float] = P0_ISA

    def __init__(self, name: str = "bates_grain") -> None:
        super().__init__(name)
        self._config: BatesGrainConfig | None = None

    def _setup(
        self,
        vehicle: Any,
        *,
        outer_diameter_m: float = DEFAULT_OUTER_DIAMETER_M,
        core_diameter_m: float = DEFAULT_CORE_DIAMETER_M,
        segment_length_m: float | None = None,
        n_segments: int = DEFAULT_N_SEGMENTS,
        burn_rate_ref_ms: float = DEFAULT_BURN_RATE_REF_MS,
        burn_rate_ref_pressure_pa: float = DEFAULT_BURN_RATE_REF_PRESSURE_PA,
        burn_rate_exponent: float = DEFAULT_BURN_RATE_EXPONENT,
        propellant_density: float = DEFAULT_PROPELLANT_DENSITY,
        characteristic_velocity: float = DEFAULT_CHARACTERISTIC_VELOCITY,
        throat_diameter_m: float = DEFAULT_THROAT_DIAMETER_M,
        nozzle_area_ratio: float = DEFAULT_AREA_RATIO,
        nozzle_half_angle_deg: float = DEFAULT_HALF_ANGLE_DEG,
        gamma: float = DEFAULT_GAMMA,
        ambient_pressure_pa: float = DEFAULT_AMBIENT_PRESSURE_PA,
        **kwargs: Any,
    ) -> None:
        """Build the grain configuration from the options.

        Args:
            vehicle: Vehicle, not used.
            outer_diameter_m: Grain outer diameter [m].
            core_diameter_m: Initial core diameter [m].
            segment_length_m: Segment length [m]; ``None`` takes the neutral length.
            n_segments: Number of segments.
            burn_rate_ref_ms: Burn rate at the reference pressure [m/s].
            burn_rate_ref_pressure_pa: Reference pressure of the burn rate [Pa].
            burn_rate_exponent: Pressure exponent ``n`` of the burn rate.
            propellant_density: Propellant density [kg/m^3].
            characteristic_velocity: Characteristic velocity ``c*`` [m/s].
            throat_diameter_m: Nozzle throat diameter [m].
            nozzle_area_ratio: Exit-to-throat area ratio.
            nozzle_half_angle_deg: Half-angle of the conical divergent section [deg].
            gamma: Ratio of specific heats of the exhaust.
            ambient_pressure_pa: Ambient pressure over the burn [Pa].
            **kwargs: Not used.

        Raises:
            ValueError: If an option is out of range.
        """
        if burn_rate_ref_ms <= 0.0 or burn_rate_ref_pressure_pa <= 0.0 or throat_diameter_m <= 0.0:
            raise ValueError("Reference burn rate, reference pressure and throat diameter must be positive.")
        self._config = BatesGrainConfig(
            outer_diameter=outer_diameter_m,
            core_diameter=core_diameter_m,
            segment_length=(
                neutral_segment_length(outer_diameter_m, core_diameter_m)
                if segment_length_m is None
                else segment_length_m
            ),
            n_segments=int(n_segments),
            burn_rate_coefficient=burn_rate_ref_ms / burn_rate_ref_pressure_pa**burn_rate_exponent,
            burn_rate_exponent=burn_rate_exponent,
            propellant_density=propellant_density,
            characteristic_velocity=characteristic_velocity,
            throat_area=math.pi / 4.0 * throat_diameter_m**2,
            nozzle_area_ratio=nozzle_area_ratio,
            nozzle_half_angle=math.radians(nozzle_half_angle_deg),
            gamma=gamma,
            ambient_pressure=ambient_pressure_pa,
        )

    def _compute(self) -> BatesGrainResults:
        """Solve the burn and collect the headline numbers."""
        if self._config is None:
            raise RuntimeError(f"Analysis '{self.name}' must be setup before computation.")
        profile = solve_bates_burn(self._config)
        curve = bates_thrust_curve(self._config, profile)
        return BatesGrainResults(
            name=self.name,
            fidelity=self.fidelity,
            burn_time=curve.burn_time,
            peak_thrust=curve.peak_thrust,
            average_thrust=curve.average_thrust,
            total_impulse=curve.total_impulse,
            specific_impulse=curve.specific_impulse,
            peak_chamber_pressure=float(np.max(profile.chamber_pressure)),
            propellant_mass=self._config.propellant_mass,
            profile=profile,
            grain=self._config,
        )


def plot_burn_profile(profile: SolidMotorBurnProfile) -> Figure:
    """Plot thrust and chamber pressure against time.

    Args:
        profile: Burn history from :func:`solve_bates_burn`.

    Returns:
        A matplotlib figure with the thrust curve and the chamber pressure curve.
    """
    from matplotlib.figure import Figure

    fig = Figure(figsize=(8.0, 6.0), layout="constrained")
    ax_thrust, ax_pressure = fig.subplots(2, 1, sharex=True)
    ax_thrust.plot(profile.t, profile.thrust)
    ax_thrust.set_ylabel("Thrust [N]")
    ax_thrust.grid(True, alpha=0.3)
    ax_pressure.plot(profile.t, profile.chamber_pressure / 1.0e6)
    ax_pressure.set_ylabel("Chamber pressure [MPa]")
    ax_pressure.set_xlabel("Time [s]")
    ax_pressure.grid(True, alpha=0.3)
    return fig
