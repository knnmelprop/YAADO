"""Supersonic nose wave drag for cone, tangent-ogive and von Kármán noses.

The drag coefficient is the nose pressure (wave) drag only, without skin friction or base
drag, and uses the body cross-section pi * D^2 / 4 as reference area.

All three shapes share one correlation in the supersonic similarity variables:

    tau = 1 / (2 f)                 f = nose length / diameter
    K   = sqrt(M^2 - 1) * tau
    CD  = tau^2 * (a + b ln K + c sqrt K + d tau + e K)

The coefficients (a, b, c, d, e) were fitted per shape by minimizing the largest relative
error (minimax fit):

- cone: fitted to the exact Taylor-Maccoll solution on a dense grid of f and Mach.
  Largest error 0.14 %; the 12 Fluent cases of issue #129 agree with that solution to
  within 0.3 %.
- tangent ogive and von Kármán: fitted to the 12 Fluent Euler cases of issue #129 each
  (f = 3, 5, 7 x Mach 1.5, 2, 3, 5). Largest error 0.38 % (ogive) and 0.46 % (von Kármán).

Outside f = 3 to 7 or Mach 1.5 to 5 the correlation has no data behind it, so it raises
``ValueError``.

Reference:
    YAADO issue #129, "Find the correct nose drag formulas with CFD" (cone, tangent-ogive
    and von Kármán CFD results).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, get_args

from YAADO_Core.Foundation.units import Dimensionless, Meters, SquareMeters

if TYPE_CHECKING:
    from YAADO_Core.ComponentStore import AnyBodyComponent

NoseShape = Literal["cone", "tangent_ogive", "von_karman"]

MACH_MIN: float = 1.5
MACH_MAX: float = 5.0
FINENESS_MIN: float = 3.0
FINENESS_MAX: float = 7.0

# Small allowance so that range limits computed in floating point (e.g. 0.3 / 0.1) still pass.
_RANGE_TOL: float = 1e-9

# (a, b, c, d, e) in CD = tau^2 * (a + b ln K + c sqrt K + d tau + e K), fitted from #129.
COEFFICIENTS: dict[NoseShape, tuple[float, float, float, float, float]] = {
    "cone": (-2.00566, -2.49881, 4.60422, -0.492943, -0.16243),
    "tangent_ogive": (6.51706, 0.235223, -5.7822, -1.54373, 2.33744),
    "von_karman": (5.01289, 0.102135, -4.09278, -1.53608, 1.55473),
}

# Nose types of AxisymmetricBody mapped to the shapes of this module.
_BODY_NOSE_TO_SHAPE: dict[str, NoseShape] = {
    "conical": "cone",
    "ogive": "tangent_ogive",
}


@dataclass(frozen=True)
class NoseWaveDrag:
    """Nose wave drag at one flight condition.

    Attributes:
        cd: Nose wave-drag coefficient, referenced to the body cross-section.
        shape: Nose shape the coefficient belongs to.
        mach: Freestream Mach number.
        fineness_ratio: Nose length divided by the nose base diameter.
        reference_area: Body cross-section pi * D^2 / 4.
    """

    cd: Dimensionless
    shape: NoseShape
    mach: Dimensionless
    fineness_ratio: Dimensionless
    reference_area: SquareMeters


def _check_range(mach: float, fineness_ratio: float) -> None:
    if not MACH_MIN - _RANGE_TOL <= mach <= MACH_MAX + _RANGE_TOL:
        raise ValueError(
            f"Mach {mach:g} is outside the valid range {MACH_MIN:g} to {MACH_MAX:g} "
            "of the nose wave-drag formula (issue #129)."
        )
    if not FINENESS_MIN - _RANGE_TOL <= fineness_ratio <= FINENESS_MAX + _RANGE_TOL:
        raise ValueError(
            f"Nose fineness ratio {fineness_ratio:g} is outside the valid range "
            f"{FINENESS_MIN:g} to {FINENESS_MAX:g} of the nose wave-drag formula (issue #129)."
        )


def nose_wave_drag_coefficient(
    mach: float, fineness_ratio: float, shape: NoseShape
) -> Dimensionless:
    """Nose wave-drag coefficient from the issue #129 correlation.

    Args:
        mach: Freestream Mach number (1.5 to 5).
        fineness_ratio: Nose length divided by diameter (3 to 7).
        shape: "cone", "tangent_ogive" or "von_karman".

    Returns:
        Nose wave-drag coefficient, referenced to the body cross-section.

    Raises:
        ValueError: If the shape is unknown, or Mach or fineness ratio is out of range.
    """
    if shape not in COEFFICIENTS:
        raise ValueError(
            f"Unknown nose shape {shape!r}; expected one of {', '.join(get_args(NoseShape))}."
        )
    _check_range(mach, fineness_ratio)

    a, b, c, d, e = COEFFICIENTS[shape]
    tau = 1.0 / (2.0 * fineness_ratio)
    k = math.sqrt(mach * mach - 1.0) * tau
    return tau * tau * (a + b * math.log(k) + c * math.sqrt(k) + d * tau + e * k)


def nose_wave_drag(
    mach: float, shape: NoseShape, nose_length: Meters, diameter: Meters
) -> NoseWaveDrag:
    """Nose wave drag of a nose with the given length and base diameter.

    Args:
        mach: Freestream Mach number (1.5 to 5).
        shape: "cone", "tangent_ogive" or "von_karman".
        nose_length: Nose length [m] (> 0).
        diameter: Nose base diameter, equal to the body diameter [m] (> 0).

    Returns:
        Drag coefficient with the condition and reference area it belongs to.

    Raises:
        ValueError: If a length is not positive, or the shape or range is invalid.
    """
    if nose_length <= 0.0 or diameter <= 0.0:
        raise ValueError(
            f"Nose length and diameter must be positive (got {nose_length:g} m, {diameter:g} m)."
        )
    fineness_ratio = nose_length / diameter
    return NoseWaveDrag(
        cd=nose_wave_drag_coefficient(mach, fineness_ratio, shape),
        shape=shape,
        mach=mach,
        fineness_ratio=fineness_ratio,
        reference_area=math.pi * diameter * diameter / 4.0,
    )


def nose_wave_drag_from_body(
    body: AnyBodyComponent, mach: float, shape: NoseShape | None = None
) -> NoseWaveDrag:
    """Nose wave drag of an axisymmetric body component.

    The shape comes from ``body.nose_type`` ("conical" -> "cone", "ogive" ->
    "tangent_ogive") unless ``shape`` is given. A von Kármán nose has no nose type on the
    body yet, so pass ``shape="von_karman"``. The fineness ratio uses the nose base
    diameter (``body.nose_diameter``, or ``body.diameter`` when unset); the coefficient is
    always referenced to the body cross-section ``pi * body.diameter^2 / 4``. The wave drag
    of a transition behind the nose is not included.

    Args:
        body: Body with ``nose_length`` set.
        mach: Freestream Mach number (1.5 to 5).
        shape: Nose shape that overrides ``body.nose_type``.

    Returns:
        Drag coefficient with the condition and reference area it belongs to.

    Raises:
        ValueError: If the nose is hemispherical, ``nose_length`` is None, or the range is
            invalid.
    """
    if body.nose_type == "hemispherical":
        raise ValueError(
            "A hemispherical nose has no wave-drag formula; issue #129 covers only cone, "
            "tangent-ogive and von Kármán noses."
        )
    if body.nose_length is None:
        raise ValueError("The body has no nose_length, so the nose fineness ratio is unknown.")
    if shape is None:
        shape = _BODY_NOSE_TO_SHAPE[body.nose_type]

    nose_diameter = body.nose_diameter if body.nose_diameter is not None else body.diameter
    nose = nose_wave_drag(mach, shape, body.nose_length, nose_diameter)
    if nose_diameter == body.diameter:
        return nose

    # Same drag force, referenced to the body cross-section instead of the nose base.
    area_ratio = (nose_diameter / body.diameter) ** 2
    return replace(
        nose,
        cd=nose.cd * area_ratio,
        reference_area=math.pi * body.diameter * body.diameter / 4.0,
    )
