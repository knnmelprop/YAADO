"""From performance requirements to a twisted wing.

The constraint analysis gives the wing loading, which with the mass and the aspect ratio
gives the planform. The cruise, climb and turn requirements then give the lift coefficients
the twist is optimised for. The span efficiency that comes out is compared with the Oswald
efficiency the constraint analysis assumed, which closes the loop.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, ClassVar

from YAADO_Core.ComponentStore import Wings
from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.constants import G0, RHO0_ISA
from YAADO_Core.Foundation.units import (
    Degrees,
    Dimensionless,
    Meters,
    Pascals,
    SquareMeters,
)
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.methods.constraint_analysis.analysis import (
    ConstraintAnalysis,
    ConstraintResults,
    Requirements,
)
from YAADO_Core.modules.wind_tunnel.methods.twist_optimization.analysis import (
    TwistOptimization,
    TwistResults,
)

#: Planform of a vehicle that has no wing yet.
DEFAULT_TAPER = 0.6
DEFAULT_SWEEP: Degrees = 0.0
DEFAULT_AIRFOIL = "NACA2412"

#: Share of cruise, climb and turn in the twist objective.
DEFAULT_WEIGHTS = (0.6, 0.2, 0.2)


@dataclass(frozen=True)
class Planform:
    """Trapezoidal wing that carries the design wing loading.

    Attributes:
        area: Reference area.
        span: Tip to tip.
        root_chord: Chord on the centreline.
        tip_chord: Chord at the tip.
        aspect_ratio: span^2 / area.
        taper_ratio: Tip chord over root chord.
        sweep: Quarter-chord sweep.
        airfoil: Root airfoil.
    """

    area: SquareMeters
    span: Meters
    root_chord: Meters
    tip_chord: Meters
    aspect_ratio: Dimensionless
    taper_ratio: Dimensionless
    sweep: Degrees
    airfoil: str


@dataclass(frozen=True)
class WingDesignResults(BaseAnalysisResults):
    """One pass from requirements to a twisted wing.

    Attributes:
        verdict: One line with the planform, the tip twist and what is not met.
        wing_loading: Design wing loading.
        wing_area: Reference area of the sized wing.
        span: Span of the sized wing.
        root_chord: Root chord.
        cl_cruise: Lift coefficient in cruise.
        cl_climb: Lift coefficient in the climb.
        cl_turn: Lift coefficient in the sustained turn.
        twist_tip: Optimum tip twist, nose up positive.
        span_efficiency: Weighted inviscid span efficiency of the twisted wing.
        assumed_oswald: Oswald efficiency of the constraint analysis.
        planform: The sized wing.
        constraint: Constraint analysis of the sized wing.
        twist: Twist optimisation of the sized wing.
        assumptions: What limits the numbers.
    """

    verdict: str
    wing_loading: Pascals
    wing_area: SquareMeters
    span: Meters
    root_chord: Meters
    cl_cruise: Dimensionless
    cl_climb: Dimensionless
    cl_turn: Dimensionless
    twist_tip: Degrees
    span_efficiency: Dimensionless
    assumed_oswald: Dimensionless
    planform: Planform
    constraint: ConstraintResults
    twist: TwistResults
    assumptions: tuple[str, ...]
    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("verdict", "wing_area")


def mission_lift_coefficients(req: Requirements, wing_loading: Pascals) -> tuple[float, ...]:
    """CL in cruise, climb and turn at one wing loading."""
    rho = isa_atmosphere(req.cruise_altitude).density
    cos_climb = math.sqrt(1.0 - (req.climb_rate / req.climb_speed) ** 2)
    return (
        wing_loading / (0.5 * rho * req.cruise_speed**2),
        wing_loading * cos_climb / (0.5 * RHO0_ISA * req.climb_speed**2),
        req.turn_load_factor * wing_loading / (0.5 * rho * req.turn_speed**2),
    )


def sized_vehicle(vehicle: BaseVehicleConfig, planform: Planform) -> BaseVehicleConfig:
    """Copy of the vehicle with its wing replaced by the sized one.

    Args:
        vehicle: Vehicle the sizing started from.
        planform: The sized wing.

    Returns:
        A validated copy; the old wing keeps its name, mass and position.
    """
    wings = vehicle.get_components_by_type((Wings,))
    name, old = next(iter(wings.items()), ("wing", None))
    data = vehicle.model_dump(mode="json", exclude_none=True)
    surfaces = data.setdefault("aero_surfaces", {})
    wing = dict(surfaces.get(name, {"type": "wing", "dihedral": 0.0}))
    wing.update(
        aspect_ratio=planform.aspect_ratio,
        span=planform.span,
        taper_ratio=planform.taper_ratio,
        sweep=planform.sweep,
        airfoil_root=planform.airfoil,
    )
    if old is None or planform.airfoil != old.airfoil_root:
        wing["airfoil_tip"] = planform.airfoil
    surfaces[name] = wing
    return BaseVehicleConfig.model_validate(data)


class WingDesignLoop(BaseAnalysis[WingDesignResults]):
    """Constraint analysis, wing sizing and multi-point twist of a subsonic jet aircraft."""

    fidelity = FidelityLevel.LEVEL_1

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        wing_loading: float | None = None,
        aspect_ratio: float | None = None,
        taper_ratio: float | None = None,
        sweep: float | None = None,
        airfoil: str | None = None,
        weights: tuple[float, ...] = DEFAULT_WEIGHTS,
        static_margin: float | None = None,
        profile_drag: bool = False,
        **requirements: Any,
    ) -> None:
        if len(weights) != 3:
            raise ValueError("Give three weights: cruise, climb and turn.")
        wing = next(iter(vehicle.get_components_by_type((Wings,)).values()), None)
        aspect_ratio = aspect_ratio or (wing.aspect_ratio if wing else None)
        if aspect_ratio is None:
            raise ValueError("The vehicle has no wing: enter the aspect ratio.")
        self._vehicle = vehicle
        self._aspect_ratio = float(aspect_ratio)
        self._taper = (
            taper_ratio if taper_ratio is not None else wing.taper_ratio if wing else DEFAULT_TAPER
        )
        self._sweep = sweep if sweep is not None else wing.sweep if wing else DEFAULT_SWEEP
        self._airfoil = airfoil or (wing.airfoil_root if wing else DEFAULT_AIRFOIL)
        self._design_loading = wing_loading
        self._weights = tuple(weights)
        self._static_margin = static_margin
        self._profile_drag = profile_drag
        self._requirements_input = requirements

    def _constraint(self, wing_area: float) -> ConstraintResults:
        analysis = ConstraintAnalysis("constraint_analysis")
        analysis.setup(
            self._vehicle,
            enable_logging=False,
            cancel_token=self.cancel_token,
            wing_area=wing_area,
            aspect_ratio=self._aspect_ratio,
            **self._requirements_input,
        )
        return analysis.execute()

    def _compute(self) -> WingDesignResults:
        # The curves do not depend on the area: any area gives the best wing loading.
        first = self._constraint(1.0)
        loading = self._design_loading or first.best_wing_loading
        area = first.mass * G0 / loading
        constraint = self._constraint(area)
        span = math.sqrt(self._aspect_ratio * area)
        root = 2.0 * area / (span * (1.0 + self._taper))
        planform = Planform(
            area=area,
            span=span,
            root_chord=root,
            tip_chord=root * self._taper,
            aspect_ratio=self._aspect_ratio,
            taper_ratio=self._taper,
            sweep=self._sweep,
            airfoil=self._airfoil,
        )
        req = constraint.requirements
        cl = mission_lift_coefficients(req, loading)
        air = isa_atmosphere(req.cruise_altitude)
        optimisation = TwistOptimization("wing_twist")
        try:
            optimisation.setup(
                sized_vehicle(self._vehicle, planform),
                enable_logging=False,
                cancel_token=self.cancel_token,
                cl_points=cl,
                weights=self._weights,
                mach=req.cruise_speed / air.speed_of_sound,
                static_margin=self._static_margin,
                profile_drag=self._profile_drag,
                altitude=req.cruise_altitude,
            )
        except ValueError as exc:
            raise ValueError(
                f"{exc} The lift coefficients are cruise {cl[0]:.2f}, climb {cl[1]:.2f} and "
                f"turn {cl[2]:.2f}: change that requirement or the wing loading."
            ) from exc
        twist = optimisation.execute()

        notes = []
        if not constraint.feasible:
            notes.append(f"Requirements {constraint.verdict}: the wing is sized anyway.")
        if max(cl) > req.cl_max:
            notes.append(
                f"CL {max(cl):.2f} is above the landing CL_max of {req.cl_max:g}: that point "
                "cannot be flown."
            )
        if req.oswald_efficiency > twist.span_efficiency:
            notes.append(
                f"The twisted wing has e = {twist.span_efficiency:.2f} inviscid, below the "
                f"Oswald efficiency of {req.oswald_efficiency:g} assumed: run again with a "
                "lower one."
            )
        notes.extend(twist.assumptions)

        verdict = (
            f"Wing {area:.2f} m^2, span {span:.2f} m, tip twist {twist.twist_tip:+.1f} deg"
        )
        if not constraint.feasible:
            verdict += f"; requirements {constraint.verdict}"
        return WingDesignResults(
            name=self.name,
            fidelity=self.fidelity,
            verdict=verdict,
            wing_loading=loading,
            wing_area=area,
            span=span,
            root_chord=root,
            cl_cruise=cl[0],
            cl_climb=cl[1],
            cl_turn=cl[2],
            twist_tip=twist.twist_tip,
            span_efficiency=twist.span_efficiency,
            assumed_oswald=req.oswald_efficiency,
            planform=planform,
            constraint=constraint,
            twist=twist,
            assumptions=tuple(notes),
        )
