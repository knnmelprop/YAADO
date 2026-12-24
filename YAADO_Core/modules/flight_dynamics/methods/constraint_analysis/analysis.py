"""Constraint analysis of a subsonic jet aircraft in the (W/S, T/W) plane.

Every requirement is a lower bound on the sea-level static thrust-to-weight ratio as a
function of wing loading; the stall speed is an upper bound on wing loading. The model and
its sources are described in the README of this folder.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

import numpy as np
from matplotlib.figure import Figure
from scipy.optimize import brentq

from YAADO_Core.ComponentStore import TurbojetEngine, Wings
from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.constants import G0, RHO0_ISA
from YAADO_Core.Foundation.units import (
    Dimensionless,
    Kilograms,
    Meters,
    MetersPerSecond,
    Newtons,
    Pascals,
    SquareMeters,
)
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

#: Lift-off speed over stall speed in the take-off configuration.
LIFT_OFF_SPEED_RATIO = 1.1

#: Wing loading grid of the diagram and the optimum, as fractions of the stall limit.
GRID_START_FRACTION = 0.01
GRID_END_FRACTION = 1.3
GRID_POINTS = 600


@dataclass(frozen=True)
class Requirements:
    """Performance requirements and aerodynamic data of the constraint curves.

    Attributes:
        cd0: Zero-lift drag coefficient in cruise, climb and turn.
        oswald_efficiency: Oswald span efficiency.
        aspect_ratio: Wing aspect ratio.
        cl_max: Maximum lift coefficient in the landing configuration.
        cl_max_takeoff: Maximum lift coefficient in the take-off configuration.
        cruise_speed: True airspeed in level cruise.
        cruise_altitude: Cruise altitude.
        climb_rate: Required rate of climb at sea level.
        climb_speed: True airspeed in the climb.
        turn_load_factor: Load factor of the sustained level turn.
        turn_speed: True airspeed in the turn, at the cruise altitude.
        stall_speed: Highest acceptable stall speed at sea level.
        takeoff_distance: Longest acceptable ground run at sea level.
        rolling_friction: Ground friction coefficient.
        cd_takeoff: Drag coefficient on the ground run.
        cl_takeoff: Lift coefficient on the ground run.
        thrust_lapse_exponent: n in T/T_sl = (rho/rho_sl)^n.
    """

    cd0: Dimensionless
    oswald_efficiency: Dimensionless
    aspect_ratio: Dimensionless
    cl_max: Dimensionless
    cl_max_takeoff: Dimensionless
    cruise_speed: MetersPerSecond
    cruise_altitude: Meters
    climb_rate: MetersPerSecond
    climb_speed: MetersPerSecond
    turn_load_factor: Dimensionless
    turn_speed: MetersPerSecond
    stall_speed: MetersPerSecond
    takeoff_distance: Meters
    rolling_friction: Dimensionless
    cd_takeoff: Dimensionless
    cl_takeoff: Dimensionless
    thrust_lapse_exponent: Dimensionless

    @property
    def stall_wing_loading(self) -> Pascals:
        """Highest wing loading that still meets the stall speed."""
        return 0.5 * RHO0_ISA * self.stall_speed**2 * self.cl_max

    def thrust_to_weight(self, wing_loading: np.ndarray) -> dict[str, np.ndarray]:
        """Required sea-level static T/W of every thrust constraint.

        Args:
            wing_loading: Wing loading values [Pa].

        Returns:
            Curve name (cruise, climb, turn, takeoff) to required T/W.
        """
        k = 1.0 / (np.pi * self.oswald_efficiency * self.aspect_ratio)
        rho_cruise = isa_atmosphere(self.cruise_altitude).density
        lapse = (rho_cruise / RHO0_ISA) ** self.thrust_lapse_exponent
        q_cruise = 0.5 * rho_cruise * self.cruise_speed**2
        q_climb = 0.5 * RHO0_ISA * self.climb_speed**2
        q_turn = 0.5 * rho_cruise * self.turn_speed**2

        cruise = q_cruise * self.cd0 / wing_loading + k * wing_loading / q_cruise
        # Steady climb: lift is W cos(gamma), so induced drag scales with cos^2(gamma).
        sin_climb = self.climb_rate / self.climb_speed
        climb = (
            sin_climb
            + q_climb * self.cd0 / wing_loading
            + k * (1.0 - sin_climb**2) * wing_loading / q_climb
        )
        turn = (
            q_turn * self.cd0 / wing_loading
            + k * self.turn_load_factor**2 * wing_loading / q_turn
        )

        v_lift_off_sq = (
            LIFT_OFF_SPEED_RATIO**2 * 2.0 * wing_loading / (RHO0_ISA * self.cl_max_takeoff)
        )
        # Aerodynamic forces on the ground run are taken at V_lof / sqrt(2).
        q_roll = 0.25 * RHO0_ISA * v_lift_off_sq
        takeoff = (
            v_lift_off_sq / (2.0 * G0 * self.takeoff_distance)
            + q_roll * self.cd_takeoff / wing_loading
            + self.rolling_friction * (1.0 - q_roll * self.cl_takeoff / wing_loading)
        )
        return {"cruise": cruise / lapse, "climb": climb, "turn": turn / lapse, "takeoff": takeoff}

    def envelope(self, wing_loading: float) -> float:
        """T/W that meets all thrust constraints at one wing loading."""
        curves = self.thrust_to_weight(np.asarray([wing_loading]))
        return float(max(curve[0] for curve in curves.values()))


@dataclass(frozen=True)
class ConstraintMargin:
    """One requirement checked at the design point.

    Attributes:
        name: cruise, climb, turn, takeoff or stall.
        required: Required T/W, or the highest wing loading [Pa] for the stall.
        available: T/W of the aircraft, or its wing loading [Pa] for the stall.
        met: Whether the requirement is met.
    """

    name: str
    required: float
    available: float
    met: bool


@dataclass(frozen=True)
class ConstraintResults(BaseAnalysisResults):
    """Verdict of the constraint analysis at the design point.

    Attributes:
        verdict: One line saying whether the requirements are met and what limits.
        binding_constraint: The requirement with the least margin, or the one violated most.
        feasible: All requirements are met. An unmet one is a result, not an error.
        wing_loading: Wing loading of the aircraft.
        max_wing_loading: Limit set by the stall speed.
        best_wing_loading: Wing loading that needs the least thrust within the stall limit.
        thrust_to_weight: Sea-level static T/W of the aircraft.
        required_thrust_to_weight: T/W that meets all thrust constraints at this wing loading.
        thrust: Sea-level static thrust of the aircraft.
        required_thrust: Sea-level static thrust that meets all thrust constraints.
        mass: Take-off mass used.
        max_mass: Heaviest take-off mass that meets all requirements with this wing and
            thrust. None if no mass does.
        wing_area: Wing area used.
        best_wing_area: Wing area that gives the best wing loading at this mass.
        margins: Every requirement at the design point.
        requirements: Input of the curves.
        assumptions: Inputs still at their starting values.
    """

    verdict: str
    binding_constraint: str
    feasible: bool
    wing_loading: Pascals
    max_wing_loading: Pascals
    best_wing_loading: Pascals
    thrust_to_weight: Dimensionless
    required_thrust_to_weight: Dimensionless
    thrust: Newtons
    required_thrust: Newtons
    mass: Kilograms
    max_mass: Kilograms | None
    wing_area: SquareMeters
    best_wing_area: SquareMeters
    margins: tuple[ConstraintMargin, ...]
    requirements: Requirements
    assumptions: tuple[str, ...]
    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("verdict", "binding_constraint")


class ConstraintAnalysis(BaseAnalysis[ConstraintResults]):
    """Which requirement sizes the thrust and the wing of a subsonic jet aircraft.

    Mass, thrust, wing area and aspect ratio come from the vehicle when left blank.
    """

    fidelity = FidelityLevel.LEVEL_0

    #: Starting values for a small jet UAV; replace them with those of the design.
    DEFAULTS: ClassVar[dict[str, float]] = {
        "cd0": 0.03,
        "oswald_efficiency": 0.8,
        "cl_max": 1.4,
        "cl_max_takeoff": 1.6,
        "cruise_speed": 50.0,
        "cruise_altitude": 1000.0,
        "climb_rate": 5.0,
        "climb_speed": 35.0,
        "turn_load_factor": 2.0,
        "turn_speed": 45.0,
        "stall_speed": 20.0,
        "takeoff_distance": 100.0,
        "rolling_friction": 0.04,
        "cd_takeoff": 0.05,
        "cl_takeoff": 0.6,
        "thrust_lapse_exponent": 1.0,
    }

    def _setup(self, vehicle: BaseVehicleConfig, **kwargs: Any) -> None:
        entered = {key: value for key, value in kwargs.items() if value is not None}
        wings = vehicle.get_components_by_type((Wings,))
        wing = next(iter(wings.values()), None)
        engines = vehicle.get_components_by_type((TurbojetEngine,))

        mass = entered.get("mass", vehicle.total_mass)
        thrust = entered.get("thrust", sum(e.thrust for e in engines.values()) or None)
        aspect_ratio = entered.get("aspect_ratio", wing.aspect_ratio if wing else None)
        wing_area = entered.get("wing_area", wing.span**2 / wing.aspect_ratio if wing else None)
        missing = [
            label
            for label, value in (
                ("mass", mass),
                ("thrust", thrust),
                ("wing_area", wing_area),
                ("aspect_ratio", aspect_ratio),
            )
            if value is None
        ]
        if missing:
            raise ValueError(f"Not in the vehicle file, enter: {', '.join(missing)}.")

        self._mass: Kilograms = float(mass)  # type: ignore[arg-type]
        self._thrust: Newtons = float(thrust)  # type: ignore[arg-type]
        self._wing_area: SquareMeters = float(wing_area)  # type: ignore[arg-type]
        values = {key: entered.get(key, default) for key, default in self.DEFAULTS.items()}
        if values["climb_rate"] >= values["climb_speed"]:
            raise ValueError("The climb rate must be below the climb speed.")
        self._requirements = Requirements(
            aspect_ratio=float(aspect_ratio),  # type: ignore[arg-type]
            **values,
        )
        self._assumptions = tuple(
            f"{key} = {value:g}" for key, value in values.items() if value == self.DEFAULTS[key]
        )

    def _compute(self) -> ConstraintResults:
        req = self._requirements
        weight = self._mass * G0
        loading = weight / self._wing_area
        available = self._thrust / weight
        stall_limit = req.stall_wing_loading

        curves = req.thrust_to_weight(np.asarray([loading]))
        margins = [
            ConstraintMargin(name, float(c[0]), available, bool(available >= c[0]))
            for name, c in curves.items()
        ]
        margins.append(ConstraintMargin("stall", stall_limit, loading, loading <= stall_limit))

        # Relative margins make the thrust constraints and the stall limit comparable.
        def relative(margin: ConstraintMargin) -> float:
            if margin.name == "stall":
                return 1.0 - margin.available / margin.required
            return 1.0 - margin.required / margin.available

        binding = min(margins, key=relative)
        required = req.envelope(loading)
        unmet = [m.name for m in margins if not m.met]
        if unmet:
            verdict = f"NOT MET: {', '.join(unmet)}"
        else:
            verdict = f"All requirements met; {binding.name} is closest to its limit"

        grid = np.linspace(GRID_START_FRACTION * stall_limit, stall_limit, GRID_POINTS)
        envelope = np.max(np.stack(list(req.thrust_to_weight(grid).values())), axis=0)
        best_loading = float(grid[int(np.argmin(envelope))])

        return ConstraintResults(
            name=self.name,
            fidelity=self.fidelity,
            verdict=verdict,
            binding_constraint=binding.name,
            feasible=not unmet,
            wing_loading=loading,
            max_wing_loading=stall_limit,
            best_wing_loading=best_loading,
            thrust_to_weight=available,
            required_thrust_to_weight=required,
            thrust=self._thrust,
            required_thrust=required * weight,
            mass=self._mass,
            max_mass=_max_mass(req, self._thrust, self._wing_area),
            wing_area=self._wing_area,
            best_wing_area=weight / best_loading,
            margins=tuple(margins),
            requirements=req,
            assumptions=self._assumptions,
        )


def _max_mass(req: Requirements, thrust: Newtons, wing_area: SquareMeters) -> Kilograms | None:
    """Heaviest mass that meets the stall speed and needs no more than ``thrust``.

    The required thrust grows with weight at a fixed wing, so there is one crossing.
    """

    def excess(weight: float) -> float:
        return req.envelope(weight / wing_area) * weight - thrust

    stall_weight = req.stall_wing_loading * wing_area
    if excess(stall_weight) <= 0.0:
        return stall_weight / G0
    lowest = 1e-6 * stall_weight
    if excess(lowest) > 0.0:
        return None
    return float(brentq(excess, lowest, stall_weight)) / G0


def plot_constraints(results: ConstraintResults) -> Figure:
    """Constraint diagram with the feasible region and the design point.

    Args:
        results: Results of the analysis.

    Returns:
        The figure.
    """
    req = results.requirements
    limit = results.max_wing_loading
    end = max(GRID_END_FRACTION * limit, 1.15 * results.wing_loading)
    grid = np.linspace(GRID_START_FRACTION * limit, end, GRID_POINTS)
    curves = req.thrust_to_weight(grid)
    envelope = np.max(np.stack(list(curves.values())), axis=0)

    # The y axis follows the design point and the useful part of the envelope.
    top = 1.8 * max(results.thrust_to_weight, results.required_thrust_to_weight)

    figure = Figure(figsize=(9.0, 6.0), layout="constrained")
    axes = figure.subplots()
    styles = {"cruise": "-", "climb": "--", "turn": "-.", "takeoff": ":"}
    for name, curve in curves.items():
        axes.plot(grid, curve, styles[name], linewidth=2.0, label=name)
    axes.axvline(limit, color="black", linewidth=2.0, label="stall (max W/S)")
    axes.fill_between(
        grid,
        envelope,
        top,
        where=(grid <= limit) & (envelope < top),
        color="tab:green",
        alpha=0.15,
        label="meets all",
    )
    axes.plot(
        results.wing_loading,
        results.thrust_to_weight,
        "o" if results.feasible else "X",
        markersize=12,
        color="tab:green" if results.feasible else "tab:red",
        label="design point",
    )
    axes.set_xlim(0.0, end)
    axes.set_ylim(0.0, top)
    axes.set_xlabel("Wing loading W/S [Pa]")
    axes.set_ylabel("Sea-level static thrust-to-weight T/W [-]")
    axes.set_title(results.verdict)
    axes.grid(alpha=0.3)
    figure.legend(loc="outside right upper")
    return figure
