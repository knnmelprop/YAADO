"""Barrowman static stability of a slender finned rocket.

Component build-up of the normal-force-curve slope ``CN_alpha`` and the center of
pressure (CP), after Barrowman and Barrowman, *The Theoretical Prediction of the
Center of Pressure*, NARAM-8, 1966:

    nose        CN_alpha = 2 * (d_base / d_ref)^2,   CP = k_nose * L_nose
    transition  CN_alpha = 2 * (1 - (d_base / d_ref)^2),
                CP = L_nose + L_t (d_base + 2 d_ref) / (3 (d_base + d_ref))
    fins        CN_alpha = K_fb * 4 N (s/d)^2 / (1 + sqrt(1 + (2 beta l_F / (C_r + C_t))^2))
                K_fb = 1 + R / (s + R), l_F = length of the fin mid-chord line,
                beta = sqrt(1 - M^2) (Diederich, as in OpenRocket; 1 at Mach 0)

Every fin set of the vehicle contributes, so canards and mid-body wings shift the
CP forward. Only the fin slope depends on Mach. Above Mach 1.5 it is the linear
supersonic slope with Puckett tip loss; between Mach 0.8 and 1.5 a linear bridge.
The method is validated for subsonic flight; supersonic values are estimates.
"""

from __future__ import annotations

import csv
import io
import math
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np

if TYPE_CHECKING:
    from matplotlib.figure import Figure

from YAADO_Core.ComponentStore import AERO_COMPONENTS, FIN_COMPONENTS
from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.stability_control.containers import (
    BarrowmanStabilityResults,
    ComponentContribution,
    FinSetGeometry,
    NoseType,
    RocketGeometry,
    StabilityResult,
)

#: Name of the body part between the nose and the cylinder in a build-up.
TRANSITION = "transition"


def geometry_from_vehicle(
    vehicle: BaseVehicleConfig,
    *,
    body_name: str | None = None,
    cg_from_nose: float | None = None,
) -> RocketGeometry:
    """Build the Barrowman geometry from a vehicle configuration.

    Every fin set takes part. A fin set without ``root_le_from_nose`` sits flush
    with the aft end of the body; at most one fin set may rely on that.

    Args:
        vehicle: Vehicle with one axisymmetric body and at least one fin set.
        body_name: Body to use if the vehicle has more than one.
        cg_from_nose: Center of gravity [m]. Defaults to ``vehicle.mass_properties``,
            then to the body's own mass properties.

    Returns:
        The rocket geometry.

    Raises:
        ValueError: If a component or field the method needs is missing, or if the body
            is too stubby for slender-body theory.
    """
    _, body = vehicle.main_body(body_name)
    if body.nose_length is None:
        raise ValueError(f"Vehicle '{vehicle.name}': set nose_length on the body.")
    nose_base_diameter = body.diameter if body.nose_diameter is None else body.nose_diameter
    if body.length / body.diameter < BarrowmanStabilityAnalysis.MIN_FINENESS_RATIO:
        raise ValueError(
            f"Vehicle '{vehicle.name}': length/diameter {body.length / body.diameter:.1f} is "
            f"below {BarrowmanStabilityAnalysis.MIN_FINENESS_RATIO:g}; slender-body theory "
            "does not apply."
        )

    if cg_from_nose is None:
        mass = vehicle.mass_properties if vehicle.mass_properties is not None else body.mass
        if mass is None:
            raise ValueError(
                f"Vehicle '{vehicle.name}': set [mass_properties] cg_from_nose or pass cg_from_nose."
            )
        cg_from_nose = mass.cg_from_nose

    fin_components = vehicle.get_components_by_type(FIN_COMPONENTS)
    if not fin_components:
        raise ValueError(f"Vehicle '{vehicle.name}' has no fin set; Barrowman needs one.")
    unplaced = sorted(n for n, f in fin_components.items() if f.root_le_from_nose is None)
    if len(unplaced) > 1:
        raise ValueError(
            f"Vehicle '{vehicle.name}': set root_le_from_nose on fin sets {', '.join(unplaced)}; only "
            "one fin set can default to the aft end of the body."
        )

    fin_sets: list[FinSetGeometry] = []
    for name, fins in fin_components.items():
        if fins.chord_root is None or fins.chord_tip is None:
            raise ValueError(f"Vehicle '{vehicle.name}': set chord_root and chord_tip on '{name}'.")
        root_le_x = (
            body.length - fins.chord_root
            if fins.root_le_from_nose is None
            else fins.root_le_from_nose
        )
        if not 0.0 <= root_le_x < body.length:
            raise ValueError(
                f"Vehicle '{vehicle.name}': fin set '{name}' root leading edge at {root_le_x} m "
                f"is outside the body (0 to {body.length} m)."
            )
        fin_sets.append(
            FinSetGeometry(
                name=name,
                count=fins.count,
                span=fins.span,
                root_chord=fins.chord_root,
                tip_chord=fins.chord_tip,
                sweep=fins.sweep,
                root_le_x=root_le_x,
            )
        )

    return RocketGeometry(
        d_ref=body.diameter,
        nose_type=body.nose_type,
        nose_length=body.nose_length,
        nose_base_diameter=nose_base_diameter,
        total_length=body.length,
        cg_from_nose=cg_from_nose,
        fin_sets=tuple(sorted(fin_sets, key=lambda f: f.root_le_x)),
        transition_length=body.transition_length or 0.0,
    )


def geometry_assumptions(vehicle: BaseVehicleConfig, geometry: RocketGeometry) -> list[str]:
    """Geometry assumptions that :func:`geometry_from_vehicle` made for this vehicle."""
    assumptions: list[str] = []
    fins = vehicle.get_components_by_type(FIN_COMPONENTS)
    for name, fin in fins.items():
        if fin.root_le_from_nose is None:
            assumptions.append(
                f"Fin set '{name}' has no root_le_from_nose: placed flush with the aft end."
            )
    other_surfaces = sorted(set(vehicle.get_components_by_type(AERO_COMPONENTS)) - set(fins))
    if other_surfaces:
        assumptions.append(
            f"Lifting surfaces other than fins are ignored: {', '.join(other_surfaces)}."
        )
    attached = sorted(name for name, body in vehicle.bodies.items() if not body.is_at_origin)
    if attached:
        assumptions.append(f"Bodies beside the main one are ignored: {', '.join(attached)}.")
    if any(body.is_at_origin and body.tail_length for body in vehicle.bodies.values()):
        assumptions.append("The tail cone is ignored: the body keeps its diameter to the base.")
    if geometry.nose_base_diameter < geometry.d_ref and not geometry.transition_length:
        assumptions.append("Nose base narrower than the body: modeled as a step.")
    if geometry.nose_base_diameter > geometry.d_ref:
        assumptions.append(
            "The body narrows behind the nose, which gives the transition a negative lift. At a "
            "steep transition the flow separates and less of it is left, so the center of "
            "pressure is farther forward than given here."
        )
    return assumptions


def nose_cn_alpha_and_cp(geometry: RocketGeometry) -> tuple[float, float]:
    """Nose ``CN_alpha`` [1/rad] and CP [m from the nose tip]."""
    cn_alpha = 2.0 * (geometry.nose_base_diameter / geometry.d_ref) ** 2
    x_cp = BarrowmanStabilityAnalysis.NOSE_CP_FACTORS[geometry.nose_type] * geometry.nose_length
    return cn_alpha, x_cp


def transition_cn_alpha_and_cp(geometry: RocketGeometry) -> tuple[float, float]:
    """``CN_alpha`` [1/rad] and CP [m] of the cone between the nose and the body.

    Without a length it is a step at the nose base. A nose as wide as the body gives
    zero, and a wider one a negative slope.
    """
    front, aft = geometry.nose_base_diameter, geometry.d_ref
    cn_alpha = 2.0 * (1.0 - (front / aft) ** 2)
    centroid = geometry.transition_length * (front + 2.0 * aft) / (3.0 * (front + aft))
    return cn_alpha, geometry.nose_length + centroid


def total_is_physical(geometry: RocketGeometry, cn_alpha: float, cp: float) -> bool:
    """Whether the vehicle lifts upward and its center of pressure is on the vehicle.

    Behind a nose wider than the body, the transition lifts downward. The two make a
    nose-up moment without a force, which can put the center of pressure ahead of the nose.
    """
    aft_end = max(
        geometry.total_length,
        *(f.root_le_x + f.sweep_length + f.tip_chord for f in geometry.fin_sets),
    )
    is_ahead = cp < 0.0 and geometry.nose_base_diameter <= geometry.d_ref
    return cn_alpha > 0.0 and cp <= aft_end and not is_ahead


def body_components(geometry: RocketGeometry) -> list[ComponentContribution]:
    """Slender-body terms of the nose and, if there is one, the transition behind it."""
    components = [ComponentContribution("nose", *nose_cn_alpha_and_cp(geometry))]
    if geometry.nose_base_diameter != geometry.d_ref:
        components.append(
            ComponentContribution(TRANSITION, *transition_cn_alpha_and_cp(geometry))
        )
    return components


def subsonic_fin_cn_alpha(
    fins: FinSetGeometry, body_radius: float, d_ref: float, mach: float
) -> float:
    """Barrowman fin-set ``CN_alpha`` [1/rad] with the Diederich compressibility term.

    ``beta = sqrt(1 - M^2)`` scales the aspect-ratio term in the denominator, which
    is the subsonic form used by OpenRocket. At Mach 0 it is Barrowman's equation;
    a low-aspect-ratio fin barely changes with Mach, a high-aspect-ratio one
    tends to Prandtl-Glauert.

    Raises:
        ValueError: If ``mach`` is not in ``[0, 1)``.
    """
    if not 0.0 <= mach < 1.0:
        raise ValueError(f"Subsonic fin slope needs 0 <= mach < 1, got {mach}")
    s, cr, ct = fins.span, fins.root_chord, fins.tip_chord
    mid_chord_line = math.hypot(s, fins.sweep_length + 0.5 * ct - 0.5 * cr)
    beta = math.sqrt(1.0 - mach**2)
    k_fb = fin_body_factor(s, body_radius)
    return (
        k_fb
        * 4.0
        * fins.count
        * (s / d_ref) ** 2
        / (1.0 + math.sqrt(1.0 + (2.0 * beta * mid_chord_line / (cr + ct)) ** 2))
    )


def fin_body_factor(span: float, body_radius: float) -> float:
    """Fin-body interference factor ``K_fb = 1 + R / (s + R)`` of the fin slope."""
    return 1.0 + body_radius / (span + body_radius)


def supersonic_tip_loss(fins: FinSetGeometry, mach: float) -> float:
    """Puckett tip-loss factor ``1 - 1/(2 beta AR)`` of the exposed wing, unclamped.

    The exposed wing is the two panels joined at the root: ``AR = 2 s / c_mean``.
    """
    beta = math.sqrt(mach**2 - 1.0)
    return 1.0 - 1.0 / (2.0 * beta * 2.0 * fins.span / fins.mean_chord)


def supersonic_fin_cn_alpha(
    fins: FinSetGeometry, body_radius: float, reference_area: float, mach: float
) -> float:
    """Linear supersonic fin-set ``CN_alpha`` [1/rad].

    ``K_fb * (N/2) * (4/beta) * eta * A_panel / A_ref``: Ackeret section slope with
    the Puckett tip-loss factor ``eta``, held at ``TIP_LOSS_FLOOR`` where
    ``beta * AR < 1``. ``N/2`` panels carry load at any roll angle.

    Raises:
        ValueError: If ``mach <= 1``.
    """
    if mach <= 1.0:
        raise ValueError(f"Supersonic fin slope needs mach > 1, got {mach}")
    eta = max(BarrowmanStabilityAnalysis.TIP_LOSS_FLOOR, supersonic_tip_loss(fins, mach))
    k_fb = fin_body_factor(fins.span, body_radius)
    slope_2d = 4.0 / math.sqrt(mach**2 - 1.0)
    return k_fb * (fins.count / 2.0) * slope_2d * eta * fins.panel_area / reference_area


def fin_set_cn_alpha_and_cp(
    fins: FinSetGeometry, body_radius: float, d_ref: float, mach: float = 0.0
) -> tuple[float, float]:
    """Fin-set ``CN_alpha`` [1/rad] and Barrowman CP [m from the nose tip].

    Subsonic slope below ``MACH_SUBSONIC_LIMIT``, supersonic slope above
    ``MACH_SUPERSONIC_LIMIT`` and a linear bridge between the two. The CP is
    Barrowman's subsonic value at every Mach number.

    Args:
        fins: Fin set geometry.
        body_radius: Body radius at the fins [m].
        d_ref: Reference diameter [m].
        mach: Freestream Mach number (>= 0).

    Returns:
        Tuple of (CN_alpha including body interference, x_cp).

    Raises:
        ValueError: If ``mach`` is negative.
    """
    if mach < 0.0:
        raise ValueError(f"mach must be >= 0, got {mach}")
    lower = BarrowmanStabilityAnalysis.MACH_SUBSONIC_LIMIT
    upper = BarrowmanStabilityAnalysis.MACH_SUPERSONIC_LIMIT
    reference_area = math.pi / 4.0 * d_ref**2
    if mach < lower:
        cn_alpha = subsonic_fin_cn_alpha(fins, body_radius, d_ref, mach)
    elif mach > upper:
        cn_alpha = supersonic_fin_cn_alpha(fins, body_radius, reference_area, mach)
    else:
        cn_lower = subsonic_fin_cn_alpha(fins, body_radius, d_ref, lower)
        cn_upper = supersonic_fin_cn_alpha(fins, body_radius, reference_area, upper)
        cn_alpha = cn_lower + (mach - lower) / (upper - lower) * (cn_upper - cn_lower)

    cr, ct, x_r = fins.root_chord, fins.tip_chord, fins.sweep_length
    x_from_root_le = x_r * (cr + 2.0 * ct) / (3.0 * (cr + ct)) + (
        cr + ct - cr * ct / (cr + ct)
    ) / 6.0
    return cn_alpha, fins.root_le_x + x_from_root_le


def compute_stability_at_mach(geometry: RocketGeometry, mach: float) -> StabilityResult:
    """Total ``CN_alpha``, CP and static margin at one Mach number.

    Args:
        geometry: Rocket geometry.
        mach: Freestream Mach number (>= 0).

    Returns:
        The component build-up and its totals.
    """
    components = body_components(geometry)
    for fins in geometry.fin_sets:
        cn_fin, x_fin = fin_set_cn_alpha_and_cp(fins, geometry.body_radius, geometry.d_ref, mach)
        components.append(ComponentContribution(fins.name, cn_fin, x_fin))

    cn_alpha_total = sum(c.cn_alpha for c in components)
    x_cp = sum(c.cn_alpha * c.x_cp for c in components) / cn_alpha_total
    return StabilityResult(
        mach=mach,
        components=tuple(components),
        cn_alpha_total=cn_alpha_total,
        x_cp=x_cp,
        static_margin=(x_cp - geometry.cg_from_nose) / geometry.d_ref,
    )


def run_mach_sweep(geometry: RocketGeometry, mach_max: float) -> list[StabilityResult]:
    """Evaluate the build-up from Mach 0 to ``mach_max``."""
    machs = np.linspace(0.0, mach_max, BarrowmanStabilityAnalysis.SWEEP_POINTS)
    return [compute_stability_at_mach(geometry, float(m)) for m in machs]


def format_mach_sweep_csv(points: list[StabilityResult]) -> str:
    """CSV text of the Mach sweep: Mach, total ``CN_alpha``, CP and static margin."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["mach", "cn_alpha_total_per_rad", "x_cp_m", "static_margin_cal"])
    writer.writerows((p.mach, p.cn_alpha_total, p.x_cp, p.static_margin) for p in points)
    return buffer.getvalue()


def plot_cp_vs_mach(points: list[StabilityResult], geometry: RocketGeometry) -> Figure:
    """Plot the CP, the CG and the static margin against Mach number.

    Args:
        points: Output of :func:`run_mach_sweep`.
        geometry: Geometry the sweep used.

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt

    machs = [p.mach for p in points]
    lower = BarrowmanStabilityAnalysis.MACH_SUBSONIC_LIMIT
    upper = BarrowmanStabilityAnalysis.MACH_SUPERSONIC_LIMIT

    fig, (ax_cp, ax_sm) = plt.subplots(2, 1, figsize=(8.0, 7.0), sharex=True)

    ax_cp.plot(machs, [p.x_cp for p in points], color="tab:blue", lw=2.0, label="CP")
    ax_cp.axhline(geometry.cg_from_nose, color="tab:red", ls="--", label="CG")
    ax_cp.set_ylim(0.0, geometry.total_length)
    ax_cp.invert_yaxis()
    ax_cp.set_ylabel("Position from nose tip [m]")
    ax_cp.set_title("Center of pressure and center of gravity")

    ax_sm.plot(machs, [p.static_margin for p in points], color="tab:green", lw=2.0)
    ax_sm.axhline(0.0, color="k", lw=0.8)
    ax_sm.set_xlabel("Mach number [-]")
    ax_sm.set_ylabel("Static margin [cal]")
    ax_sm.set_title("Static margin (positive is stable)")

    for ax in (ax_cp, ax_sm):
        ax.axvspan(lower, upper, color="grey", alpha=0.15, label="Transonic bridge")
        if machs[-1] > upper:
            ax.axvspan(upper, machs[-1], color="tab:orange", alpha=0.08, label="Supersonic estimate")
        ax.set_xlim(0.0, machs[-1])
        ax.grid(True, alpha=0.3)
    ax_cp.legend(loc="best", fontsize=8)

    fig.tight_layout()
    return fig


class BarrowmanStabilityAnalysis(BaseAnalysis[BarrowmanStabilityResults]):
    """Barrowman center of pressure and static margin at one Mach number.

    Example:
        analysis = BarrowmanStabilityAnalysis()
        analysis.setup(vehicle, mach=0.5)
        results = analysis.execute()
        stable = results.static_margin > 0.0
    """

    fidelity = FidelityLevel.LEVEL_0

    #: Nose CP as a fraction of the nose length (Barrowman; the hemisphere value
    #: is the slender-body volume result ``L - V/A_base``).
    NOSE_CP_FACTORS: ClassVar[Mapping[NoseType, float]] = {
        "conical": 2.0 / 3.0,
        "ogive": 0.466,
        "hemispherical": 1.0 / 3.0,
    }

    #: Edges of the transonic bridge on the fin slope [-]. Linear supersonic theory
    #: is poor close to Mach 1, so the bridge ends at 1.5.
    MACH_SUBSONIC_LIMIT: ClassVar[float] = 0.8
    MACH_SUPERSONIC_LIMIT: ClassVar[float] = 1.5

    #: Floor of the supersonic tip-loss factor, its value at ``beta * AR = 1`` [-].
    TIP_LOSS_FLOOR: ClassVar[float] = 0.5

    #: Below this length/diameter, slender-body theory is not valid [-].
    MIN_FINENESS_RATIO: ClassVar[float] = 5.0

    #: Design rule: static margin of at least this fraction of the body length.
    SM_REQUIRED_LENGTH_FRACTION: ClassVar[float] = 0.10

    DEFAULT_MACH: ClassVar[float] = 0.3

    #: Mach sweep for the CP-vs-Mach figure.
    SWEEP_MACH_MAX: ClassVar[float] = 2.0
    SWEEP_POINTS: ClassVar[int] = 81

    def __init__(self, name: str = "barrowman_stability") -> None:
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
            mach: Evaluation Mach number.
            cg_from_nose: Center of gravity [m]. Defaults to the vehicle's.
            sm_required: Required static margin [cal]. Defaults to
                ``SM_REQUIRED_LENGTH_FRACTION`` of the body length.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            ValueError: If the vehicle lacks what the method needs or a setting is
                out of range.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        if mach < 0.0:
            raise ValueError(f"mach must be >= 0, got {mach}")

        geometry = geometry_from_vehicle(vehicle, body_name=body_name, cg_from_nose=cg_from_nose)
        self._geometry = geometry
        self._mach = mach
        self._sm_required = (
            self.SM_REQUIRED_LENGTH_FRACTION * geometry.fineness_ratio
            if sm_required is None
            else sm_required
        )
        self._assumptions = self._list_assumptions(vehicle, geometry, mach)
        self.logger.info(
            "Configured Barrowman stability for vehicle '%s' (M=%.2f, CG=%.3f m, fin sets: %s)",
            vehicle.name,
            mach,
            geometry.cg_from_nose,
            ", ".join(f.name for f in geometry.fin_sets),
        )
        for assumption in self._assumptions:
            self.logger.warning(assumption)

    def _list_assumptions(
        self, vehicle: BaseVehicleConfig, geometry: RocketGeometry, mach: float
    ) -> tuple[str, ...]:
        """Modeling assumptions that this vehicle and Mach number need."""
        assumptions = geometry_assumptions(vehicle, geometry)
        if mach > self.MACH_SUBSONIC_LIMIT:
            assumptions.append(
                f"Mach {mach:g} is above {self.MACH_SUBSONIC_LIMIT:g}: Barrowman is a subsonic "
                "method, so the result is an estimate."
            )
        return tuple(assumptions)

    def _compute(self, **kwargs: Any) -> BarrowmanStabilityResults:
        """Evaluate the build-up at the evaluation Mach number."""
        geometry = self.geometry
        point = compute_stability_at_mach(geometry, self._mach)
        results = BarrowmanStabilityResults(
            name=self.name,
            fidelity=self.fidelity,
            geometry=geometry,
            mach=self._mach,
            cn_alpha=point.cn_alpha_total,
            cp=point.x_cp,
            cg=geometry.cg_from_nose,
            static_margin=point.static_margin,
            sm_required=self._sm_required,
            margin=point.static_margin - self._sm_required,
            fineness_ratio=geometry.fineness_ratio,
            components=point.components,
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

    def validate_results(self, results: BarrowmanStabilityResults) -> bool:
        """Check that the slopes are positive and the CP lies on the vehicle.

        Args:
            results: Results produced by :meth:`execute`.

        Returns:
            True if all checks pass.
        """
        if not all(math.isfinite(value) for value in results.scalars().values()):
            return False
        slopes = [c.cn_alpha for c in results.components if c.name != TRANSITION]
        return min(slopes) >= 0.0 and total_is_physical(
            results.geometry, results.cn_alpha, results.cp
        )
