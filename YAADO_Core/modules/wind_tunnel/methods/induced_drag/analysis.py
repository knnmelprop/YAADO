"""Induced drag of one wing of a vehicle, with the optimum load distribution."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, ClassVar

from YAADO_Core.ComponentStore import Wings
from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.units import (
    Dimensionless,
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
        solution: Load distribution.
    """

    induced_drag: Newtons
    span_efficiency_factor: Dimensionless
    cl: Dimensionless
    cdi: Dimensionless
    lift: Newtons
    wing_area: SquareMeters
    solution: TrefftzSolution
    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("induced_drag", "span_efficiency_factor")


class TrefftzInducedDragAnalysis(BaseAnalysis[TrefftzInducedDragResults]):
    """Trefftz-plane optimum of one ``Wings`` component, optionally with winglets."""

    fidelity = FidelityLevel.LEVEL_1
    DEFAULT_LIFT: ClassVar[Newtons] = 1000.0
    DEFAULT_AIRSPEED: ClassVar[MetersPerSecond] = 30.0

    def _setup(self, vehicle: BaseVehicleConfig, **kwargs: Any) -> None:
        wings = vehicle.get_components_by_type((Wings,))
        if not wings:
            raise ValueError("The vehicle has no wing (Wings component).")
        name = kwargs.get("wing_name") or next(iter(wings))
        if name not in wings:
            raise ValueError(f"'{name}' is not a wing of this vehicle.")
        self._wing: Wings = wings[name]
        self._lift: Newtons = kwargs.get("lift", self.DEFAULT_LIFT)
        self._airspeed: MetersPerSecond = kwargs.get("airspeed", self.DEFAULT_AIRSPEED)
        self._altitude: Meters = kwargs.get("altitude", 0.0)
        self._winglet_height: Meters = kwargs.get("winglet_height", 0.0)
        self._bending_ratio: float | None = kwargs.get("root_bending_ratio")

    def _compute(self) -> TrefftzInducedDragResults:
        span = self._wing.span
        density = isa_atmosphere(self._altitude).density
        line = wing_line(
            span,
            sweep_deg=self._wing.sweep,
            winglet_height=self._winglet_height,
            dihedral_deg=self._wing.dihedral,
        )
        bending = None
        if self._bending_ratio is not None:
            # Fraction of the root moment of one half of an elliptically loaded planar wing.
            bending = self._bending_ratio * self._lift * span / (3.0 * math.pi)
        solution = minimum_induced_drag(
            [line], self._lift, self._airspeed, density, root_bending_moment=bending
        )
        area = span**2 / self._wing.aspect_ratio
        q_area = 0.5 * density * self._airspeed**2 * area
        return TrefftzInducedDragResults(
            name=self.name,
            fidelity=self.fidelity,
            induced_drag=solution.induced_drag,
            span_efficiency_factor=solution.span_efficiency_factor,
            cl=self._lift / q_area,
            cdi=solution.induced_drag / q_area,
            lift=self._lift,
            wing_area=area,
            solution=solution,
        )
