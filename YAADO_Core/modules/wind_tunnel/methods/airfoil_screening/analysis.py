"""Rank candidate airfoils with NeuralFoil, then recompute the best ones with XFOIL."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np

from YAADO_Core.ComponentStore import AERO_COMPONENTS
from YAADO_Core.Foundation.analysis_base import (
    BaseAnalysis,
    BaseAnalysisResults,
    FidelityLevel,
)
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.units import Degrees, Dimensionless
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.xfoil import (
    neuralfoil_comparison,
    xfoil_runner,
)

if TYPE_CHECKING:
    from matplotlib.figure import Figure


@dataclass(frozen=True)
class ScreenedAirfoil:
    """One candidate, with the drag each tool gives at the design lift coefficient.

    Attributes:
        airfoil: Candidate as given.
        cd_neuralfoil: NeuralFoil drag, or None if it does not reach the design lift.
        alpha_neuralfoil: NeuralFoil angle at the design lift.
        confidence: Smallest NeuralFoil ``analysis_confidence`` over the sweep.
        checked: Whether XFOIL recomputed this candidate.
        cd_xfoil: XFOIL drag, or None if unchecked, unconverged or short of the lift.
        alpha_xfoil: XFOIL angle at the design lift.
    """

    airfoil: str
    cd_neuralfoil: Dimensionless | None
    alpha_neuralfoil: Degrees | None
    confidence: Dimensionless
    checked: bool = False
    cd_xfoil: Dimensionless | None = None
    alpha_xfoil: Degrees | None = None

    @property
    def source(self) -> str:
        """The tool behind the number that ranks this candidate."""
        if self.cd_xfoil is not None:
            return "XFOIL"
        return "NeuralFoil only (XFOIL failed)" if self.checked else "NeuralFoil only"


@dataclass(frozen=True)
class AirfoilScreeningResults(BaseAnalysisResults):
    """Candidates ranked by drag at the design lift coefficient.

    Attributes:
        design_cl: Lift coefficient of the comparison.
        reynolds: Chord Reynolds number.
        mach: Flight Mach number.
        n_crit: e^n transition exponent.
        candidates: XFOIL-confirmed candidates first, each group by ascending drag.
        best_airfoil: Lowest XFOIL drag, or None if XFOIL confirmed none.
        best_cd_xfoil: XFOIL drag of ``best_airfoil``.
        best_cd_neuralfoil: NeuralFoil drag of ``best_airfoil``.
        best_alpha: XFOIL angle of ``best_airfoil`` at the design lift.
        ranking: One line naming each candidate, its drag and the tool.
        assumptions: Conditions that limit how far the results can be trusted.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("best_cd_xfoil",)

    design_cl: Dimensionless
    reynolds: Dimensionless
    mach: Dimensionless
    n_crit: Dimensionless
    candidates: tuple[ScreenedAirfoil, ...]
    best_airfoil: str | None
    best_cd_xfoil: Dimensionless | None
    best_cd_neuralfoil: Dimensionless | None
    best_alpha: Degrees | None
    ranking: str
    assumptions: tuple[str, ...]


def at_lift(
    alpha: tuple[float, ...], cl: tuple[float, ...], cd: tuple[float, ...], target: float
) -> tuple[float, float] | None:
    """Angle and drag where the lift first rises through ``target``, or None."""
    for i in range(len(cl) - 1):
        if cl[i] <= target <= cl[i + 1] and cl[i + 1] > cl[i]:
            t = (target - cl[i]) / (cl[i + 1] - cl[i])
            return alpha[i] + t * (alpha[i + 1] - alpha[i]), cd[i] + t * (cd[i + 1] - cd[i])
    return None


def _rank(candidate: ScreenedAirfoil) -> tuple[int, float]:
    if candidate.cd_xfoil is not None:
        return 0, candidate.cd_xfoil
    if candidate.cd_neuralfoil is not None:
        return 1, candidate.cd_neuralfoil
    return 2, 0.0


class AirfoilScreeningAnalysis(BaseAnalysis[AirfoilScreeningResults]):
    """Screen airfoils with NeuralFoil and confirm the best ones with XFOIL.

    Example:
        analysis = AirfoilScreeningAnalysis()
        analysis.setup(vehicle, surface="main_wing", design_cl=0.5)
        best = analysis.execute().best_airfoil
    """

    fidelity = FidelityLevel.LEVEL_1

    DEFAULT_AIRFOILS: ClassVar[str] = "NACA0012, NACA2412, NACA4412, NACA23012, NACA4415"
    DEFAULT_DESIGN_CL: ClassVar[float] = 0.5
    DEFAULT_TOP_N: ClassVar[int] = 3
    MAX_CANDIDATES: ClassVar[int] = 50
    ALPHAS: ClassVar[tuple[float, ...]] = xfoil_runner.alpha_schedule(-4.0, 14.0, 0.5)

    def __init__(self, name: str = "airfoil_screening") -> None:
        super().__init__(name)
        self._executable = ""
        self._sources: tuple[tuple[str, xfoil_runner.AirfoilSource], ...] = ()
        self._design_cl = self.DEFAULT_DESIGN_CL
        self._top_n = self.DEFAULT_TOP_N
        self._reynolds = 0.0
        self._mach = 0.0
        self._n_crit = 9.0
        self._trips = (1.0, 1.0)

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        surface: str | None = None,
        airfoils: str = DEFAULT_AIRFOILS,
        design_cl: float = DEFAULT_DESIGN_CL,
        top_n: int = DEFAULT_TOP_N,
        mach: float = xfoil_runner.XFOILAnalysis.DEFAULT_MACH,
        altitude_m: float = xfoil_runner.XFOILAnalysis.DEFAULT_ALTITUDE_M,
        n_crit: float = xfoil_runner.XFOILAnalysis.DEFAULT_N_CRIT,
        xtr_top: float = 1.0,
        xtr_bottom: float = 1.0,
        reynolds: float | None = None,
        **kwargs: Any,
    ) -> None:
        """Read the candidates and the flight condition.

        Args:
            vehicle: Vehicle with at least one wing or fin set.
            surface: Surface whose mean chord sets the Reynolds number.
            airfoils: Comma-separated NACA designations or coordinate files.
            design_cl: Lift coefficient at which drag is compared.
            top_n: Candidates XFOIL recomputes.
            mach: Flight Mach number.
            altitude_m: ISA altitude [m].
            n_crit: e^n transition exponent.
            xtr_top: Forced transition x/c on the upper surface; 1 leaves it free.
            xtr_bottom: Forced transition x/c on the lower surface; 1 leaves it free.
            reynolds: Chord Reynolds number; defaults to the flight condition.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            RuntimeError: If XFOIL or NeuralFoil is missing.
            ValueError: If a setting or candidate is invalid.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        executable = xfoil_runner.xfoil_executable()
        if executable is None:
            raise RuntimeError(xfoil_runner.MISSING_MESSAGE)
        if not neuralfoil_comparison.neuralfoil_installed():
            raise RuntimeError(neuralfoil_comparison.MISSING_MESSAGE)

        names = [n.strip() for n in airfoils.split(",") if n.strip()]
        if not 0 < len(names) <= self.MAX_CANDIDATES:
            raise ValueError(f"Give 1 to {self.MAX_CANDIDATES} airfoils, got {len(names)}")
        if top_n < 1:
            raise ValueError(f"top_n must be at least 1, got {top_n}")
        if not 0.0 <= mach <= xfoil_runner.XFOILAnalysis.MAX_MACH:
            raise ValueError(f"mach must be in [0, {xfoil_runner.XFOILAnalysis.MAX_MACH}]")
        if not 0.0 < n_crit <= 20.0:
            raise ValueError(f"n_crit must be in (0, 20], got {n_crit}")
        if not (0.0 < xtr_top <= 1.0 and 0.0 < xtr_bottom <= 1.0):
            raise ValueError(f"xtr_top and xtr_bottom must be in (0, 1], got {xtr_top}, {xtr_bottom}")

        if reynolds is None:
            surfaces = vehicle.get_components_by_type(AERO_COMPONENTS)
            if surface is None:
                if len(surfaces) != 1:
                    raise ValueError(
                        f"Vehicle '{vehicle.name}' has surfaces {sorted(surfaces)}: "
                        "pick one with surface=NAME, or set reynolds"
                    )
                surface = next(iter(surfaces))
            chord = vehicle.get_component(surface, expected_type=AERO_COMPONENTS).mean_aerodynamic_chord
            if chord is None:
                raise ValueError(f"Surface '{surface}' has no chord: set reynolds")
            atmosphere = isa_atmosphere(altitude_m)
            velocity = mach * atmosphere.speed_of_sound
            reynolds = atmosphere.density * velocity * chord / atmosphere.dynamic_viscosity
        if reynolds < xfoil_runner.XFOILAnalysis.MIN_REYNOLDS:
            raise ValueError(f"Reynolds number {reynolds:.3g} is too low: raise mach or set reynolds")

        self._executable = executable
        self._sources = tuple((n, xfoil_runner.resolve_airfoil(n)) for n in names)
        self._design_cl = design_cl
        self._top_n = top_n
        self._reynolds = reynolds
        self._mach = mach
        self._n_crit = n_crit
        self._trips = (xtr_top, xtr_bottom)

    def _compute(self, **kwargs: Any) -> AirfoilScreeningResults:
        """Screen every candidate, then recompute the best ones."""
        screened: list[ScreenedAirfoil] = []
        for name, source in self._sources:
            geometry = xfoil_runner.paneled_geometry(self._executable, source, self.cancel_token)
            polar = neuralfoil_comparison.neuralfoil_polar(
                geometry, self.ALPHAS, self._reynolds, self._mach, self._n_crit, *self._trips
            )
            point = at_lift(self.ALPHAS, polar.cl, polar.cd, self._design_cl)
            alpha, cd = point if point else (None, None)
            screened.append(ScreenedAirfoil(name, cd, alpha, polar.min_confidence))

        screened.sort(key=_rank)
        sources = dict(self._sources)
        for i, candidate in enumerate(screened[: self._top_n]):
            if candidate.cd_neuralfoil is None:
                continue
            screened[i] = self._check(candidate, sources[candidate.airfoil])
        screened.sort(key=_rank)

        assumptions = [
            "Only the XFOIL-checked candidates are confirmed; the others rest on NeuralFoil."
        ]
        short = [c.airfoil for c in screened if c.cd_neuralfoil is None]
        if short:
            assumptions.append(f"Design CL not reached between -4 and 14 deg: {', '.join(short)}.")
        unsure = [c.airfoil for c in screened if c.confidence < neuralfoil_comparison.LOW_CONFIDENCE]
        if unsure:
            assumptions.append(f"Low NeuralFoil confidence: {', '.join(unsure)}.")

        best = screened[0] if screened[0].cd_xfoil is not None else None
        ranking = " | ".join(
            f"{i}. {c.airfoil} "
            + (
                f"CD {c.cd_xfoil if c.cd_xfoil is not None else c.cd_neuralfoil:.5f} ({c.source})"
                if c.cd_neuralfoil is not None or c.cd_xfoil is not None
                else "design CL not reached"
            )
            for i, c in enumerate(screened, 1)
        )
        self.logger.info("Screening: %s", ranking)
        return AirfoilScreeningResults(
            name=self.name,
            fidelity=self.fidelity,
            design_cl=self._design_cl,
            reynolds=self._reynolds,
            mach=self._mach,
            n_crit=self._n_crit,
            candidates=tuple(screened),
            best_airfoil=best.airfoil if best else None,
            best_cd_xfoil=best.cd_xfoil if best else None,
            best_cd_neuralfoil=best.cd_neuralfoil if best else None,
            best_alpha=best.alpha_xfoil if best else None,
            ranking=ranking,
            assumptions=tuple(assumptions),
        )

    def _check(
        self, candidate: ScreenedAirfoil, source: xfoil_runner.AirfoilSource
    ) -> ScreenedAirfoil:
        """Recompute one candidate with XFOIL."""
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
            return replace(candidate, checked=True)
        point = at_lift(run.polar.alpha, run.polar.cl, run.polar.cd, self._design_cl)
        alpha, cd = point if point else (None, None)
        return replace(candidate, checked=True, cd_xfoil=cd, alpha_xfoil=alpha)

    def validate_results(self, results: AirfoilScreeningResults) -> bool:
        """Check that every reported drag is positive.

        Args:
            results: Results produced by :meth:`execute`.

        Returns:
            True if all checks pass.
        """
        drags = [cd for c in results.candidates for cd in (c.cd_neuralfoil, c.cd_xfoil)]
        return bool(results.candidates) and all(cd > 0.0 for cd in drags if cd is not None)


def format_csv(results: AirfoilScreeningResults) -> str:
    """CSV text of the ranking."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["rank", "airfoil", "source", "cd_neuralfoil", "cd_xfoil",
         "alpha_neuralfoil_deg", "alpha_xfoil_deg", "neuralfoil_confidence"]
    )  # fmt: skip
    for rank, c in enumerate(results.candidates, 1):
        writer.writerow(
            [rank, c.airfoil, c.source, c.cd_neuralfoil, c.cd_xfoil,
             c.alpha_neuralfoil, c.alpha_xfoil, c.confidence]
        )  # fmt: skip
    return buffer.getvalue()


def plot_screening(results: AirfoilScreeningResults) -> Figure:
    """Bar chart of drag at the design lift, one colour per tool."""
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(10.0, 1.6 + 0.6 * len(results.candidates)))
    rows = np.arange(len(results.candidates))
    nan = float("nan")
    for offset, label, color, values in (
        (-0.2, "NeuralFoil (screening)", "tab:orange", [c.cd_neuralfoil for c in results.candidates]),
        (0.2, "XFOIL (check)", "tab:blue", [c.cd_xfoil for c in results.candidates]),
    ):
        ax.barh(rows + offset, [nan if v is None else v for v in values], 0.4, label=label, color=color)
    ax.set_yticks(rows, [c.airfoil for c in results.candidates])
    ax.invert_yaxis()
    ax.set_xlabel("CD at design CL [-]")
    ax.set_title(
        f"CL {results.design_cl:g}, Re {results.reynolds:.3g}, M {results.mach:g}, "
        f"Ncrit {results.n_crit:g}"
    )
    ax.grid(True, axis="x", alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    return fig
