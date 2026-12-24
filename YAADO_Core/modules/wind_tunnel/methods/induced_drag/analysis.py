"""Induced drag of one wing of a vehicle, with the optimum load distribution."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, ClassVar

import numpy as np
from matplotlib.figure import Figure

from YAADO_Core.ComponentStore import WING_COMPONENTS
from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.Foundation.units import (
    Dimensionless,
    KilogramsPerCubicMeter,
    Meters,
    MetersPerSecond,
    Newtons,
    SquareMeters,
)
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.induced_drag.trefftz import (
    TrefftzSolution,
    minimum_induced_drag,
    wing_line,
)


@dataclass(frozen=True)
class TrefftzInducedDragResults(BaseAnalysisResults):
    """Minimum induced drag of a wing at one flight condition.

    Attributes:
        induced_drag: Minimum induced drag.
        span_efficiency_factor: K = 1 / e; C_Di = K * C_L^2 / (pi * AR).
        cl: Lift coefficient on the wing area span^2 / AR.
        cdi: Induced drag coefficient on the same area.
        lift: Required lift.
        wing_area: Reference area span^2 / AR.
        mach: Flight Mach number.
        span: Wing span.
        dihedral_deg: Wing dihedral.
        airspeed: True airspeed.
        density: Air density.
        wing_name: Vehicle component analyzed.
        assumptions: Conditions that limit how far the result can be trusted.
        solution: Load distribution.
    """

    induced_drag: Newtons
    span_efficiency_factor: Dimensionless
    cl: Dimensionless
    cdi: Dimensionless
    lift: Newtons
    wing_area: SquareMeters
    mach: Dimensionless
    span: Meters
    dihedral_deg: float
    airspeed: MetersPerSecond
    density: KilogramsPerCubicMeter
    wing_name: str
    assumptions: tuple[str, ...]
    solution: TrefftzSolution
    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("induced_drag", "span_efficiency_factor")


class TrefftzInducedDragAnalysis(BaseAnalysis[TrefftzInducedDragResults]):
    """Trefftz-plane optimum of one ``Wings`` component, optionally with winglets."""

    fidelity = FidelityLevel.LEVEL_1
    DEFAULT_AIRSPEED: ClassVar[MetersPerSecond] = 30.0
    CL_WARNING: ClassVar[Dimensionless] = 1.5
    MACH_WARNING: ClassVar[Dimensionless] = 0.3

    def _setup(self, vehicle: BaseVehicleConfig, **kwargs: Any) -> None:
        wings = vehicle.get_components_by_type(WING_COMPONENTS)
        if not wings:
            raise ValueError("The vehicle has no wing (Wings component).")
        name: str = kwargs.get("wing_name") or next(iter(wings))
        if name not in wings:
            raise ValueError(f"'{name}' is not a wing. Wings of this vehicle: {', '.join(wings)}.")
        self._wing_name = name
        self._wing = wings[name]
        lift: Newtons | None = kwargs.get("lift")
        if lift is None:
            if vehicle.total_mass is None:
                raise ValueError(
                    "Set Lift: the vehicle has no mass_properties.total_mass to take the "
                    "weight from."
                )
            lift = vehicle.total_mass * G0
        self._lift: Newtons = lift
        self._airspeed: MetersPerSecond = kwargs.get("airspeed", self.DEFAULT_AIRSPEED)
        self._altitude: Meters = kwargs.get("altitude", 0.0)
        self._winglet_height: Meters = kwargs.get("winglet_height", 0.0)
        self._bending_ratio: float | None = kwargs.get("root_bending_ratio")

    def _compute(self) -> TrefftzInducedDragResults:
        span = self._wing.span
        atmosphere = isa_atmosphere(self._altitude)
        density = atmosphere.density
        line = wing_line(
            span,
            sweep_deg=self._wing.sweep,
            winglet_height=self._winglet_height,
            dihedral_deg=self._wing.dihedral,
        )
        solution = minimum_induced_drag([line], self._lift, self._airspeed, density)
        limited = False
        if self._bending_ratio is not None:
            # Fraction of the root moment of one half of an elliptically loaded planar wing.
            # A limit: it only acts when the unconstrained optimum exceeds it.
            limit = self._bending_ratio * self._lift * span / (3.0 * math.pi)
            if solution.root_bending_moment_right > limit:
                limited = True
                solution = minimum_induced_drag(
                    [line], self._lift, self._airspeed, density, root_bending_moment=limit
                )
        area = span**2 / self._wing.aspect_ratio
        q_area = 0.5 * density * self._airspeed**2 * area
        cl = self._lift / q_area
        mach = self._airspeed / atmosphere.speed_of_sound
        assumptions = [
            f"Only '{self._wing_name}' carries lift: no tail, body or trim; no profile drag.",
        ]
        if self._bending_ratio is not None and not limited:
            assumptions.append(
                "The root bending limit is not reached, so it does not change the load."
            )
        if abs(cl) > self.CL_WARNING:
            assumptions.append(
                f"CL = {cl:.2f} is beyond what an unflapped wing reaches before stall: "
                "lower the lift or raise the airspeed."
            )
        if mach > self.MACH_WARNING:
            assumptions.append(f"Mach {mach:.2f}: the method is incompressible.")
        return TrefftzInducedDragResults(
            name=self.name,
            fidelity=self.fidelity,
            induced_drag=solution.induced_drag,
            span_efficiency_factor=solution.span_efficiency_factor,
            cl=cl,
            cdi=solution.induced_drag / q_area,
            lift=self._lift,
            wing_area=area,
            mach=mach,
            span=span,
            dihedral_deg=self._wing.dihedral,
            airspeed=self._airspeed,
            density=density,
            wing_name=self._wing_name,
            assumptions=tuple(assumptions),
            solution=solution,
        )


def plot_load_distribution(results: TrefftzInducedDragResults) -> Figure:
    """Plot the optimum circulation along the wing against the elliptic one.

    Args:
        results: Results of :class:`TrefftzInducedDragAnalysis`.

    Returns:
        Figure of circulation against the distance along the wake trace, winglets unrolled.
    """
    solution = results.solution
    y, z = np.array(solution.y), np.array(solution.z)
    trace = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(y), np.diff(z)))])
    trace -= 0.5 * trace[-1]
    half = results.span / 2.0
    stations = np.linspace(-half, half, 201)
    cos_dihedral = math.cos(math.radians(results.dihedral_deg))
    root = 4.0 * results.lift / (math.pi * results.density * results.airspeed * results.span)

    figure = Figure(figsize=(8.0, 4.5), layout="constrained")
    axes = figure.subplots()
    axes.plot(trace, solution.circulation, label="Minimum induced drag")
    axes.plot(
        stations / cos_dihedral,
        root * np.sqrt(1.0 - (stations / half) ** 2),
        "--",
        label="Elliptic planar wing, same lift",
    )
    if trace[-1] > 1.01 * half / cos_dihedral:
        for corner in (-half, half):
            axes.axvline(corner / cos_dihedral, color="grey", linewidth=0.8, linestyle=":")
    axes.set_xlabel("Distance along the wing and winglets from the centre [m]")
    axes.set_ylabel("Circulation [m$^2$/s]")
    axes.set_title(f"{results.wing_name}: K = {results.span_efficiency_factor:.3f}")
    axes.grid(True, alpha=0.3)
    axes.legend()
    return figure
