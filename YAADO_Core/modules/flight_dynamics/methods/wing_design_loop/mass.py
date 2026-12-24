"""Airframe mass that follows the wing, and the fixed point of mass and wing area.

Noth, A., "Design of Solar Powered Airplanes for Continuous Flight", Diss. ETH No. 18010,
2008, section 3.4, table 3.1: a least-squares fit of the airframe weight of 415 sailplanes
(92 radio-controlled, 323 manned), all samples,

    W_airframe [N] = 5.58 S^1.59 AR^0.71,   S in m^2.

It covers the whole airframe (wing, fuselage and tail) of sailplanes, not engines, fuel,
payload or systems.
"""

from __future__ import annotations

from dataclasses import dataclass

from YAADO_Core.Foundation.constants import G0
from YAADO_Core.Foundation.units import (
    Dimensionless,
    Kilograms,
    Pascals,
    SquareMeters,
)

NOTH_COEFFICIENT = 5.58
NOTH_AREA_EXPONENT = 1.59
NOTH_ASPECT_EXPONENT = 0.71

#: Rough limits of the sailplanes behind the fit; outside them the run warns.
AREA_RANGE: tuple[SquareMeters, SquareMeters] = (0.1, 30.0)
ASPECT_RANGE: tuple[float, float] = (5.0, 40.0)

#: Change of the take-off mass between two passes that counts as converged.
TOLERANCE = 1e-4
MAX_PASSES = 50
#: A mass this many times the starting one will not come back.
DIVERGED_FACTOR = 10.0


@dataclass(frozen=True)
class MassPass:
    """One pass of the mass iteration.

    Attributes:
        mass: Take-off mass the wing was sized for.
        wing_area: Wing area that carries it.
        airframe_mass: Airframe mass of that wing.
    """

    mass: Kilograms
    wing_area: SquareMeters
    airframe_mass: Kilograms


def airframe_mass(wing_area: SquareMeters, aspect_ratio: float, factor: float) -> Kilograms:
    """Noth's airframe mass, scaled by ``factor`` for a heavier or lighter build."""
    weight = (
        NOTH_COEFFICIENT * wing_area**NOTH_AREA_EXPONENT * aspect_ratio**NOTH_ASPECT_EXPONENT
    )
    return factor * weight / G0


def converge_mass(
    fixed_mass: Kilograms,
    wing_loading: Pascals,
    aspect_ratio: Dimensionless,
    factor: float,
) -> tuple[MassPass, ...]:
    """Repeat mass, wing area and airframe mass until the mass stops changing.

    Args:
        fixed_mass: Take-off mass without the airframe term. It is negative only if the
            reference airframe outweighs the vehicle.
        wing_loading: Design wing loading.
        aspect_ratio: Wing aspect ratio.
        factor: Multiplier of the airframe mass.

    Returns:
        Every pass; the last one is the converged design.

    Raises:
        ValueError: If there is no mass left to carry, or the passes do not converge.
    """
    if fixed_mass <= 0.0:
        raise ValueError(
            "The airframe of the present wing weighs more than the vehicle: check the mass "
            "or lower the airframe mass factor."
        )
    passes: list[MassPass] = []
    mass = fixed_mass
    for _ in range(MAX_PASSES):
        area = mass * G0 / wing_loading
        airframe = airframe_mass(area, aspect_ratio, factor)
        passes.append(MassPass(mass=mass, wing_area=area, airframe_mass=airframe))
        following = fixed_mass + airframe
        if abs(following - mass) <= TOLERANCE * mass:
            return tuple(passes)
        if following > DIVERGED_FACTOR * fixed_mass:
            break
        mass = following
    trace = " -> ".join(f"{p.mass:.1f}" for p in passes[:6])
    raise ValueError(
        f"The mass does not converge ({trace} kg ...): the airframe grows faster than the "
        "wing can carry. Raise the wing loading, lower the aspect ratio or the payload."
    )
