"""DATCOM-class supersonic static stability by component build-up.

An in-house build-up in the style of Missile DATCOM, not a wrapper around the
USAF Digital DATCOM program. All slopes refer to ``A_ref = pi d^2 / 4``.

Body: slender-body nose and shoulder terms, which do not depend on Mach number
(nose ``CN_alpha = 2 (d_base/d)^2`` with the CP for its shape). The viscous
cross-flow term grows with ``alpha^2`` and adds nothing to the slope at
``alpha = 0``.

Each fin set: the two exposed panels joined at the root form the exposed wing,
of aspect ratio ``AR = 2 s / c_mean``.

    a_2D      = 4 / beta,  beta = sqrt(M^2 - 1)            Ackeret section slope
    eta       = max(1/2, 1 - 1 / (2 beta AR))               Puckett rectangular tip loss
    CN_alpha  = K_fb * (N / 2) * a_2D * eta * A_panel / A_ref,  K_fb = 1 + R / (s + R)
    CP        = planform centroid, i.e. half the MAC at the MAC station

The slope is the supersonic slope of the Barrowman build-up; this method differs
by its supersonic fin CP and by staying in supersonic flow. The tip-loss factor
is exact for a rectangular wing with ``beta AR >= 1``; for swept or tapered
panels it is an approximation.

Wing-tail interference: a fin set that starts behind another loses lift in its
trailing vortices (NACA R-1307, see ``wing_tail_interference``). The loss is the
secant slope at ``WING_VORTEX_ALPHA_DEG``, with the vortex height from eq. (41),
and acts at the aft fin set's CP. Fin sets are taken to be in line.
"""

from __future__ import annotations

import csv
import io
import math
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np

if TYPE_CHECKING:
    from matplotlib.figure import Figure

from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.stability_control.containers import (
    ComponentContribution,
    DatcomFinSlope,
    DatcomStabilityResults,
    FinSetGeometry,
    RocketGeometry,
)
from YAADO_Core.modules.stability_control.methods.barrowman.barrowman_stability import (
    BarrowmanStabilityAnalysis,
    fin_body_factor,
    geometry_assumptions,
    geometry_from_vehicle,
    nose_cn_alpha_and_cp,
    supersonic_fin_cn_alpha,
    supersonic_tip_loss,
    transition_cn_alpha_and_cp,
)
from YAADO_Core.modules.stability_control.methods.datcom.wing_tail_interference import (
    vortex_lateral_fraction,
    wing_vortex_tail_cn_alpha,
)

#: Vortex lateral positions within this fraction of the aft fin tip get a warning.
WING_VORTEX_TIP_BAND = 0.1

#: Reference angle of attack of the wing-tail loss [deg]. The vortices stream back
#: along the free stream from the front trailing edge, so they sit above the aft
#: fins (NACA R-1307 eq. 41); at 0 deg they lie in the aft fin plane, where strip
#: theory is singular at the fin tips.
WING_VORTEX_ALPHA_DEG = 4.0

#: Lowest Mach number of the wind-tunnel models the loss was validated on (1.62).
#: Below it a vehicle with in-line fin sets is rejected: the loss is the product of
#: two slopes that grow as ``1/beta`` and outgrows the whole vehicle's lift.
WING_VORTEX_MIN_MACH = 1.6

#: Fin sets with more fins than this shed more than two lifting vortices.
WING_VORTEX_MAX_FIN_COUNT = 4


def datcom_fin_set(
    fins: FinSetGeometry, mach: float, body_radius: float, reference_area: float
) -> DatcomFinSlope:
    """Supersonic normal-force slope and CP of one fin set.

    The slope is the supersonic slope of the Barrowman build-up; the CP is the
    planform centroid instead of Barrowman's subsonic fin CP.

    Args:
        fins: Fin set geometry.
        mach: Freestream Mach number (> 1).
        body_radius: Body radius at the fins [m].
        reference_area: Area the slope refers to [m^2].

    Returns:
        The fin-set slope and its CP.

    Raises:
        ValueError: If ``mach <= 1``.
    """
    if mach <= 1.0:
        raise ValueError(f"The DATCOM-class method needs a supersonic Mach number, got {mach}")

    tip_loss = supersonic_tip_loss(fins, mach)
    floor = BarrowmanStabilityAnalysis.TIP_LOSS_FLOOR
    cr, ct = fins.root_chord, fins.tip_chord
    mac = (2.0 / 3.0) * (cr + ct - cr * ct / (cr + ct))
    y_mac = (fins.span / 3.0) * (cr + 2.0 * ct) / (cr + ct)
    return DatcomFinSlope(
        name=fins.name,
        slope_2d=4.0 / math.sqrt(mach**2 - 1.0),
        exposed_aspect_ratio=2.0 * fins.span / fins.mean_chord,
        tip_loss_factor=max(floor, tip_loss),
        tip_loss_limited=tip_loss < floor,
        cn_alpha=supersonic_fin_cn_alpha(fins, body_radius, reference_area, mach),
        x_cp=fins.root_le_x + y_mac * math.tan(math.radians(fins.sweep)) + 0.5 * mac,
    )


def _wing_vortex_pairs(geometry: RocketGeometry) -> list[tuple[int, int]]:
    """Index pairs ``(front, aft)`` of fin sets where ``aft`` starts behind ``front`` ends."""
    sets = geometry.fin_sets
    return [
        (j, k)
        for k in range(len(sets))
        for j in range(k)
        if sets[k].root_le_x >= sets[j].root_le_x + sets[j].root_chord
    ]


def wing_vortex_contributions(
    geometry: RocketGeometry, fin_sets: tuple[DatcomFinSlope, ...]
) -> tuple[ComponentContribution, ...]:
    """Lift each fin set loses in the trailing vortices of every fin set ahead of it.

    NACA R-1307, as the secant slope at ``WING_VORTEX_ALPHA_DEG``: the fin sets are
    taken to be in line (same roll angle). The loss acts at the aft fin set's CP and
    is named ``"<aft> in <front> vortices"``.

    Raises:
        ValueError: If a fin set of a pair has more than ``WING_VORTEX_MAX_FIN_COUNT`` fins.
    """
    r = geometry.body_radius
    sin_alpha = math.sin(math.radians(WING_VORTEX_ALPHA_DEG))
    contributions = []
    for j, k in _wing_vortex_pairs(geometry):
        front, aft = geometry.fin_sets[j], geometry.fin_sets[k]
        for fins in (front, aft):
            if fins.count > WING_VORTEX_MAX_FIN_COUNT:
                raise ValueError(
                    f"Fin set '{fins.name}' has {fins.count} fins. The wing-tail interference "
                    f"between '{front.name}' and '{aft.name}' models one lifting pair of panels "
                    f"and is defined for at most {WING_VORTEX_MAX_FIN_COUNT} fins per set."
                )
        vortex_height = (fin_sets[k].x_cp - (front.root_le_x + front.root_chord)) * sin_alpha
        cn_alpha = wing_vortex_tail_cn_alpha(
            wing_cn_alpha_alone=fin_sets[j].cn_alpha / fin_body_factor(front.span, r),
            wing_span=front.span,
            tail_cn_alpha_alone=fin_sets[k].cn_alpha / fin_body_factor(aft.span, r),
            tail_span=aft.span,
            tail_taper=aft.tip_chord / aft.root_chord,
            body_radius=r,
            reference_area=geometry.reference_area,
            vortex_height=vortex_height,
        )
        contributions.append(
            ComponentContribution(f"{aft.name} in {front.name} vortices", cn_alpha, fin_sets[k].x_cp)
        )
    return tuple(contributions)


def wing_vortex_assumptions(geometry: RocketGeometry) -> list[str]:
    """Warnings for the wing-vortex terms of a build-up."""
    r = geometry.body_radius
    notes = []
    for j, k in _wing_vortex_pairs(geometry):
        front, aft = geometry.fin_sets[j], geometry.fin_sets[k]
        notes.append(
            f"Fin set '{aft.name}' flies in the trailing vortices of '{front.name}' (NACA R-1307): "
            "the two sets are taken to be in line (same roll angle), and the loss is the secant "
            f"slope at alpha = {WING_VORTEX_ALPHA_DEG:g} deg."
        )
        f_over_s = (r + vortex_lateral_fraction(r / (r + front.span)) * front.span) / (r + aft.span)
        if abs(f_over_s - 1.0) < WING_VORTEX_TIP_BAND:
            notes.append(
                f"The '{front.name}' vortices pass near the '{aft.name}' tips (f/s = "
                f"{f_over_s:.2f}), where strip theory is least accurate and the lift lost there "
                "depends strongly on the vortex height and so on the angle of attack: treat the "
                "CP as approximate."
            )
    return notes


def datcom_build_up(
    geometry: RocketGeometry, mach: float
) -> tuple[tuple[DatcomFinSlope, ...], tuple[ComponentContribution, ...]]:
    """Fin-set slopes and the whole-vehicle build-up at one Mach number."""
    fin_sets = tuple(
        datcom_fin_set(f, mach, geometry.body_radius, geometry.reference_area)
        for f in geometry.fin_sets
    )
    cn_nose, x_nose = nose_cn_alpha_and_cp(geometry)
    components = [ComponentContribution("nose", cn_nose, x_nose)]
    cn_shoulder, x_shoulder = transition_cn_alpha_and_cp(geometry)
    if cn_shoulder > 0.0:
        components.append(ComponentContribution("shoulder", cn_shoulder, x_shoulder))
    components.extend(ComponentContribution(f.name, f.cn_alpha, f.x_cp) for f in fin_sets)
    components.extend(wing_vortex_contributions(geometry, fin_sets))
    return fin_sets, tuple(components)


def total_cp(components: tuple[ComponentContribution, ...]) -> tuple[float, float]:
    """Total slope and slope-weighted CP of a build-up."""
    cn_alpha = sum(c.cn_alpha for c in components)
    return cn_alpha, sum(c.cn_alpha * c.x_cp for c in components) / cn_alpha


def min_mach(geometry: RocketGeometry) -> float:
    """Lowest Mach number of the CP sweep for this geometry."""
    if _wing_vortex_pairs(geometry):
        return max(DatcomStabilityAnalysis.SWEEP_MACH_MIN, WING_VORTEX_MIN_MACH)
    return DatcomStabilityAnalysis.SWEEP_MACH_MIN


def run_mach_sweep(geometry: RocketGeometry, mach_max: float) -> list[tuple[float, float, float]]:
    """Total slope and CP from the lowest Mach number the vehicle allows to ``mach_max``.

    The sweep starts at ``SWEEP_MACH_MIN``, or at ``WING_VORTEX_MIN_MACH`` for a
    vehicle with in-line fin sets.

    Returns:
        ``(mach, cn_alpha, x_cp)`` per point.
    """
    machs = np.linspace(min_mach(geometry), mach_max, DatcomStabilityAnalysis.SWEEP_POINTS)
    points = []
    for m in machs:
        cn_alpha, x_cp = total_cp(datcom_build_up(geometry, float(m))[1])
        points.append((float(m), cn_alpha, x_cp))
    return points


def format_mach_sweep_csv(points: list[tuple[float, float, float]], geometry: RocketGeometry) -> str:
    """CSV text of the Mach sweep, with the static margin at the geometry's CG."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["mach", "cn_alpha_total_per_rad", "x_cp_m", "static_margin_cal"])
    writer.writerows(
        (m, cn, x, (x - geometry.cg_from_nose) / geometry.d_ref) for m, cn, x in points
    )
    return buffer.getvalue()


def plot_cp_vs_mach(points: list[tuple[float, float, float]], geometry: RocketGeometry) -> Figure:
    """Plot the supersonic CP and static margin against Mach number.

    Args:
        points: Output of :func:`run_mach_sweep`.
        geometry: Geometry the sweep used.

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt

    machs = [p[0] for p in points]
    cps = [p[2] for p in points]
    fig, (ax_cp, ax_sm) = plt.subplots(2, 1, figsize=(8.0, 7.0), sharex=True)

    ax_cp.plot(machs, cps, color="tab:blue", lw=2.0, label="CP")
    ax_cp.axhline(geometry.cg_from_nose, color="tab:red", ls="--", label="CG")
    ax_cp.set_ylim(0.0, geometry.total_length)
    ax_cp.invert_yaxis()
    ax_cp.set_ylabel("Position from nose tip [m]")
    ax_cp.set_title("Center of pressure and center of gravity")
    ax_cp.legend(loc="best", fontsize=8)

    ax_sm.plot(machs, [(x - geometry.cg_from_nose) / geometry.d_ref for x in cps], color="tab:green", lw=2.0)
    ax_sm.axhline(0.0, color="k", lw=0.8)
    ax_sm.set_xlabel("Mach number [-]")
    ax_sm.set_ylabel("Static margin [cal]")
    ax_sm.set_title("Static margin (positive is stable)")

    for ax in (ax_cp, ax_sm):
        ax.grid(True, alpha=0.3)
    fig.tight_layout()
    return fig


class DatcomStabilityAnalysis(BaseAnalysis[DatcomStabilityResults]):
    """DATCOM-class supersonic CP and static margin at one Mach number.

    Example:
        analysis = DatcomStabilityAnalysis()
        analysis.setup(vehicle, mach=2.5)
        results = analysis.execute()
        stable = results.static_margin > 0.0
    """

    fidelity = FidelityLevel.LEVEL_1

    DEFAULT_MACH: ClassVar[float] = 2.0

    #: Below this Mach number linear supersonic theory is poor [-].
    MIN_RELIABLE_MACH: ClassVar[float] = 1.2

    #: Design rule: static margin of at least this fraction of the body length.
    SM_REQUIRED_LENGTH_FRACTION: ClassVar[float] = 0.10

    #: Mach sweep for the CP-vs-Mach figure.
    SWEEP_MACH_MIN: ClassVar[float] = 1.2
    SWEEP_MACH_MAX: ClassVar[float] = 3.0
    SWEEP_POINTS: ClassVar[int] = 37

    def __init__(self, name: str = "datcom_class_stability") -> None:
        super().__init__(name)
        self._geometry: RocketGeometry | None = None
        self._mach = self.DEFAULT_MACH
        self._sm_required = 0.0
        self._assumptions: tuple[str, ...] = ()

    @property
    def geometry(self) -> RocketGeometry:
        """Geometry bound by :meth:`setup`.

        Raises:
            RuntimeError: Before :meth:`setup`.
        """
        if self._geometry is None:
            raise RuntimeError(f"Analysis '{self.name}' has not been setup yet.")
        return self._geometry

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        body_name: str | None = None,
        mach: float = DEFAULT_MACH,
        cg_from_nose: float | None = None,
        sm_required: float | None = None,
        **kwargs: Any,
    ) -> None:
        """Resolve the geometry and the evaluation settings.

        Args:
            vehicle: Vehicle with one axisymmetric body and at least one fin set.
            body_name: Body to use if the vehicle has more than one.
            mach: Evaluation Mach number (> 1).
            cg_from_nose: Center of gravity [m]. Defaults to the vehicle's.
            sm_required: Required static margin [cal]. Defaults to
                ``SM_REQUIRED_LENGTH_FRACTION`` of the body length.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            ValueError: If ``mach <= 1``, if the vehicle has fin sets one behind the other
                and ``mach < WING_VORTEX_MIN_MACH``, or if the vehicle lacks what the
                method needs.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        if mach <= 1.0:
            raise ValueError(f"The DATCOM-class method needs a supersonic Mach number, got {mach}")

        geometry = geometry_from_vehicle(vehicle, body_name=body_name, cg_from_nose=cg_from_nose)
        if mach < WING_VORTEX_MIN_MACH and _wing_vortex_pairs(geometry):
            raise ValueError(
                f"Mach {mach:g} is below {WING_VORTEX_MIN_MACH:g}, the lowest Mach number the "
                "wing-tail interference is valid for. This vehicle has fin sets one behind the "
                "other: run it at Mach >= "
                f"{WING_VORTEX_MIN_MACH:g}, or check this Mach number with SU2."
            )
        assumptions = geometry_assumptions(vehicle, geometry)
        if mach < self.MIN_RELIABLE_MACH:
            assumptions.append(
                f"Mach {mach:g} is below {self.MIN_RELIABLE_MACH:g}: linear supersonic theory "
                "is poor close to Mach 1."
            )
        assumptions.extend(wing_vortex_assumptions(geometry))
        for fin in datcom_build_up(geometry, mach)[0]:
            if fin.tip_loss_limited:
                assumptions.append(
                    f"Fin set '{fin.name}': beta * AR < 1, so the tip-loss factor is held at "
                    f"{fin.tip_loss_factor:g} and its slope is approximate."
                )

        self._geometry = geometry
        self._mach = mach
        self._sm_required = (
            self.SM_REQUIRED_LENGTH_FRACTION * geometry.fineness_ratio
            if sm_required is None
            else sm_required
        )
        self._assumptions = tuple(assumptions)
        self.logger.info(
            "Configured DATCOM-class stability for vehicle '%s' (M=%.2f, CG=%.3f m)",
            vehicle.name,
            mach,
            geometry.cg_from_nose,
        )
        for assumption in self._assumptions:
            self.logger.warning(assumption)

    def _compute(self, **kwargs: Any) -> DatcomStabilityResults:
        """Evaluate the build-up at the evaluation Mach number."""
        geometry = self.geometry
        fin_sets, components = datcom_build_up(geometry, self._mach)
        cn_alpha, cp = total_cp(components)
        static_margin = (cp - geometry.cg_from_nose) / geometry.d_ref
        results = DatcomStabilityResults(
            name=self.name,
            fidelity=self.fidelity,
            geometry=geometry,
            mach=self._mach,
            fin_sets=fin_sets,
            components=components,
            cn_alpha=cn_alpha,
            cp=cp,
            cg=geometry.cg_from_nose,
            static_margin=static_margin,
            sm_required=self._sm_required,
            margin=static_margin - self._sm_required,
            assumptions=self._assumptions,
        )
        self.logger.info(
            "CN_alpha=%.3f /rad, CP=%.3f m, CG=%.3f m, static margin=%.2f cal (required %.2f)",
            results.cn_alpha,
            results.cp,
            results.cg,
            results.static_margin,
            results.sm_required,
        )
        return results

    def validate_results(self, results: DatcomStabilityResults) -> bool:
        """Check that the slopes are positive and the CP lies on the vehicle.

        Args:
            results: Results produced by :meth:`execute`.

        Returns:
            True if all checks pass.
        """
        if not all(math.isfinite(value) for value in results.scalars().values()):
            return False
        if any(f.cn_alpha < 0.0 for f in results.fin_sets) or results.cn_alpha <= 0.0:
            return False
        aft_end = max(
            results.geometry.total_length,
            *(f.root_le_x + f.sweep_length + f.tip_chord for f in results.geometry.fin_sets),
        )
        return 0.0 <= results.cp <= aft_end
