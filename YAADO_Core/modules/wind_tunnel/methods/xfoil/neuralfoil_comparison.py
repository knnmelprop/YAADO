"""NeuralFoil polar of the section XFOIL analysed, as a fast cross-check.

NeuralFoil is a neural network trained on XFOIL results, so agreement between the two
checks the surrogate, not the physics.
"""

from __future__ import annotations

import csv
import importlib.util
import io

import numpy as np

from YAADO_Core.modules.wind_tunnel.containers import (
    AirfoilGeometry,
    NeuralFoilComparison,
    SectionPolar,
)

MODEL_SIZE = "large"
#: Below this ``analysis_confidence`` the run warns.
LOW_CONFIDENCE = 0.7
MISSING_MESSAGE = (
    "NeuralFoil is not installed: run `uv sync --extra neuralfoil` in the YAADO folder, "
    "or untick Compare NeuralFoil"
)


def neuralfoil_installed() -> bool:
    """Whether the optional ``neuralfoil`` package can be imported."""
    return importlib.util.find_spec("neuralfoil") is not None


def run_neuralfoil(
    geometry: AirfoilGeometry,
    xfoil: SectionPolar,
    n_crit: float,
    xtr_top: float,
    xtr_bottom: float,
    model_size: str = MODEL_SIZE,
) -> NeuralFoilComparison:
    """Evaluate NeuralFoil at the angles of an XFOIL polar.

    NeuralFoil is incompressible: lift and moment get the Prandtl-Glauert factor at the
    polar's Mach number, which differs from XFOIL's Karman-Tsien correction.

    Args:
        geometry: Section coordinates XFOIL analysed.
        xfoil: Converged XFOIL polar, which gives the angles, Reynolds and Mach numbers.
        n_crit: e^n transition exponent.
        xtr_top: Forced transition x/c on the upper surface; 1 leaves it free.
        xtr_bottom: Forced transition x/c on the lower surface; 1 leaves it free.
        model_size: NeuralFoil network size.

    Returns:
        The NeuralFoil polar and its RMS differences from XFOIL.

    Raises:
        ImportError: If ``neuralfoil`` is not installed.
    """
    import neuralfoil  # type: ignore[import-not-found, import-untyped, unused-ignore]

    aero = neuralfoil.get_aero_from_coordinates(
        np.column_stack((geometry.x, geometry.y)),
        alpha=np.asarray(xfoil.alpha),
        Re=xfoil.reynolds,
        n_crit=n_crit,
        xtr_upper=xtr_top,
        xtr_lower=xtr_bottom,
        model_size=model_size,
    )
    compressibility = 1.0 / np.sqrt(1.0 - xfoil.mach**2)
    cl = np.atleast_1d(aero["CL"]) * compressibility
    cd = np.atleast_1d(aero["CD"])
    cm = np.atleast_1d(aero["CM"]) * compressibility
    return NeuralFoilComparison(
        model_size=model_size,
        alpha=xfoil.alpha,
        cl=tuple(cl.tolist()),
        cd=tuple(cd.tolist()),
        cm=tuple(cm.tolist()),
        min_confidence=float(np.min(aero["analysis_confidence"])),
        cl_rms=float(np.sqrt(np.mean((cl - np.asarray(xfoil.cl)) ** 2))),
        cd_rms=float(np.sqrt(np.mean((cd - np.asarray(xfoil.cd)) ** 2))),
    )


def format_csv(comparison: NeuralFoilComparison) -> str:
    """CSV text of the NeuralFoil polar."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["alpha_deg", "cl", "cd", "cm"])
    writer.writerows(
        zip(comparison.alpha, comparison.cl, comparison.cd, comparison.cm, strict=True)
    )
    return buffer.getvalue()
