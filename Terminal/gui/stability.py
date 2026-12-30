"""Quick look at a vehicle's stability with AVL, while the user builds it in the Hangar."""

from __future__ import annotations

import threading

from Terminal.gui.errors import GuiError
from Terminal.gui.models import ControlEffect, Stability
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import AVLAnalysis

#: AVL runs in a process of its own. One at a time is enough: only the newest answer counts.
_ONE_RUN = threading.Lock()


def quick_stability(vehicle: BaseVehicleConfig) -> Stability:
    """Run AVL with its default settings, without a flight log.

    Args:
        vehicle: Vehicle with a body and at least one placed wing or fin set.

    Returns:
        Neutral point, static margin and derivatives. What depends on the center of gravity is
        None if the vehicle has none.

    Raises:
        GuiError: If AVL cannot model the vehicle.
    """
    analysis = AVLAnalysis()
    try:
        with _ONE_RUN:
            analysis.setup(vehicle, enable_logging=False)
            results = analysis.execute()
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
        raise GuiError(str(exc.args[0]) if exc.args else str(exc)) from exc

    has_cg = vehicle.mass_properties is not None

    def on_chord(x: float) -> float | None:
        """Place along the mean chord of the reference wing: 0 at its leading edge."""
        if vehicle.reference_wing is None:
            return None
        wing = vehicle.reference_wing[1]
        ahead = (wing.root_le_from_nose or 0.0) + wing.mean_chord_le_offset
        return (x - ahead) / wing.mean_aerodynamic_chord

    return Stability(
        mach=results.mach,
        alpha=results.alpha_design,
        reference_wing=results.reference_wing,
        ref_area=results.ref_area,
        ref_length=results.ref_length,
        ref_span=results.ref_span,
        cg=results.moment_origin_x if has_cg else None,
        neutral_point=results.neutral_point,
        static_margin=results.static_margin if has_cg else None,
        cg_on_chord=on_chord(results.moment_origin_x) if has_cg else None,
        neutral_point_on_chord=on_chord(results.neutral_point),
        cl_alpha=results.cl_alpha,
        cm_alpha=results.cm_alpha if has_cg else None,
        yaw_beta=results.yaw_beta if has_cg else None,
        roll_beta=results.roll_beta,
        alpha_trim=results.alpha_trim if has_cg else None,
        cl=results.cl_design,
        cd_induced=results.cd_induced_design,
        span_efficiency=results.span_efficiency,
        controls=[
            ControlEffect(
                name=control.name,
                roll_moment=control.roll_moment,
                pitch_moment=control.pitch_moment,
                yaw_moment=control.yaw_moment,
            )
            for control in results.controls
        ],
        assumptions=list(results.assumptions),
    )
