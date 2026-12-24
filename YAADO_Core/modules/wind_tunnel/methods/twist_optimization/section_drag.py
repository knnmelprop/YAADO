"""Profile drag of the wing section as a quadratic in lift coefficient and camber.

NeuralFoil gives the polar. A vortex lattice is linear in twist, camber and angle of attack,
so a drag that is quadratic in section lift and camber keeps the whole objective quadratic.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from YAADO_Core.modules.airframe.airfoil_sections import section_from_airfoil
from YAADO_Core.modules.wind_tunnel.methods.xfoil.neuralfoil_comparison import (
    MODEL_SIZE,
    neuralfoil_installed,
)

MISSING_MESSAGE = (
    "NeuralFoil is not installed: run `uv sync --extra neuralfoil` in the YAADO folder, "
    "or untick profile drag"
)

#: Camber step of the polars the fit uses [% chord].
CAMBER_STEP = 2.0

#: Each design point has its own fit, over its lift coefficient plus and minus this.
CL_MARGIN = 0.25

#: A design point above this fraction of the section's largest lift is called near stall.
NEAR_STALL_FRACTION = 0.9


@dataclass(frozen=True)
class SectionDrag:
    """Fitted profile drag of one section around one lift coefficient.

    Attributes:
        coefficients: Of 1, cl, cl^2, k, k^2 and cl k, where k is the camber above
            ``camber`` [% chord].
        camber: Camber the fit is centred on [% chord].
        reynolds: Reynolds number of the polars.
        rms: Root mean square difference of the fit from the polars.
        min_confidence: Lowest NeuralFoil confidence among the fitted points.
        cl_max: Largest section lift coefficient of the polar at ``camber``.
    """

    coefficients: tuple[float, ...]
    camber: float
    reynolds: float
    rms: float
    min_confidence: float
    cl_max: float


def terms(cl: np.ndarray, k: float) -> np.ndarray:
    """Columns of the fit, one row per lift coefficient."""
    one = np.ones_like(cl)
    return np.column_stack([one, cl, cl**2, k * one, k**2 * one, k * cl])


def fit_section_drag(
    airfoil: str,
    mean_line_x: tuple[float, ...],
    mean_line_z: tuple[float, ...],
    camber: float,
    reynolds: float,
    mach: float,
    cl_points: tuple[float, ...],
) -> tuple[SectionDrag, ...]:
    """Fit the NeuralFoil polars of the airfoil at three cambers, around every lift point.

    Args:
        airfoil: Airfoil that gives the thickness distribution.
        mean_line_x: Chord fractions of the mean line.
        mean_line_z: Its height over chord at 1 % maximum camber.
        camber: Camber in the middle of the three [% chord].
        reynolds: Reynolds number on the chord.
        mach: Mach number; section lift gets the Prandtl-Glauert factor.
        cl_points: Lift coefficients of the design points.

    Returns:
        One fit per lift coefficient.

    Raises:
        RuntimeError: If ``neuralfoil`` is not installed.
        ValueError: If a polar does not reach one of the lift coefficients.
    """
    if not neuralfoil_installed():
        raise RuntimeError(MISSING_MESSAGE)
    import neuralfoil  # type: ignore[import-not-found, import-untyped, unused-ignore]

    section = section_from_airfoil(airfoil)
    x = 0.5 * (1.0 - np.cos(np.linspace(0.0, np.pi, 61)))
    thickness = 0.5 * (
        np.interp(x, *np.array(section.upper).T) - np.interp(x, *np.array(section.lower).T)
    )
    shape = np.interp(x, mean_line_x, mean_line_z)
    alpha = np.arange(-10.0, 15.0, 0.5)
    polars = []
    cl_max = 0.0
    for k in (-CAMBER_STEP, 0.0, CAMBER_STEP):
        line = (camber + k) * shape
        # Selig order: upper side from the trailing edge, then the lower side back to it.
        outline = np.column_stack(
            [
                np.concatenate([x[::-1], x[1:]]),
                np.concatenate([(line + thickness)[::-1], (line - thickness)[1:]]),
            ]
        )
        aero = neuralfoil.get_aero_from_coordinates(
            outline, alpha=alpha, Re=reynolds, model_size=MODEL_SIZE
        )
        cl = np.atleast_1d(aero["CL"]) / np.sqrt(1.0 - mach**2)
        # Only the attached side of the lift curve: below the stall on both ends.
        top = int(np.argmax(cl))
        attached = slice(int(np.argmin(cl[: top + 1])), top + 1)
        if k == 0.0:
            cl_max = float(cl[top])
        polars.append(
            (
                k,
                cl[attached],
                np.atleast_1d(aero["CD"])[attached],
                np.atleast_1d(aero["analysis_confidence"])[attached],
            )
        )

    fits = []
    for point in cl_points:
        rows, values, confidence = [], [], []
        for k, cl, cd, sure in polars:
            keep = np.abs(cl - point) <= CL_MARGIN
            if point > cl.max() or keep.sum() < 4:
                raise ValueError(
                    f"The {airfoil} polar does not reach CL {point:.2f} at camber "
                    f"{camber + k:.1f} % (largest {cl.max():.2f}): lower that lift coefficient."
                )
            rows.append(terms(cl[keep], k))
            values.append(cd[keep])
            confidence.append(sure[keep])
        design, target = np.concatenate(rows), np.concatenate(values)
        coefficients = np.linalg.lstsq(design, target, rcond=None)[0]
        fits.append(
            SectionDrag(
                coefficients=tuple(float(c) for c in coefficients),
                camber=camber,
                reynolds=reynolds,
                rms=float(np.sqrt(np.mean((design @ coefficients - target) ** 2))),
                min_confidence=float(np.min(np.concatenate(confidence))),
                cl_max=cl_max,
            )
        )
    return tuple(fits)
