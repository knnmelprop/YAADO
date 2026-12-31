"""Steady flight performance of an aircraft: stall, speeds, climb, ceiling, range, endurance.

The drag comes from the drag buildup and the thrust from the engines of the vehicle. Every
speed on a grid is a steady level flight or climb; the best ones give the results. Fuel is
burnt in steps of the mass, and a battery keeps the mass.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from matplotlib.figure import Figure

from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.atmosphere import AtmosphereState, isa_atmosphere
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.containers import (
    AircraftPerformanceResults,
    AltitudePoint,
    SpeedPoint,
)
from YAADO_Core.modules.powerplant.thrust_methods.thrust_sources import (
    Propulsion,
    propulsion_from_vehicle,
)
from YAADO_Core.modules.wind_tunnel.methods.drag_buildup.drag_buildup import (
    DEFAULT_EXCRESCENCE_FRACTION,
    DEFAULT_MAX_LAMINAR_FRACTION,
    DEFAULT_TRANSITION_REYNOLDS,
    MAX_MACH,
    DragModel,
    drag_model_from_vehicle,
)

FloatArray = npt.NDArray[np.float64]

#: Climb rate at the service ceiling: 100 ft/min [m/s].
SERVICE_CLIMB_RATE = 0.508
#: Largest lift coefficient of a plain section at the Reynolds numbers of small aircraft.
TYPICAL_SECTION_CL_MAX = 1.4
#: Highest altitude of the ceiling search [m].
MAX_ALTITUDE = 20000.0

_SPEEDS = 300
_ENVELOPE_SPEEDS = 120
_ENVELOPE_ALTITUDES = 21
_MASS_STEPS = 21


@dataclass(frozen=True)
class SpeedSweep:
    """Flight of one mass at one altitude, at every speed of a grid.

    Attributes:
        mass: Mass [kg].
        stall_speed: Stall speed [m/s].
        velocity: Airspeeds from the stall up [m/s].
        drag: Drag in level flight [N].
        max_thrust: Largest thrust [N].
        climb_rate: Steady climb rate at the largest thrust [m/s].
    """

    mass: float
    stall_speed: float
    velocity: FloatArray
    drag: FloatArray
    max_thrust: FloatArray
    climb_rate: FloatArray

    @property
    def is_level(self) -> npt.NDArray[np.bool_]:
        """Where the thrust suffices for level flight."""
        return np.asarray(self.max_thrust >= self.drag)

    @property
    def speed_limits(self) -> tuple[float, float] | None:
        """Lowest and highest speed of level flight, or None if the thrust never suffices."""
        level = np.flatnonzero(self.is_level)
        if not level.size:
            return None
        return self._edge(level[0], -1), self._edge(level[-1], 1)

    def _edge(self, index: int, step: int) -> float:
        """Speed where thrust and drag cross, between a grid speed and the one beyond it."""
        beyond = index + step
        if not 0 <= beyond < self.velocity.size:
            return float(self.velocity[index])
        excess = self.max_thrust - self.drag
        share = excess[index] / (excess[index] - excess[beyond])
        return float(self.velocity[index] + share * (self.velocity[beyond] - self.velocity[index]))


@dataclass(frozen=True)
class Aircraft:
    """Drag, engines and largest lift of an aircraft.

    Attributes:
        drag: Drag model.
        propulsion: Engines with their fuel or batteries.
        cl_max: Largest lift coefficient.
        speed_margin: Lowest speed of climb, cruise and loiter, over the stall speed.
    """

    drag: DragModel
    propulsion: Propulsion
    cl_max: float
    speed_margin: float

    def stall_speed(self, mass: float, air: AtmosphereState) -> float:
        """Speed of level flight at the largest lift coefficient [m/s]."""
        return math.sqrt(2.0 * mass * G0 / (air.density * self.drag.ref_area * self.cl_max))

    def polar(self, velocity: FloatArray, air: AtmosphereState) -> tuple[FloatArray, FloatArray]:
        """Zero-lift drag coefficient and factor K at each speed."""
        cd0 = np.array([self.drag.cd0(float(speed), air) for speed in velocity])
        return cd0, np.array([self.drag.induced_factor(float(value)) for value in cd0])

    def level_drag(
        self,
        lift: FloatArray | float,
        velocity: FloatArray,
        polar: tuple[FloatArray, FloatArray],
        air: AtmosphereState,
    ) -> FloatArray:
        """Drag at a lift and each speed [N]."""
        pressure = 0.5 * air.density * velocity**2 * self.drag.ref_area
        return np.asarray(pressure * polar[0] + polar[1] * lift**2 / pressure)

    def sweep(
        self, mass: float, air: AtmosphereState, speeds: int, highest: float | None = None
    ) -> SpeedSweep:
        """Level flight and climb from the stall speed up.

        Args:
            mass: Mass [kg].
            air: Atmosphere at the altitude.
            speeds: Number of speeds.
            highest: Highest speed [m/s]. Defaults to that of the largest Mach number.
        """
        stall = self.stall_speed(mass, air)
        limit = MAX_MACH * air.speed_of_sound
        velocity = np.linspace(stall, max(min(highest or limit, limit), 1.01 * stall), speeds)
        polar = self.polar(velocity, air)
        weight = mass * G0
        thrust = self.propulsion.max_thrust(velocity, air)
        # In a climb the wing carries less than the weight.
        sine = np.zeros_like(velocity)
        for _ in range(12):
            lift = weight * np.sqrt(1.0 - sine**2)
            sine = np.clip((thrust - self.level_drag(lift, velocity, polar, air)) / weight, -1.0, 1.0)
        return SpeedSweep(
            mass=mass,
            stall_speed=stall,
            velocity=velocity,
            drag=self.level_drag(weight, velocity, polar, air),
            max_thrust=thrust,
            climb_rate=velocity * sine,
        )

    def fine_sweep(self, mass: float, air: AtmosphereState, speeds: int) -> SpeedSweep:
        """A sweep that ends just above the highest speed of level flight."""
        limits = self.sweep(mass, air, speeds).speed_limits
        return self.sweep(mass, air, speeds, None if limits is None else 1.06 * limits[1])

    def best_climb(self, sweep: SpeedSweep) -> tuple[float, float]:
        """Best climb rate and its speed, at a safe margin above the stall [m/s]."""
        safe = sweep.velocity >= self.speed_margin * sweep.stall_speed
        rates = np.where(safe, sweep.climb_rate, -np.inf) if safe.any() else sweep.climb_rate
        best = int(np.argmax(rates))
        return float(rates[best]), float(sweep.velocity[best])

    def climbs_at(self, mass: float, altitude: float) -> float:
        """Best climb rate at an altitude [m/s]."""
        return self.best_climb(self.fine_sweep(mass, isa_atmosphere(altitude), _ENVELOPE_SPEEDS))[0]

    def ceiling(self, mass: float, climb_rate: float) -> float:
        """Altitude where the best climb rate falls to a value, at most :data:`MAX_ALTITUDE` [m]."""
        if self.climbs_at(mass, 0.0) <= climb_rate:
            return 0.0
        low, high = 0.0, MAX_ALTITUDE
        if self.climbs_at(mass, high) >= climb_rate:
            return high
        while high - low > 1.0:
            middle = 0.5 * (low + high)
            low, high = (middle, high) if self.climbs_at(mass, middle) > climb_rate else (low, middle)
        return low

    def envelope(self, mass: float, ceiling: float) -> tuple[AltitudePoint, ...]:
        """Limits of steady flight from sea level to the ceiling."""
        points: list[AltitudePoint] = []
        for altitude in np.linspace(0.0, ceiling, _ENVELOPE_ALTITUDES):
            air = isa_atmosphere(float(altitude))
            sweep = self.fine_sweep(mass, air, _ENVELOPE_SPEEDS)
            limits = sweep.speed_limits
            if limits is None:
                break
            rate, speed = self.best_climb(sweep)
            points.append(AltitudePoint(float(altitude), sweep.stall_speed, *limits, rate, speed))
        return tuple(points)


@dataclass(frozen=True)
class Cruise:
    """Flight on the usable fuel or energy, at one speed or at the best speed for each mass.

    Attributes:
        distance: Range in still air [m].
        duration: Endurance [s].
        speed: Speed at the start [m/s].
    """

    distance: float
    duration: float
    speed: float


class CruiseModel:
    """Range and endurance of an aircraft at one altitude.

    Args:
        aircraft: Drag, engines and largest lift.
        start: Sweep at the takeoff mass; its speeds are the ones to choose from.
        air: Atmosphere at the altitude.
        usable: Usable fuel [kg] or battery energy [J].
    """

    def __init__(
        self, aircraft: Aircraft, start: SpeedSweep, air: AtmosphereState, usable: float
    ) -> None:
        self._aircraft, self._air, self._usable = aircraft, air, usable
        self._velocity, self._thrust = start.velocity, start.max_thrust
        self._polar = aircraft.polar(start.velocity, air)
        burnt = 0.0 if aircraft.propulsion.is_electric else usable
        steps = 1 if burnt == 0.0 else _MASS_STEPS
        self._masses = np.linspace(start.mass, start.mass - burnt, steps)

    def _consumption(self, mass: float) -> FloatArray:
        """Fuel flow or battery power in level flight; infinite at speeds that are not flown."""
        drag = self._aircraft.level_drag(mass * G0, self._velocity, self._polar, self._air)
        flow = self._aircraft.propulsion.consumption(
            np.minimum(drag, self._thrust), self._velocity, self._air
        )
        slowest = self._aircraft.speed_margin * self._aircraft.stall_speed(mass, self._air)
        return np.where((drag <= self._thrust) & (self._velocity >= slowest), flow, np.inf)

    def best(self, merit: Callable[[FloatArray, FloatArray], FloatArray]) -> Cruise | None:
        """Flight at the speed with the largest merit for each mass, or None if none is flown.

        Args:
            merit: Merit of each speed from the speeds [m/s] and the consumption.
        """
        speeds: list[float] = []
        flows: list[float] = []
        for mass in self._masses:
            flow = self._consumption(float(mass))
            best = int(np.argmax(merit(self._velocity, flow)))
            if not math.isfinite(flow[best]):
                return None
            speeds.append(float(self._velocity[best]))
            flows.append(float(flow[best]))
        return self._flown(np.array(speeds), np.array(flows))

    def at(self, speed: float) -> Cruise | None:
        """Flight at a constant speed, or None if the aircraft cannot hold it to the end."""
        flows = np.array(
            [np.interp(speed, self._velocity, self._consumption(float(mass))) for mass in self._masses]
        )
        return self._flown(np.full_like(flows, speed), flows) if np.isfinite(flows).all() else None

    def _flown(self, speeds: FloatArray, flows: FloatArray) -> Cruise:
        """Sum over the masses, or over the energy at a constant mass."""
        if self._masses.size == 1:
            duration = self._usable / float(flows[0])
            return Cruise(float(speeds[0]) * duration, duration, float(speeds[0]))
        burnt = self._masses[0] - self._masses
        duration = float(np.trapezoid(1.0 / flows, burnt))
        return Cruise(float(np.trapezoid(speeds / flows, burnt)), duration, float(speeds[0]))


class AircraftPerformanceAnalysis(BaseAnalysis[AircraftPerformanceResults]):
    """Steady flight performance of an aircraft with turbojets or electric propellers.

    Example:
        analysis = AircraftPerformanceAnalysis()
        analysis.setup(vehicle, altitude_m=300.0, cl_max=1.3)
        results = analysis.execute()
    """

    fidelity = FidelityLevel.LEVEL_0

    DEFAULT_ALTITUDE_M: ClassVar[float] = 0.0
    DEFAULT_ENERGY_RESERVE: ClassVar[float] = 0.2
    DEFAULT_SPEED_MARGIN: ClassVar[float] = 1.2

    def __init__(self, name: str = "aircraft_performance") -> None:
        super().__init__(name)
        self._aircraft: Aircraft | None = None
        self._mass = 0.0
        self._altitude = 0.0
        self._cruise_speed: float | None = None
        self._usable = 0.0
        self._assumptions: tuple[str, ...] = ()

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        altitude_m: float = DEFAULT_ALTITUDE_M,
        cruise_speed: float | None = None,
        cl_max: float | None = None,
        speed_margin: float = DEFAULT_SPEED_MARGIN,
        energy_reserve: float = DEFAULT_ENERGY_RESERVE,
        engines: str | None = None,
        oswald_efficiency: float | None = None,
        excrescence_fraction: float = DEFAULT_EXCRESCENCE_FRACTION,
        transition_reynolds: float = DEFAULT_TRANSITION_REYNOLDS,
        max_laminar_fraction: float = DEFAULT_MAX_LAMINAR_FRACTION,
        body_name: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Resolve the drag, the engines, the mass and the largest lift.

        Args:
            vehicle: Vehicle with a reference wing, a total mass and an engine.
            altitude_m: ISA altitude [m].
            cruise_speed: True airspeed of the cruise [m/s]. Defaults to that of the best range.
            cl_max: Largest lift coefficient of the aircraft. Defaults to an estimate for a
                plain wing without flaps.
            speed_margin: Lowest speed of climb, cruise and loiter, over the stall speed.
            energy_reserve: Share of the fuel or battery energy that is not used, 0 to 1.
            engines: Comma-separated engines to use. Defaults to all of them.
            oswald_efficiency: Oswald efficiency. Defaults to an estimate from the wing.
            excrescence_fraction: Interference, gaps and leaks, as a share of the parts' drag.
            transition_reynolds: Reynolds number at which the boundary layer turns turbulent.
            max_laminar_fraction: Largest laminar share of the length of a part, 0 to 1.
            body_name: Main body, if several are at the origin.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            ValueError: If the vehicle lacks a wing, an engine or a mass, or a setting is out
                of range.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        if cl_max is not None and cl_max <= 0.0:
            raise ValueError(f"cl_max must be positive, got {cl_max:g}")
        if speed_margin < 1.0:
            raise ValueError(f"speed_margin must be at least 1, got {speed_margin:g}")
        if not 0.0 <= energy_reserve < 1.0:
            raise ValueError(f"energy_reserve must be from 0 to below 1, got {energy_reserve:g}")
        mass = vehicle.total_mass
        if mass is None:
            raise ValueError("The performance needs the takeoff mass: set mass_properties.total_mass.")
        propulsion = propulsion_from_vehicle(vehicle, engines)
        drag, notes = drag_model_from_vehicle(
            vehicle,
            body_name=body_name,
            oswald_efficiency=oswald_efficiency,
            transition_reynolds=transition_reynolds,
            max_laminar_fraction=max_laminar_fraction,
            excrescence_fraction=excrescence_fraction,
        )
        assumptions = [*notes, *propulsion.assumptions]
        if cl_max is None:
            assert vehicle.reference_wing is not None
            sweep = math.radians(vehicle.reference_wing[1].mean_sweep)
            cl_max = 0.9 * TYPICAL_SECTION_CL_MAX * math.cos(sweep)
            assumptions.append(
                f"cl_max is a typical {cl_max:.2f} for a plain wing without flaps: the stall speed "
                "depends on it, so set it from a section polar or a test."
            )
        usable = (1.0 - energy_reserve) * propulsion.stored
        store = "battery" if propulsion.is_electric else "fuel tank"
        if usable <= 0.0:
            assumptions.append(f"The vehicle has no {store}: range and endurance are unknown.")
        elif not propulsion.is_electric and propulsion.stored >= mass:
            raise ValueError(
                f"The tanks hold {propulsion.stored:g} kg of fuel and the whole vehicle weighs {mass:g} kg."
            )
        else:
            assumptions.append(
                f"Range and endurance are for level flight in still air on {1.0 - energy_reserve:.0%} of the "
                f"{'energy' if propulsion.is_electric else 'fuel'}; climb and descent are not counted."
            )
        self._aircraft = Aircraft(drag, propulsion, cl_max, speed_margin)
        self._mass, self._altitude, self._cruise_speed = mass, altitude_m, cruise_speed
        self._usable, self._assumptions = usable, tuple(assumptions)
        self.logger.info(
            "Performance of '%s': %.3f kg, engines %s, cl_max %.2f",
            vehicle.name, mass, ", ".join(propulsion.names), cl_max,
        )

    def _compute(self, **kwargs: Any) -> AircraftPerformanceResults:
        """Sweep the speeds, find the ceilings and integrate the cruise."""
        assert self._aircraft is not None
        aircraft, mass, altitude = self._aircraft, self._mass, self._altitude
        air, notes = isa_atmosphere(altitude), list(self._assumptions)
        sweep = aircraft.fine_sweep(mass, air, _SPEEDS)
        limits = sweep.speed_limits
        if limits is None:
            closest = int(np.argmax(sweep.max_thrust - sweep.drag))
            raise ValueError(
                f"The engines cannot hold level flight at {altitude:g} m. They come closest at "
                f"{sweep.velocity[closest]:.3g} m/s, with {sweep.max_thrust[closest]:.3g} N of thrust "
                f"against {sweep.drag[closest]:.3g} N of drag."
            )
        slowest, fastest = limits
        if fastest >= 0.999 * MAX_MACH * air.speed_of_sound:
            notes.append(f"The highest speed is cut off at Mach {MAX_MACH:g}, where the drag model ends.")
        rate, climb_speed = aircraft.best_climb(sweep)
        absolute = aircraft.ceiling(mass, 0.0)
        if absolute >= MAX_ALTITUDE:
            notes.append(f"The ceiling search ends at {MAX_ALTITUDE:g} m.")

        cruise = CruiseModel(aircraft, sweep, air, self._usable)
        farthest = cruise.best(lambda speeds, flow: speeds / flow)
        longest = cruise.best(lambda _, flow: 1.0 / flow)
        ratio = mass * G0 / sweep.drag
        glide = int(np.argmax(ratio))
        speed = self._cruise_speed
        if speed is None:
            speed = farthest.speed if farthest is not None else float(sweep.velocity[glide])
        if not slowest <= speed <= fastest:
            raise ValueError(
                f"Level flight at {altitude:g} m is possible from {slowest:.3g} to {fastest:.3g} m/s, "
                f"not at {speed:.3g} m/s."
            )
        flown = cruise.at(speed) if self._usable > 0.0 else None
        if self._usable > 0.0 and flown is None:
            notes.append(f"The aircraft cannot hold {speed:.3g} m/s with a safe margin above the stall.")
        here = np.array([speed])
        drag = aircraft.level_drag(mass * G0, here, aircraft.polar(here, air), air)
        thrust = aircraft.propulsion.max_thrust(here, air)
        flow = float(aircraft.propulsion.consumption(np.minimum(drag, thrust), here, air)[0])
        electric = aircraft.propulsion.is_electric
        known = self._usable > 0.0
        return AircraftPerformanceResults(
            name=self.name,
            fidelity=self.fidelity,
            engines=aircraft.propulsion.names,
            altitude=altitude,
            mass=mass,
            wing_loading=mass * G0 / aircraft.drag.ref_area,
            cl_max=aircraft.cl_max,
            stall_speed=sweep.stall_speed,
            max_speed=fastest,
            max_mach=fastest / air.speed_of_sound,
            climb_rate=rate,
            climb_speed=climb_speed,
            climb_angle=math.degrees(math.asin(rate / climb_speed)),
            service_ceiling=aircraft.ceiling(mass, SERVICE_CLIMB_RATE),
            absolute_ceiling=absolute,
            max_lift_to_drag=float(ratio[glide]),
            glide_speed=float(sweep.velocity[glide]),
            cruise_speed=speed,
            cruise_lift_to_drag=mass * G0 / float(drag[0]),
            cruise_thrust=float(drag[0]),
            cruise_throttle=float(drag[0] / thrust[0]),
            cruise_fuel_flow=None if electric else flow,
            cruise_power=flow if electric else None,
            cruise_range=None if flown is None else flown.distance,
            cruise_endurance=None if flown is None else flown.duration,
            best_range=farthest.distance if known and farthest else None,
            best_range_speed=farthest.speed if known and farthest else None,
            best_endurance=longest.duration if known and longest else None,
            best_endurance_speed=longest.speed if known and longest else None,
            usable_fuel=None if electric else self._usable,
            usable_energy=self._usable if electric else None,
            speeds=_speed_points(aircraft, sweep, air),
            envelope=aircraft.envelope(mass, absolute),
            assumptions=tuple(notes),
        )

    def validate_results(self, results: AircraftPerformanceResults) -> bool:
        """Check finite numbers and speeds and ceilings in their order.

        Args:
            results: Results produced by :meth:`execute`.

        Returns:
            True if all checks pass.
        """
        return (
            all(math.isfinite(value) for value in results.scalars().values())
            and 0.0 < results.stall_speed <= results.cruise_speed <= results.max_speed
            and results.service_ceiling <= results.absolute_ceiling
            and len(results.speeds) > 0
        )


def _speed_points(
    aircraft: Aircraft, sweep: SpeedSweep, air: AtmosphereState
) -> tuple[SpeedPoint, ...]:
    """Rows of the speed sweep."""
    flow = aircraft.propulsion.consumption(
        np.minimum(sweep.drag, sweep.max_thrust), sweep.velocity, air
    )
    electric = aircraft.propulsion.is_electric
    return tuple(
        SpeedPoint(
            velocity=float(speed),
            drag=float(drag),
            max_thrust=float(thrust),
            climb_rate=float(rate),
            fuel_flow=float(used) if drag <= thrust and not electric else None,
            battery_power=float(used) if drag <= thrust and electric else None,
        )
        for speed, drag, thrust, rate, used in zip(
            sweep.velocity, sweep.drag, sweep.max_thrust, sweep.climb_rate, flow, strict=True
        )
    )


def format_speeds_csv(results: AircraftPerformanceResults) -> str:
    """CSV text of the speed sweep."""
    lines = ["velocity_m_s,drag_n,max_thrust_n,climb_rate_m_s,fuel_flow_kg_s,battery_power_w"]
    for point in results.speeds:
        used = ["" if v is None else f"{v:.6g}" for v in (point.fuel_flow, point.battery_power)]
        lines.append(
            f"{point.velocity:.6g},{point.drag:.6g},{point.max_thrust:.6g},{point.climb_rate:.6g},"
            + ",".join(used)
        )
    return "\n".join(lines) + "\n"


def format_envelope_csv(results: AircraftPerformanceResults) -> str:
    """CSV text of the flight envelope."""
    lines = ["altitude_m,stall_speed_m_s,min_speed_m_s,max_speed_m_s,climb_rate_m_s,climb_speed_m_s"]
    for point in results.envelope:
        lines.append(
            f"{point.altitude:.6g},{point.stall_speed:.6g},{point.min_speed:.6g},"
            f"{point.max_speed:.6g},{point.climb_rate:.6g},{point.climb_speed:.6g}"
        )
    return "\n".join(lines) + "\n"


def plot_speeds(results: AircraftPerformanceResults) -> Figure:
    """Thrust and drag, climb rate, and consumption over the airspeed."""
    import matplotlib.pyplot as plt

    speed = [point.velocity for point in results.speeds]
    fig, (ax, ax_climb, ax_use) = plt.subplots(1, 3, figsize=(12.0, 3.9))
    ax.plot(speed, [point.drag for point in results.speeds], color="#b5472f", lw=1.8, label="drag")
    ax.plot(
        speed, [point.max_thrust for point in results.speeds], color="#3b6ea5", lw=1.8,
        label="largest thrust",
    )
    ax.plot(results.cruise_speed, results.cruise_thrust, "ko", ms=5, label="cruise")
    ax.set_ylabel("Force [N]")
    ax.set_ylim(bottom=0.0)
    ax.legend(fontsize=8, frameon=False)
    ax_climb.plot(speed, [point.climb_rate for point in results.speeds], color="#3b6ea5", lw=1.8)
    ax_climb.plot(results.climb_speed, results.climb_rate, "ko", ms=5)
    ax_climb.set_ylim(bottom=min(0.0, -0.05 * results.climb_rate))
    ax_climb.set_ylabel("Climb rate [m/s]")
    electric = results.cruise_power is not None
    flown = [p for p in results.speeds if (p.battery_power if electric else p.fuel_flow) is not None]
    use = [p.battery_power if electric else 1.0e3 * (p.fuel_flow or 0.0) for p in flown]
    ax_use.plot([point.velocity for point in flown], use, color="#3b6ea5", lw=1.8)
    cruise = results.cruise_power if electric else 1.0e3 * (results.cruise_fuel_flow or 0.0)
    ax_use.plot(results.cruise_speed, cruise, "ko", ms=5)
    ax_use.set_ylabel("Battery power [W]" if electric else "Fuel flow [g/s]")
    ax_use.set_ylim(bottom=0.0)
    for axes in (ax, ax_climb, ax_use):
        axes.set_xlabel("True airspeed [m/s]")
        axes.grid(True, alpha=0.3)
    fig.suptitle(f"{results.mass:.4g} kg at {results.altitude:g} m", fontsize=11)
    fig.tight_layout()
    return fig


def plot_envelope(results: AircraftPerformanceResults) -> Figure:
    """Speed limits and best climb rate over the altitude."""
    import matplotlib.pyplot as plt

    altitude = [point.altitude for point in results.envelope]
    fig, (ax, ax_climb) = plt.subplots(1, 2, figsize=(9.0, 4.2), sharey=True)
    low = [point.min_speed for point in results.envelope]
    high = [point.max_speed for point in results.envelope]
    ax.fill_betweenx(altitude, low, high, color="#3b6ea5", alpha=0.12, lw=0)
    ax.plot(low, altitude, color="#b5472f", lw=1.8, label="lowest speed")
    ax.plot(high, altitude, color="#3b6ea5", lw=1.8, label="highest speed")
    ax.plot(
        [point.climb_speed for point in results.envelope], altitude, color="0.35", lw=1.2, ls="--",
        label="best climb",
    )
    ax.plot(results.cruise_speed, results.altitude, "ko", ms=5, label="cruise")
    ax.set_xlabel("True airspeed [m/s]")
    ax.set_ylabel("Altitude [m]")
    ax.set_ylim(bottom=0.0)
    ax.legend(fontsize=8, frameon=False)
    ax_climb.plot([point.climb_rate for point in results.envelope], altitude, color="#3b6ea5", lw=1.8)
    ax_climb.axhline(results.service_ceiling, color="0.35", lw=1.0, ls=":")
    ax_climb.annotate(
        f"service ceiling {results.service_ceiling:.0f} m", (0.98, results.service_ceiling),
        xycoords=("axes fraction", "data"), xytext=(0, -4), textcoords="offset points",
        ha="right", va="top", fontsize=8,
    )
    ax_climb.set_xlabel("Best climb rate [m/s]")
    ax_climb.set_xlim(left=0.0)
    for axes in (ax, ax_climb):
        axes.grid(True, alpha=0.3)
    fig.suptitle(f"Flight envelope at {results.mass:.4g} kg", fontsize=11)
    fig.tight_layout()
    return fig
