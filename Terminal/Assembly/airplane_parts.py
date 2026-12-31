"""Wings and tails to start an airplane from, sized to its body.

The sizes are common proportions of light airplanes, not a design: they give a stable airplane
that every aerodynamics solver accepts, for the user to change.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from YAADO_Core.ComponentStore import WING_COMPONENTS, AnyWingComponent, MassProperties
from YAADO_Core.ComponentStore.aero_surfaces import ControlSurface, Wings
from YAADO_Core.ComponentStore.body import AxisymmetricBody
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.outer_shape import BodyShape, outer_shape_from_vehicle

#: Tail area times its distance from the wing, over wing area and mean chord or span. Single-engine
#: airplanes have about 0.70 and 0.04 (Raymer, "Aircraft Design: A Conceptual Approach", table 6.4).
#: The fin is larger here because AVL's slender body overstates how much a round fuselage turns the
#: airplane away from the wind: with 0.04 it finds even a certified trainer only neutral in yaw.
TAILPLANE_VOLUME = 0.70
FIN_VOLUME = 0.06

#: Wing span, and place of its mean quarter chord, over the body length.
_SPAN_RATIO = 1.4
_WING_PLACE = 0.35
#: Height of a low wing's root below the body axis, over the body radius.
_LOW_WING = 0.7
#: Steps to match a tail's area to its distance from the wing, which depends on its own chord.
_STEPS = 12


@dataclass(frozen=True)
class StartingPart:
    """A wing or tail surface that fits a vehicle.

    Attributes:
        name: Component name to use for it.
        label: Name in a list.
        description: What it is and how it was sized.
        component: The surface.
    """

    name: str
    label: str
    description: str
    component: AnyWingComponent


def starting_parts(vehicle: BaseVehicleConfig) -> tuple[StartingPart, ...]:
    """Main wing, tailplane and vertical fin for a vehicle.

    Args:
        vehicle: Vehicle with a body. Its main wing sizes the tail, if it has one.

    Returns:
        The three surfaces, or nothing if the body does not define a shape yet.
    """
    try:
        body = outer_shape_from_vehicle(vehicle.model_copy(update={"aero_surfaces": {}})).body
    except (KeyError, TypeError, ValueError, OSError):
        return ()
    new_wing = _wing(body, is_reference=vehicle.reference_wing is None)
    wing = _main_wing(vehicle) or new_wing
    return (
        StartingPart(
            name="wing",
            label="Main wing",
            description=(
                f"Low wing with ailerons, aspect ratio 8, span {_SPAN_RATIO:g} times the body "
                "length. Its area, mean chord and span are the reference of the coefficients."
            ),
            component=new_wing,
        ),
        StartingPart(
            name="tailplane",
            label="Tailplane",
            description=(
                "Horizontal tail with an elevator at the end of the body, sized with a tail "
                f"volume coefficient of {TAILPLANE_VOLUME:.2f}."
            ),
            component=_tailplane(body, wing),
        ),
        StartingPart(
            name="fin",
            label="Vertical fin",
            description=(
                "Central fin with a rudder at the end of the body, sized with a tail volume "
                f"coefficient of {FIN_VOLUME:.2f}."
            ),
            component=_fin(body, wing),
        ),
    )


def starting_airplane(name: str) -> BaseVehicleConfig:
    """Airplane with a body, a wing and a tail, ready for the aerodynamics solvers.

    Args:
        name: Vehicle name.

    Returns:
        The airplane. Its center of gravity is at the quarter of the mean chord, marked as a
        starting value, and it has no mass yet.
    """
    body = AxisymmetricBody(
        length=7.0,
        diameter=1.2,
        nose_type="hemispherical",
        nose_length=1.4,
        tail_length=3.6,
        tail_diameter=0.2,
        # The top of the fuselage stays level.
        tail_type="smooth",
        tail_rise=0.5,
    )
    bare = BaseVehicleConfig(
        name=name,
        description="Started from the airplane template: change every value to your design",
        bodies={"fuselage": body},
    )
    surfaces = {part.name: part.component for part in starting_parts(bare)}
    wing = surfaces["wing"]
    assert wing.root_le_from_nose is not None
    quarter = wing.root_le_from_nose + _quarter_chord(wing)
    return bare.model_copy(
        update={
            "aero_surfaces": surfaces,
            "mass_properties": MassProperties(
                cg_from_nose=_rounded(quarter),
                cg_source="Starting value: quarter of the mean chord",
            ),
        }
    )


def _main_wing(vehicle: BaseVehicleConfig) -> AnyWingComponent | None:
    """Reference wing, or the largest placed wing with two halves."""
    if vehicle.reference_wing is not None:
        return vehicle.reference_wing[1]
    wings = vehicle.get_components_by_type(WING_COMPONENTS).values()
    placed = [wing for wing in wings if wing.mirrored and wing.root_le_from_nose is not None]
    return max(placed, key=lambda wing: wing.area, default=None)


def _wing(body: BodyShape, *, is_reference: bool) -> Wings:
    """Low wing with ailerons."""
    wing = Wings(
        span=_rounded(_SPAN_RATIO * body.length),
        aspect_ratio=8.0,
        taper_ratio=0.6,
        sweep=0.0,
        dihedral=5.0,
        incidence=2.0,
        twist=-2.0,
        airfoil_root="NACA2412",
        root_z=_rounded(-_LOW_WING * body.radius),
        is_reference=is_reference,
        control_surfaces=[_control("aileron", (0.6, 0.95), chord=0.25, limit=20.0)],
    )
    return _placed(wing, _WING_PLACE * body.length - _quarter_chord(wing))


def _tailplane(body: BodyShape, wing: AnyWingComponent) -> Wings:
    """Horizontal tail on the centerline of the body, with its trailing edge at the end."""

    def of_area(area: float) -> Wings:
        return Wings(
            span=_rounded(math.sqrt(4.5 * area)),
            aspect_ratio=4.5,
            taper_ratio=0.6,
            sweep=5.0,
            airfoil_root="NACA0010",
            control_surfaces=[_control("elevator", (0.0, 1.0), chord=0.35, limit=25.0)],
        )

    tail = _at_the_end(of_area, body, wing, TAILPLANE_VOLUME * wing.area * wing.mean_aerodynamic_chord)
    middle = body.length - 0.5 * tail.chord_root
    return tail.model_copy(update={"root_z": _rounded(body.height_at(middle))})


def _fin(body: BodyShape, wing: AnyWingComponent) -> Wings:
    """Central vertical tail on top of the end of the body."""

    def of_area(area: float) -> Wings:
        return Wings(
            span=_rounded(math.sqrt(1.5 * area)),
            aspect_ratio=1.5,
            taper_ratio=0.5,
            sweep=25.0,
            mirrored=False,
            dihedral=90.0,
            airfoil_root="NACA0010",
            control_surfaces=[_control("rudder", (0.0, 0.95), chord=0.35, limit=25.0)],
        )

    fin = _at_the_end(of_area, body, wing, FIN_VOLUME * wing.area * wing.span)
    # The lower one of the body's top at both ends of the root, so that the root has no gap.
    top = min(
        body.height_at(x) + body.radius_at(x) for x in (body.length - fin.chord_root, body.length)
    )
    return fin.model_copy(update={"root_z": _rounded(top)})


def _at_the_end(
    of_area: Callable[[float], Wings], body: BodyShape, wing: AnyWingComponent, volume: float
) -> Wings:
    """Tail surface at the end of the body whose area times its distance from the wing is ``volume``."""
    ahead = (wing.root_le_from_nose or 0.0) + _quarter_chord(wing)
    # A wing at the end of the body leaves no distance; the tail must stay a sensible size.
    shortest = 0.2 * body.length
    distance = body.length - ahead
    for _ in range(_STEPS):
        tail = of_area(volume / max(distance, shortest))
        distance = body.length - tail.chord_root + _quarter_chord(tail) - ahead
    return _placed(tail, body.length - tail.chord_root)


def _quarter_chord(wing: AnyWingComponent) -> float:
    """Quarter of the mean aerodynamic chord behind the leading edge of the root [m]."""
    return wing.mean_chord_le_offset + 0.25 * wing.mean_aerodynamic_chord


def _placed(wing: Wings, root_le: float) -> Wings:
    return wing.model_copy(update={"root_le_from_nose": _rounded(max(root_le, 0.0))})


def _control(function: str, span: tuple[float, float], *, chord: float, limit: float) -> ControlSurface:
    """Control surface named after its function, over a share of the span and chord."""
    return ControlSurface.model_validate(
        {
            "name": function,
            "function": function,
            "span_fraction_start": span[0],
            "span_fraction_end": span[1],
            "chord_fraction": chord,
            "max_deflection": limit,
        }
    )


def _rounded(value: float) -> float:
    """A length with three digits, as one would type it."""
    return float(f"{value:.3g}")
