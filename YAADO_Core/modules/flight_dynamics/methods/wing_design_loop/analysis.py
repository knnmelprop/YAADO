"""From performance requirements to a twisted wing.

The constraint analysis gives the wing loading, which with the mass and the aspect ratio
gives the planform. The airframe mass follows the wing, so mass and area are repeated until
they agree. The cruise, climb and turn requirements then give the lift coefficients
the twist is optimised for. The span efficiency that comes out is compared with the Oswald
efficiency the constraint analysis assumed, which closes the loop.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, ClassVar

from matplotlib.figure import Figure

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
    Kilograms,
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
from YAADO_Core.modules.flight_dynamics.methods.wing_design_loop.mass import (
    AREA_RANGE,
    ASPECT_RANGE,
    MassPass,
    airframe_mass,
    converge_mass,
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
        mass: Take-off mass the wing carries.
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
    mass: Kilograms


@dataclass(frozen=True)
class WingDesignResults(BaseAnalysisResults):
    """One pass from requirements to a twisted wing.

    Attributes:
        verdict: One line with the planform, the tip twist and what is not met.
        wing_loading: Design wing loading.
        mass: Converged take-off mass.
        airframe_mass: Airframe mass of the sized wing; None without mass iteration.
        mass_trace: Take-off mass of every pass, as text.
        mass_passes: Every pass of the mass iteration.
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
    mass: Kilograms
    airframe_mass: Kilograms | None
    mass_trace: str
    mass_passes: tuple[MassPass, ...]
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
    if data.get("mass_properties", {}).get("total_mass") is not None:
        data["mass_properties"]["total_mass"] = planform.mass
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


def plot_mass_passes(passes: tuple[MassPass, ...]) -> Figure:
    """Take-off and airframe mass at every pass."""
    figure = Figure(figsize=(8.0, 4.5), layout="constrained")
    axes = figure.subplots()
    number = range(1, len(passes) + 1)
    axes.plot(number, [p.mass for p in passes], "o-", linewidth=2.0, label="take-off")
    axes.plot(number, [p.airframe_mass for p in passes], "s--", linewidth=2.0, label="airframe")
    axes.set_xlabel("Pass")
    axes.set_ylabel("Mass [kg]")
    axes.set_ylim(bottom=0.0)
    axes.set_title("Mass and wing area iteration")
    axes.grid(alpha=0.3)
    axes.legend()
    return figure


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
        iterate_mass: bool = True,
        airframe_factor: float = 1.0,
        mass: float | None = None,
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
        start = mass if mass is not None else vehicle.total_mass
        if start is None:
            raise ValueError("Not in the vehicle file, enter: mass.")
        self._mass: Kilograms = float(start)
        self._iterate = iterate_mass
        self._factor = airframe_factor
        # With a wing, the mass includes its airframe; without one, the airframe is added.
        self._reference_airframe: Kilograms = (
            airframe_mass(wing.span**2 / wing.aspect_ratio, wing.aspect_ratio, airframe_factor)
            if wing
            else 0.0
        )
        self._has_wing = wing is not None

    def _constraint(self, wing_area: float, mass: Kilograms) -> ConstraintResults:
        analysis = ConstraintAnalysis("constraint_analysis")
        analysis.setup(
            self._vehicle,
            enable_logging=False,
            cancel_token=self.cancel_token,
            mass=mass,
            wing_area=wing_area,
            aspect_ratio=self._aspect_ratio,
            **self._requirements_input,
        )
        return analysis.execute()

    def _compute(self) -> WingDesignResults:
        # The curves do not depend on the area: any area gives the best wing loading.
        first = self._constraint(1.0, self._mass)
        loading = self._design_loading or first.best_wing_loading
        passes: tuple[MassPass, ...] = ()
        total, structure = self._mass, None
        if self._iterate:
            passes = converge_mass(
                self._mass - self._reference_airframe,
                loading,
                self._aspect_ratio,
                self._factor,
            )
            total, structure = passes[-1].mass, passes[-1].airframe_mass
        area = total * G0 / loading
        constraint = self._constraint(area, total)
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
            mass=total,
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
        if structure is None:
            notes.append("The mass is held: the airframe does not follow the wing.")
        else:
            basis = (
                "the entered mass includes the airframe of the present wing"
                if self._has_wing
                else "the vehicle has no wing, so the airframe is added to the entered mass"
            )
            notes.append(
                f"Airframe {structure:.2f} kg from Noth's sailplane fit (wing, fuselage and "
                f"tail, factor {self._factor:g}); {basis}. A powered UAV is often heavier."
            )
            if not (
                AREA_RANGE[0] <= area <= AREA_RANGE[1]
                and ASPECT_RANGE[0] <= self._aspect_ratio <= ASPECT_RANGE[1]
            ):
                notes.append(
                    f"Area {area:.2f} m^2 or aspect ratio {self._aspect_ratio:g} is outside "
                    "the data of the airframe mass fit."
                )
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
            f"Mass {total:.1f} kg, wing {area:.2f} m^2, span {span:.2f} m, tip twist "
            f"{twist.twist_tip:+.1f} deg"
        )
        trace = " -> ".join(f"{p.mass:.2f}" for p in passes) + " kg" if passes else "held"
        if not constraint.feasible:
            verdict += f"; requirements {constraint.verdict}"
        return WingDesignResults(
            name=self.name,
            fidelity=self.fidelity,
            verdict=verdict,
            wing_loading=loading,
            mass=total,
            airframe_mass=structure,
            mass_trace=trace,
            mass_passes=passes,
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
