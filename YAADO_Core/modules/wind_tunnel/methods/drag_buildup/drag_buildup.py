"""Subsonic drag of an aircraft from the friction and shape of its parts.

Every part is a flat plate with its exposed surface and a form factor. Flat bases, a change of
diameter behind a nose, a rising tail, parts in the airflow and a share for interference and gaps
are added, and the induced drag follows from the reference wing. The result is the parabolic polar
C_D = C_D0 + K C_L^2.

References:
    Hoerner, S.F., "Fluid-Dynamic Drag", 1965 (form factors and base drag).
    Schlichting, H., "Boundary-Layer Theory" (flat plate friction).
    Raymer, D., "Aircraft Design: A Conceptual Approach" (rising tails, equation 12.36).
    Niskanen, S., "OpenRocket Technical Documentation", 2013 (transitions of a body).
    Nita, M., and Scholz, D., "Estimating the Oswald Factor from Basic Aircraft Geometrical
    Parameters", DLRK 2012.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np

if TYPE_CHECKING:
    from matplotlib.figure import Figure

from YAADO_Core.ComponentStore import CARGO_COMPONENTS
from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.atmosphere import AtmosphereState, isa_atmosphere
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.exposed_area import ExposedPart, exposed_parts
from YAADO_Core.modules.airframe.outer_shape import outer_shape_from_vehicle
from YAADO_Core.modules.wind_tunnel.containers import DragBuildupResults, DragPart

#: Mach number from which compressibility changes the form factors and adds wave drag.
MAX_MACH = 0.6
DEFAULT_TRANSITION_REYNOLDS = 5.0e5
DEFAULT_MAX_LAMINAR_FRACTION = 0.5
DEFAULT_EXCRESCENCE_FRACTION = 0.1
#: Viscous drag that grows with lift, as a share of the zero-lift drag (Nita and Scholz, eq. 7).
VISCOUS_LIFT_FACTOR = 0.38


def turbulent_friction(reynolds: float) -> float:
    """Mean friction coefficient of a turbulent flat plate (Prandtl-Schlichting)."""
    return 0.455 / math.log10(max(reynolds, 1.0e3)) ** 2.58


def laminar_friction(reynolds: float) -> float:
    """Mean friction coefficient of a laminar flat plate (Blasius)."""
    return 1.328 / math.sqrt(reynolds)


def skin_friction(reynolds: float, mach: float, laminar_fraction: float) -> float:
    """Mean friction coefficient of a plate that is laminar over its first part.

    Behind the transition the boundary layer is taken as turbulent from the leading edge.

    Args:
        reynolds: Reynolds number over the length of the plate.
        mach: Mach number, for the compressibility of the turbulent part.
        laminar_fraction: Laminar share of the length, 0 to 1.
    """
    compressible = (1.0 + 0.144 * mach**2) ** 0.65
    if laminar_fraction <= 0.0:
        return turbulent_friction(reynolds) / compressible
    ahead = laminar_fraction * reynolds
    turbulent = turbulent_friction(reynolds) - laminar_fraction * turbulent_friction(ahead)
    return laminar_fraction * laminar_friction(ahead) + max(turbulent, 0.0) / compressible


def form_factor(part: ExposedPart) -> float:
    """Drag of a part over that of a flat plate with its surface (Hoerner)."""
    ratio = part.thickness_ratio
    if part.is_body:
        return 1.0 + 1.5 * ratio**1.5 + 7.0 * ratio**3
    return 1.0 + 2.0 * ratio + 60.0 * ratio**4


def transition_drag_area(part: ExposedPart, mach: float) -> float:
    """Pressure drag of the change of diameter behind the nose, over dynamic pressure [m^2].

    A widening body has the drag of a cone with the same angle on the added cross-section.
    A narrowing one has the drag of a flat base where it is steep, and none where its length
    is more than three times the change of diameter.
    """
    slope = math.radians(part.transition_angle)
    if part.transition_area >= 0.0:
        return 0.8 * math.sin(slope) ** 2 * part.transition_area
    length_ratio = 0.5 / math.tan(slope)
    separated = min(max((3.0 - length_ratio) / 2.0, 0.0), 1.0)
    return (0.12 + 0.13 * mach**2) * separated * abs(part.transition_area)


def upsweep_drag_area(part: ExposedPart) -> float:
    """Pressure drag of the rising tail of a body, over dynamic pressure [m^2] (Raymer)."""
    return 3.83 * abs(math.radians(part.upsweep)) ** 2.5 * part.frontal_area


def theoretical_span_efficiency(aspect_ratio: float, taper_ratio: float, sweep: float) -> float:
    """Span efficiency of a plain trapezoidal wing (Nita and Scholz, after Hoerner).

    Args:
        aspect_ratio: Aspect ratio.
        taper_ratio: Tip chord over root chord.
        sweep: Sweep of the quarter-chord line [deg].
    """
    # The paper leaves out the minus sign in the exponent; without it, sweep would call for
    # a larger tip.
    taper = taper_ratio - (-0.357 + 0.45 * math.exp(-0.0375 * abs(sweep)))
    loss = 0.0524 * taper**4 - 0.15 * taper**3 + 0.1659 * taper**2 - 0.0706 * taper + 0.0119
    return 1.0 / (1.0 + loss * aspect_ratio)


@dataclass(frozen=True)
class DragModel:
    """Drag of an aircraft at any speed and altitude below :data:`MAX_MACH`.

    Attributes:
        parts: Exposed bodies and surfaces.
        equipment: Name and drag area of each other part in the airflow [m^2].
        ref_area: Area of the reference wing [m^2].
        aspect_ratio: Aspect ratio of the reference wing.
        span_efficiency: Span efficiency of the lift without viscosity.
        oswald_efficiency: Given Oswald efficiency, or None to find it from the others.
        transition_reynolds: Reynolds number at which the boundary layer turns turbulent.
        max_laminar_fraction: Largest laminar share of the length of a part.
        excrescence_fraction: Interference, gaps and leaks, as a share of the parts' drag.
    """

    parts: tuple[ExposedPart, ...]
    equipment: tuple[tuple[str, float], ...]
    ref_area: float
    aspect_ratio: float
    span_efficiency: float
    oswald_efficiency: float | None = None
    transition_reynolds: float = DEFAULT_TRANSITION_REYNOLDS
    max_laminar_fraction: float = DEFAULT_MAX_LAMINAR_FRACTION
    excrescence_fraction: float = DEFAULT_EXCRESCENCE_FRACTION

    def part_drag(self, part: ExposedPart, velocity: float, air: AtmosphereState) -> DragPart:
        """Friction, form, transition, upsweep and base drag of one part."""
        mach = velocity / air.speed_of_sound
        reynolds = air.density * velocity * part.length / air.dynamic_viscosity
        laminar = min(self.max_laminar_fraction, self.transition_reynolds / reynolds)
        friction = skin_friction(reynolds, mach, laminar)
        factor = form_factor(part)
        plate = friction * part.wetted_area
        base = 0.0
        if part.base_area > 0.0 and plate > 0.0:
            # Hoerner: the boundary layer shields the base, more so with more friction.
            width_ratio = math.sqrt(part.base_area / part.frontal_area)
            base = 0.029 * width_ratio**3 / math.sqrt(plate / part.frontal_area) * part.frontal_area
        transition, upsweep = transition_drag_area(part, mach), upsweep_drag_area(part)
        return DragPart(
            name=part.name,
            wetted_area=part.wetted_area,
            reynolds=reynolds,
            friction_coefficient=friction,
            form_factor=factor,
            base_drag_area=base,
            transition_drag_area=transition,
            upsweep_drag_area=upsweep,
            drag_area=plate * factor + base + transition + upsweep,
        )

    def breakdown(self, velocity: float, air: AtmosphereState) -> tuple[DragPart, ...]:
        """Zero-lift drag of every part, the equipment and the excrescences."""
        rows = [self.part_drag(part, velocity, air) for part in self.parts]
        extra = self.excrescence_fraction * sum(row.drag_area for row in rows)
        rows += [DragPart(name=name, drag_area=area) for name, area in self.equipment if area > 0.0]
        return (*rows, DragPart(name="interference, gaps and leaks", drag_area=extra))

    def cd0(self, velocity: float, air: AtmosphereState) -> float:
        """Zero-lift drag coefficient."""
        return sum(row.drag_area for row in self.breakdown(velocity, air)) / self.ref_area

    def oswald(self, cd0: float) -> float:
        """Oswald efficiency: the given one, or the span efficiency with the viscous share."""
        if self.oswald_efficiency is not None:
            return self.oswald_efficiency
        viscous = VISCOUS_LIFT_FACTOR * cd0 * math.pi * self.aspect_ratio
        return 1.0 / (1.0 / self.span_efficiency + viscous)

    def induced_factor(self, cd0: float) -> float:
        """Factor K of the drag that grows with the lift coefficient squared."""
        return 1.0 / (math.pi * self.aspect_ratio * self.oswald(cd0))

    def drag(self, velocity: float, air: AtmosphereState, lift: float) -> float:
        """Drag at a lift [N]."""
        pressure = 0.5 * air.density * velocity**2 * self.ref_area
        cd0 = self.cd0(velocity, air)
        return pressure * cd0 + self.induced_factor(cd0) * lift**2 / pressure


def drag_model_from_vehicle(
    vehicle: BaseVehicleConfig,
    *,
    body_name: str | None = None,
    oswald_efficiency: float | None = None,
    transition_reynolds: float = DEFAULT_TRANSITION_REYNOLDS,
    max_laminar_fraction: float = DEFAULT_MAX_LAMINAR_FRACTION,
    excrescence_fraction: float = DEFAULT_EXCRESCENCE_FRACTION,
) -> tuple[DragModel, tuple[str, ...]]:
    """Resolve the drag model of an aircraft.

    Args:
        vehicle: Vehicle with a main body and a wing with ``is_reference``.
        body_name: Main body, if several are at the origin.
        oswald_efficiency: Oswald efficiency; None finds it from the wing and the drag.
        transition_reynolds: Reynolds number at which the boundary layer turns turbulent.
        max_laminar_fraction: Largest laminar share of the length of a part, 0 to 1.
        excrescence_fraction: Interference, gaps and leaks, as a share of the parts' drag.

    Returns:
        The model and the assumptions made.

    Raises:
        ValueError: If there is no placed reference wing, or a setting is out of range.
    """
    if vehicle.reference_wing is None:
        raise ValueError(
            "The drag needs a wing area: set is_reference = true on the main wing of the vehicle."
        )
    if oswald_efficiency is not None and not 0.0 < oswald_efficiency <= 1.5:
        raise ValueError(f"oswald_efficiency must be above 0 and up to 1.5, got {oswald_efficiency:g}")
    if transition_reynolds < 0.0 or not 0.0 <= max_laminar_fraction <= 1.0:
        raise ValueError("transition_reynolds cannot be negative; max_laminar_fraction is 0 to 1")
    if excrescence_fraction < 0.0:
        raise ValueError(f"excrescence_fraction cannot be negative, got {excrescence_fraction:g}")
    name, wing = vehicle.reference_wing
    shape = outer_shape_from_vehicle(vehicle, body_name=body_name)
    if name in shape.left_out:
        raise ValueError(f"The reference wing '{name}' needs root_le_from_nose to be placed.")

    aspect_ratio = wing.span**2 / wing.area
    # The fuselage carries less lift than the wing it replaces.
    body = 1.0 - 2.0 * (2.0 * shape.body.radius / wing.span) ** 2
    efficiency = body * theoretical_span_efficiency(
        aspect_ratio, wing.equivalent_taper_ratio, wing.mean_sweep
    )
    equipment = tuple(
        (key, item.drag_area) for key, item in vehicle.get_components_by_type(CARGO_COMPONENTS).items()
    )
    notes = [*shape.assumptions]
    notes += [f"'{left}' has no position, so its drag is missing." for left in shape.left_out]
    if not any(area > 0.0 for _, area in equipment):
        notes.append(
            "No part has a drag_area: a landing gear, antennas and cooling intakes are not in the drag."
        )
    model = DragModel(
        parts=exposed_parts(shape),
        equipment=equipment,
        ref_area=wing.area,
        aspect_ratio=aspect_ratio,
        span_efficiency=efficiency,
        oswald_efficiency=oswald_efficiency,
        transition_reynolds=transition_reynolds,
        max_laminar_fraction=max_laminar_fraction,
        excrescence_fraction=excrescence_fraction,
    )
    return model, tuple(notes)


class DragBuildupAnalysis(BaseAnalysis[DragBuildupResults]):
    """Zero-lift drag of every part and the drag polar of the aircraft.

    Example:
        analysis = DragBuildupAnalysis()
        analysis.setup(vehicle, velocity=25.0, altitude_m=0.0)
        results = analysis.execute()
    """

    fidelity = FidelityLevel.LEVEL_0

    #: Lift coefficient of the default speed.
    CRUISE_CL: ClassVar[float] = 0.5
    DEFAULT_ALTITUDE_M: ClassVar[float] = 0.0

    def __init__(self, name: str = "drag_buildup") -> None:
        super().__init__(name)
        self._model: DragModel | None = None
        self._velocity = 0.0
        self._altitude = 0.0
        self._mass: float | None = None
        self._assumptions: tuple[str, ...] = ()

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        velocity: float | None = None,
        altitude_m: float = DEFAULT_ALTITUDE_M,
        oswald_efficiency: float | None = None,
        transition_reynolds: float = DEFAULT_TRANSITION_REYNOLDS,
        max_laminar_fraction: float = DEFAULT_MAX_LAMINAR_FRACTION,
        excrescence_fraction: float = DEFAULT_EXCRESCENCE_FRACTION,
        body_name: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Resolve the exposed parts and the flight condition.

        Args:
            vehicle: Vehicle with a main body and a wing with ``is_reference``.
            velocity: Airspeed [m/s]. Defaults to the speed at which the vehicle flies level
                with a lift coefficient of :attr:`CRUISE_CL`.
            altitude_m: ISA altitude [m].
            oswald_efficiency: Oswald efficiency. Defaults to an estimate from the wing.
            transition_reynolds: Reynolds number at which the boundary layer turns turbulent.
            max_laminar_fraction: Largest laminar share of the length of a part, 0 to 1.
            excrescence_fraction: Interference, gaps and leaks, as a share of the parts' drag.
            body_name: Main body, if several are at the origin.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            ValueError: If the wing or the speed is missing, or a setting is out of range.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        model, notes = drag_model_from_vehicle(
            vehicle,
            body_name=body_name,
            oswald_efficiency=oswald_efficiency,
            transition_reynolds=transition_reynolds,
            max_laminar_fraction=max_laminar_fraction,
            excrescence_fraction=excrescence_fraction,
        )
        air = isa_atmosphere(altitude_m)
        mass = vehicle.total_mass
        if velocity is None:
            if mass is None:
                raise ValueError("Set the velocity, or mass_properties.total_mass to find one.")
            velocity = math.sqrt(2.0 * mass * G0 / (air.density * model.ref_area * self.CRUISE_CL))
        if velocity <= 0.0:
            raise ValueError(f"velocity must be positive, got {velocity:g} m/s")
        if velocity / air.speed_of_sound > MAX_MACH:
            raise ValueError(
                f"{velocity:g} m/s is Mach {velocity / air.speed_of_sound:.2f}: the drag buildup "
                f"holds up to Mach {MAX_MACH:g}."
            )
        self._model, self._velocity, self._altitude = model, velocity, altitude_m
        self._mass, self._assumptions = mass, notes
        self.logger.info(
            "Drag buildup of '%s' at %.1f m/s and %.0f m: %d parts",
            vehicle.name, velocity, altitude_m, len(model.parts),
        )

    def _compute(self, **kwargs: Any) -> DragBuildupResults:
        """Sum the parts and derive the polar."""
        assert self._model is not None
        model, velocity = self._model, self._velocity
        air = isa_atmosphere(self._altitude)
        parts = model.breakdown(velocity, air)
        cd0 = model.cd0(velocity, air)
        induced = model.induced_factor(cd0)
        pressure = 0.5 * air.density * velocity**2
        cl = None if self._mass is None else self._mass * G0 / (pressure * model.ref_area)
        cd = None if cl is None else cd0 + induced * cl**2
        return DragBuildupResults(
            name=self.name,
            fidelity=self.fidelity,
            velocity=velocity,
            altitude=self._altitude,
            mach=velocity / air.speed_of_sound,
            ref_area=model.ref_area,
            aspect_ratio=model.aspect_ratio,
            wetted_area=sum(part.wetted_area for part in model.parts),
            cd0=cd0,
            drag_area=cd0 * model.ref_area,
            oswald_efficiency=model.oswald(cd0),
            induced_factor=induced,
            cl_level=cl,
            cd_level=cd,
            lift_to_drag=None if cl is None or cd is None else cl / cd,
            max_lift_to_drag=0.5 / math.sqrt(cd0 * induced),
            cl_best_glide=math.sqrt(cd0 / induced),
            parts=parts,
            assumptions=self._assumptions,
        )

    def validate_results(self, results: DragBuildupResults) -> bool:
        """Check finite, positive drag.

        Args:
            results: Results produced by :meth:`execute`.

        Returns:
            True if all checks pass.
        """
        return (
            all(math.isfinite(value) for value in results.scalars().values())
            and results.cd0 > 0.0
            and results.induced_factor > 0.0
            and all(part.drag_area >= 0.0 for part in results.parts)
        )


def format_parts_csv(results: DragBuildupResults) -> str:
    """CSV text of the drag of every part."""
    header = (
        "part,wetted_area_m2,reynolds,friction_coefficient,form_factor,base_drag_area_m2,"
        "transition_drag_area_m2,upsweep_drag_area_m2,drag_area_m2,cd0"
    )
    lines = [header]
    for part in results.parts:
        numbers = (
            part.wetted_area, part.reynolds, part.friction_coefficient, part.form_factor,
            part.base_drag_area, part.transition_drag_area, part.upsweep_drag_area, part.drag_area,
            part.drag_area / results.ref_area,
        )
        lines.append(",".join([f'"{part.name}"', *(f"{value:.6g}" for value in numbers)]))
    return "\n".join(lines) + "\n"


def plot_breakdown(results: DragBuildupResults) -> Figure:
    """Share of every part in the zero-lift drag, largest first."""
    import matplotlib.pyplot as plt

    parts = sorted(results.parts, key=lambda part: part.drag_area)
    values = [1.0e4 * part.drag_area / results.ref_area for part in parts]
    fig, ax = plt.subplots(figsize=(7.2, 1.4 + 0.36 * len(parts)))
    bars = ax.barh([part.name.replace("_", " ") for part in parts], values, color="#3b6ea5")
    ax.bar_label(bars, labels=[f"{value:.0f}" for value in values], padding=3, fontsize=8)
    ax.margins(x=0.1)
    ax.set_xlabel("Zero-lift drag [counts, 0.0001 of the drag coefficient]")
    ax.set_title(f"$C_{{D0}}$ = {results.cd0:.4f} at {results.velocity:.3g} m/s")
    ax.grid(True, axis="x", alpha=0.3)
    ax.set_axisbelow(True)
    fig.tight_layout()
    return fig


def plot_polar(results: DragBuildupResults) -> Figure:
    """Drag polar with the points of level flight and of the best glide."""
    import matplotlib.pyplot as plt

    cl = np.linspace(0.0, max(1.2, 1.2 * results.cl_best_glide, 1.1 * (results.cl_level or 0.0)), 200)
    cd = results.cd0 + results.induced_factor * cl**2
    fig, (ax, ax_ratio) = plt.subplots(1, 2, figsize=(9.0, 4.0))
    ax.plot(cd, cl, color="#3b6ea5", lw=1.8)
    ax_ratio.plot(cl, cl / cd, color="#3b6ea5", lw=1.8)
    points = [("best glide", results.cl_best_glide, "o")]
    if results.cl_level is not None:
        points.append((f"level flight at {results.velocity:.3g} m/s", results.cl_level, "s"))
    for label, value, marker in points:
        drag = results.cd0 + results.induced_factor * value**2
        ax.plot(drag, value, marker, color="black", mfc="white" if marker == "o" else "black", label=label)
        ax_ratio.plot(value, value / drag, marker, color="black", mfc="white" if marker == "o" else "black")
    ax.set_xlim(left=0.0)
    ax.set_xlabel("$C_D$")
    ax.set_ylabel("$C_L$")
    ax_ratio.set_xlabel("$C_L$")
    ax_ratio.set_ylabel("Lift-to-drag ratio")
    ax.legend(fontsize=8, frameon=False, loc="lower right")
    for axes in (ax, ax_ratio):
        axes.grid(True, alpha=0.3)
    fig.suptitle(f"$C_D$ = {results.cd0:.4f} + {results.induced_factor:.4f} $C_L^2$", fontsize=11)
    fig.tight_layout()
    return fig
