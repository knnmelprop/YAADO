"""XFOIL polars of a plain flap and the best deflection at each flight point."""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np

from YAADO_Core.ComponentStore import AERO_COMPONENTS
from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.units import Degrees, Dimensionless, PerRadian
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.containers import SectionPolar
from YAADO_Core.modules.wind_tunnel.methods.airfoil_screening.analysis import at_lift
from YAADO_Core.modules.wind_tunnel.methods.xfoil import xfoil_runner

if TYPE_CHECKING:
    from matplotlib.figure import Figure


@dataclass(frozen=True)
class FlapPolar:
    """XFOIL polar at one flap deflection.

    Attributes:
        deflection: Flap angle, positive trailing edge down.
        polar: Converged points.
    """

    deflection: Degrees
    polar: SectionPolar


@dataclass(frozen=True)
class FlightPoint:
    """Best deflection at one lift coefficient.

    Attributes:
        cl: Lift coefficient of the flight point.
        deflection: Deflection with the lowest drag, or None if none reaches ``cl``.
        alpha: Angle of attack there.
        cd: Drag there.
        cd_unflapped: Drag at zero deflection, or None if it does not reach ``cl``.
    """

    cl: Dimensionless
    deflection: Degrees | None
    alpha: Degrees | None
    cd: Dimensionless | None
    cd_unflapped: Dimensionless | None


@dataclass(frozen=True)
class FlapScheduleResults(BaseAnalysisResults):
    """Flap polars, the deflection schedule and the thin-airfoil cross-check.

    Attributes:
        airfoil: Section as given.
        flap_chord_ratio: Flap chord over section chord.
        reynolds: Chord Reynolds number.
        mach: Mach number.
        polars: One polar per deflection that converged, ascending in deflection.
        points: Best deflection at each flight point.
        flap_lift_slope_thin: Thin-airfoil lift change per radian of deflection.
        flap_lift_slope_xfoil: The same from XFOIL at zero angle of attack, or None.
        flap_effectiveness: XFOIL over thin-airfoil slope, or None.
        schedule: One line naming the best deflection at each flight point.
        assumptions: Conditions that limit how far the results can be trusted.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("flap_effectiveness",)

    airfoil: str
    flap_chord_ratio: Dimensionless
    reynolds: Dimensionless
    mach: Dimensionless
    polars: tuple[FlapPolar, ...]
    points: tuple[FlightPoint, ...]
    flap_lift_slope_thin: PerRadian
    flap_lift_slope_xfoil: PerRadian | None
    flap_effectiveness: Dimensionless | None
    schedule: str
    assumptions: tuple[str, ...]


def thin_airfoil_flap_slope(flap_chord_ratio: float) -> float:
    """Thin-airfoil ``dCL/d(delta)`` of a plain flap, per radian.

    Glauert's result ``2 (phi + sin phi)`` with ``phi = 2 asin(sqrt(E))``, close to
    ``8 sqrt(E)`` for a small flap.
    """
    phi = 2.0 * math.asin(math.sqrt(flap_chord_ratio))
    return 2.0 * (phi + math.sin(phi))


def _numbers(text: str, name: str) -> tuple[float, ...]:
    try:
        values = tuple(float(v) for v in text.split(",") if v.strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be comma-separated numbers, got {text!r}") from exc
    if not values:
        raise ValueError(f"{name} needs at least one number")
    return tuple(sorted(set(values)))


class FlapScheduleAnalysis(BaseAnalysis[FlapScheduleResults]):
    """Run XFOIL over flap deflections and pick the best one at each flight point.

    Example:
        analysis = FlapScheduleAnalysis()
        analysis.setup(vehicle, surface="main_wing", airfoil="NACA2412")
        schedule = analysis.execute().points
    """

    fidelity = FidelityLevel.LEVEL_1

    DEFAULT_FLAP_CHORD_RATIO: ClassVar[float] = 0.25
    DEFAULT_DEFLECTIONS: ClassVar[str] = "-5, 0, 5, 10, 15"
    DEFAULT_FLIGHT_CL: ClassVar[str] = "0.2, 0.5, 1.0"
    MAX_DEFLECTION_DEG: ClassVar[float] = 40.0
    MAX_DEFLECTIONS: ClassVar[int] = 15
    #: Deflections within this of zero give the XFOIL flap slope.
    LINEAR_DEFLECTION_DEG: ClassVar[float] = 10.0
    ALPHAS: ClassVar[tuple[float, ...]] = xfoil_runner.alpha_schedule(-8.0, 14.0, 0.5)

    def __init__(self, name: str = "flap_schedule") -> None:
        super().__init__(name)
        self._executable = ""
        self._airfoil = ""
        self._source = xfoil_runner.AirfoilSource(name="")
        self._ratio = self.DEFAULT_FLAP_CHORD_RATIO
        self._deflections: tuple[float, ...] = ()
        self._flight_cl: tuple[float, ...] = ()
        self._reynolds = 0.0
        self._mach = 0.0
        self._n_crit = 9.0
        self._trips = (1.0, 1.0)

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        surface: str | None = None,
        airfoil: str | None = None,
        flap_chord_ratio: float = DEFAULT_FLAP_CHORD_RATIO,
        deflections_deg: str = DEFAULT_DEFLECTIONS,
        flight_cl: str = DEFAULT_FLIGHT_CL,
        mach: float = xfoil_runner.XFOILAnalysis.DEFAULT_MACH,
        altitude_m: float = xfoil_runner.XFOILAnalysis.DEFAULT_ALTITUDE_M,
        n_crit: float = xfoil_runner.XFOILAnalysis.DEFAULT_N_CRIT,
        xtr_top: float = 1.0,
        xtr_bottom: float = 1.0,
        reynolds: float | None = None,
        **kwargs: Any,
    ) -> None:
        """Read the section, flap, deflections and flight points.

        Args:
            vehicle: Vehicle with at least one wing or fin set.
            surface: Surface that carries the flap; sets the section and chord.
            airfoil: NACA designation or coordinate file; defaults to the surface's.
            flap_chord_ratio: Flap chord over section chord.
            deflections_deg: Comma-separated flap angles, positive down; 0 is added.
            flight_cl: Comma-separated lift coefficients of the flight points.
            mach: Flight Mach number.
            altitude_m: ISA altitude [m].
            n_crit: e^n transition exponent.
            xtr_top: Forced transition x/c on the upper surface; 1 leaves it free.
            xtr_bottom: Forced transition x/c on the lower surface; 1 leaves it free.
            reynolds: Chord Reynolds number; defaults to the flight condition.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            RuntimeError: If XFOIL is missing.
            ValueError: If the surface or a setting is invalid.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        executable = xfoil_runner.xfoil_executable()
        if executable is None:
            raise RuntimeError(xfoil_runner.MISSING_MESSAGE)

        surfaces = vehicle.get_components_by_type(AERO_COMPONENTS)
        if surface is None:
            if len(surfaces) != 1:
                raise ValueError(
                    f"Vehicle '{vehicle.name}' has surfaces {sorted(surfaces)}: "
                    "pick one with surface=NAME"
                )
            surface = next(iter(surfaces))
        component = vehicle.get_component(surface, expected_type=AERO_COMPONENTS)
        airfoil = airfoil or component.section_airfoil
        if not airfoil:
            raise ValueError(f"Surface '{surface}' has no airfoil: set airfoil=NACA2412")

        if not 0.05 <= flap_chord_ratio <= 0.5:
            raise ValueError(f"flap_chord_ratio must be in [0.05, 0.5], got {flap_chord_ratio}")
        deflections = tuple(sorted({0.0, *_numbers(deflections_deg, "deflections_deg")}))
        if len(deflections) > self.MAX_DEFLECTIONS:
            raise ValueError(f"Give at most {self.MAX_DEFLECTIONS} deflections")
        if max(abs(d) for d in deflections) > self.MAX_DEFLECTION_DEG:
            raise ValueError(f"Deflections must lie within +-{self.MAX_DEFLECTION_DEG:g} deg")
        if not 0.0 <= mach <= xfoil_runner.XFOILAnalysis.MAX_MACH:
            raise ValueError(f"mach must be in [0, {xfoil_runner.XFOILAnalysis.MAX_MACH}]")
        if not 0.0 < n_crit <= 20.0:
            raise ValueError(f"n_crit must be in (0, 20], got {n_crit}")
        if not (0.0 < xtr_top <= 1.0 and 0.0 < xtr_bottom <= 1.0):
            raise ValueError(f"xtr_top and xtr_bottom must be in (0, 1], got {xtr_top}, {xtr_bottom}")

        if reynolds is None:
            chord = component.mean_aerodynamic_chord
            if chord is None:
                raise ValueError(f"Surface '{surface}' has no chord: set reynolds")
            atmosphere = isa_atmosphere(altitude_m)
            velocity = mach * atmosphere.speed_of_sound
            reynolds = atmosphere.density * velocity * chord / atmosphere.dynamic_viscosity
        if reynolds < xfoil_runner.XFOILAnalysis.MIN_REYNOLDS:
            raise ValueError(f"Reynolds number {reynolds:.3g} is too low: raise mach or set reynolds")

        self._executable = executable
        self._airfoil = airfoil
        self._source = xfoil_runner.resolve_airfoil(airfoil)
        self._ratio = flap_chord_ratio
        self._deflections = deflections
        self._flight_cl = _numbers(flight_cl, "flight_cl")
        self._reynolds = reynolds
        self._mach = mach
        self._n_crit = n_crit
        self._trips = (xtr_top, xtr_bottom)

    def _compute(self, **kwargs: Any) -> FlapScheduleResults:
        """One XFOIL polar per deflection, then the schedule."""
        polars: list[FlapPolar] = []
        failed: list[float] = []
        for deflection in self._deflections:
            geometry = xfoil_runner.paneled_geometry(
                self._executable,
                self._source,
                self.cancel_token,
                flap=(1.0 - self._ratio, deflection) if deflection else None,
            )
            source = xfoil_runner.AirfoilSource(
                name=geometry.name, coordinates=tuple(zip(geometry.x, geometry.y, strict=True))
            )
            try:
                run = xfoil_runner.run_xfoil(
                    self._executable,
                    source,
                    self._reynolds,
                    self._mach,
                    self._n_crit,
                    self.ALPHAS,
                    xfoil_runner.XFOILAnalysis.MAX_ITER,
                    xfoil_runner.XFOILAnalysis.TIMEOUT_S,
                    cancel_token=self.cancel_token,
                    xtr_top=self._trips[0],
                    xtr_bottom=self._trips[1],
                )
            except xfoil_runner.XfoilConvergenceError:
                failed.append(deflection)
                continue
            polars.append(FlapPolar(deflection, run.polar))

        points = tuple(_flight_point(polars, cl) for cl in self._flight_cl)
        thin = thin_airfoil_flap_slope(self._ratio)
        slope = _xfoil_flap_slope(polars, self.LINEAR_DEFLECTION_DEG)

        assumptions = [
            "Plain sealed flap on a 2-D section: no gap, hinge moment or 3-D effects.",
            "The best deflection is one of those listed, not interpolated between them.",
        ]
        if failed:
            assumptions.append(f"XFOIL did not converge at deflections {failed} deg.")
        unreached = [p.cl for p in points if p.deflection is None]
        if unreached:
            assumptions.append(f"No deflection reaches CL {unreached} between -8 and 14 deg.")

        schedule = " | ".join(
            f"CL {p.cl:g}: {p.deflection:+g} deg, CD {p.cd:.5f}"
            if p.deflection is not None
            else f"CL {p.cl:g}: not reached"
            for p in points
        )
        self.logger.info("Flap schedule (XFOIL): %s", schedule)
        return FlapScheduleResults(
            name=self.name,
            fidelity=self.fidelity,
            airfoil=self._airfoil,
            flap_chord_ratio=self._ratio,
            reynolds=self._reynolds,
            mach=self._mach,
            polars=tuple(polars),
            points=points,
            flap_lift_slope_thin=thin,
            flap_lift_slope_xfoil=slope,
            flap_effectiveness=None if slope is None else slope / thin,
            schedule=schedule,
            assumptions=tuple(assumptions),
        )

    def validate_results(self, results: FlapScheduleResults) -> bool:
        """Check that at least one polar converged with positive drag.

        Args:
            results: Results produced by :meth:`execute`.

        Returns:
            True if all checks pass.
        """
        return bool(results.polars) and all(cd > 0.0 for p in results.polars for cd in p.polar.cd)


def _flight_point(polars: list[FlapPolar], cl: float) -> FlightPoint:
    reached: list[tuple[float, float, float]] = []
    unflapped: float | None = None
    for flap in polars:
        point = at_lift(flap.polar.alpha, flap.polar.cl, flap.polar.cd, cl)
        if point is None:
            continue
        alpha, cd = point
        reached.append((cd, flap.deflection, alpha))
        if flap.deflection == 0.0:
            unflapped = cd
    if not reached:
        return FlightPoint(cl, None, None, None, None)
    cd, deflection, alpha = min(reached)
    return FlightPoint(cl, deflection, alpha, cd, unflapped)


def _xfoil_flap_slope(polars: list[FlapPolar], limit_deg: float) -> float | None:
    """Slope of CL at zero angle of attack against deflection, per radian."""
    samples = [
        (math.radians(p.deflection), float(np.interp(0.0, p.polar.alpha, p.polar.cl)))
        for p in polars
        if abs(p.deflection) <= limit_deg and p.polar.alpha[0] <= 0.0 <= p.polar.alpha[-1]
    ]
    if len(samples) < 2:
        return None
    angles, lifts = zip(*samples, strict=True)
    return float(np.polyfit(angles, lifts, 1)[0])


def format_csv(results: FlapScheduleResults) -> str:
    """CSV text of every polar point, one row per deflection and angle."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["deflection_deg", "alpha_deg", "cl", "cd", "cm"])
    for flap in results.polars:
        polar = flap.polar
        for row in zip(polar.alpha, polar.cl, polar.cd, polar.cm, strict=True):
            writer.writerow([flap.deflection, *row])
    return buffer.getvalue()


def plot_flap_schedule(results: FlapScheduleResults) -> Figure:
    """Lift and drag polars per deflection, with the chosen points marked."""
    import matplotlib.pyplot as plt

    fig, (ax_cl, ax_drag) = plt.subplots(1, 2, figsize=(11.0, 5.0))
    for flap in results.polars:
        label = f"flap {flap.deflection:+g} deg"
        ax_cl.plot(flap.polar.alpha, flap.polar.cl, label=label)
        ax_drag.plot(flap.polar.cd, flap.polar.cl, label=label)
    chosen = [p for p in results.points if p.cd is not None]
    ax_drag.plot(
        [p.cd for p in chosen], [p.cl for p in chosen], "ko", label="best at flight point"
    )
    ax_cl.set_xlabel("Angle of attack [deg]")
    ax_cl.set_ylabel("CL [-]")
    ax_drag.set_xlabel("CD [-]")
    ax_drag.set_ylabel("CL [-]")
    ax_drag.set_xlim(0.0, 0.04)
    ratio = results.flap_effectiveness
    fig.suptitle(
        f"{results.airfoil}, flap {results.flap_chord_ratio:.0%} chord, Re {results.reynolds:.3g} "
        "(XFOIL)" + ("" if ratio is None else f": {ratio:.0%} of thin-airfoil flap lift")
    )
    for ax in (ax_cl, ax_drag):
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=8)
    fig.tight_layout()
    return fig
