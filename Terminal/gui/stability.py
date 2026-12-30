"""Quick look at a vehicle's stability with AVL, while the user builds it in the Hangar."""

from __future__ import annotations

import io
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path

from Terminal.gui.errors import ConflictError, GuiError
from Terminal.gui.models import ControlEffect, Stability
from YAADO_Core.Foundation.cancellation import CancelToken, RunCancelledError
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import AVLAnalysis


@dataclass(frozen=True)
class AvlArchive:
    """AVL input files of a vehicle as a ZIP archive."""

    name: str
    content: bytes


def export_avl(vehicle: BaseVehicleConfig) -> AvlArchive:
    """Pack the deck, airfoil and body files of a vehicle, for AVL outside YAADO.

    Args:
        vehicle: Vehicle with a body and at least one placed wing or fin set.

    Raises:
        GuiError: If AVL cannot model the vehicle.
    """
    analysis = AVLAnalysis()
    archive = io.BytesIO()
    with tempfile.TemporaryDirectory(prefix="yaado_avl_") as name:
        folder = Path(name)
        try:
            analysis.setup(vehicle, enable_logging=False)
            deck = analysis.export(folder)
        except (KeyError, OSError, RuntimeError, TypeError, ValueError) as exc:
            raise GuiError(str(exc.args[0]) if exc.args else str(exc)) from exc
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as pack:
            for file in sorted(folder.iterdir()):
                pack.write(file, f"{deck.stem}_avl/{file.name}")
    return AvlArchive(name=f"{deck.stem}_avl.zip", content=archive.getvalue())


class StabilityDesk:
    """Quick AVL runs. Only the newest answer counts, so a request stops the one before it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._newest: dict[str, CancelToken] = {}

    def look_at(self, vehicle_id: str, vehicle: BaseVehicleConfig) -> Stability:
        """Run AVL on a vehicle, in place of an earlier run on it that has not ended.

        Args:
            vehicle_id: Id of the vehicle in the Hangar.
            vehicle: The vehicle as it is now.

        Raises:
            ConflictError: If a newer request for the same vehicle stopped this one.
            GuiError: If AVL cannot model the vehicle.
        """
        token = CancelToken()
        with self._lock:
            older = self._newest.get(vehicle_id)
            self._newest[vehicle_id] = token
        if older is not None:
            older.cancel()
        try:
            return quick_stability(vehicle, token)
        except RunCancelledError as exc:
            raise ConflictError("The vehicle changed while AVL was running.") from exc


def quick_stability(vehicle: BaseVehicleConfig, cancel_token: CancelToken | None = None) -> Stability:
    """Run AVL with its default settings, without a flight log.

    Args:
        vehicle: Vehicle with a body and at least one placed wing or fin set.
        cancel_token: Lets another thread stop the run.

    Returns:
        Neutral point, static margin and derivatives. What depends on the center of gravity is
        None if the vehicle has none.

    Raises:
        GuiError: If AVL cannot model the vehicle.
        RunCancelledError: If the run was stopped through its token.
    """
    analysis = AVLAnalysis()
    try:
        analysis.setup(vehicle, enable_logging=False, cancel_token=cancel_token)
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
