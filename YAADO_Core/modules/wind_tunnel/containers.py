"""Typed result containers for wind tunnel analyses."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from YAADO_Core.Foundation.analysis_base import BaseAnalysisResults
from YAADO_Core.Foundation.units import (
    Calibers,
    Degrees,
    Dimensionless,
    Kelvin,
    KilogramsPerCubicMeter,
    Meters,
    MetersPerSecond,
    Pascals,
    PerRadian,
    SquareMeters,
)


@dataclass(frozen=True)
class AirfoilGeometry:
    """Section coordinates as XFOIL paneled them.

    Attributes:
        name: Airfoil name.
        x: Chordwise coordinates, trailing edge over the upper surface to the
            trailing edge over the lower surface (XFOIL order).
        y: Normal coordinates at each ``x``.
        thickness_to_chord: Maximum thickness over chord.
    """

    name: str
    x: tuple[Dimensionless, ...]
    y: tuple[Dimensionless, ...]
    thickness_to_chord: Dimensionless


@dataclass(frozen=True)
class SectionPolar:
    """Converged XFOIL points of one section at one Reynolds and Mach number.

    Attributes:
        reynolds: Chord Reynolds number.
        mach: Freestream Mach number of the Karman-Tsien correction.
        alpha: Angles of attack, ascending.
        cl: Lift coefficient.
        cd: Total (friction and pressure) drag coefficient.
        cdp: Pressure drag coefficient.
        cm: Quarter-chord pitching moment coefficient.
        xtr_top: Transition location on the upper surface, x/c.
        xtr_bottom: Transition location on the lower surface, x/c.
    """

    reynolds: Dimensionless
    mach: Dimensionless
    alpha: tuple[Degrees, ...]
    cl: tuple[Dimensionless, ...]
    cd: tuple[Dimensionless, ...]
    cdp: tuple[Dimensionless, ...]
    cm: tuple[Dimensionless, ...]
    xtr_top: tuple[Dimensionless, ...]
    xtr_bottom: tuple[Dimensionless, ...]

    @property
    def cl_over_cd(self) -> tuple[Dimensionless, ...]:
        """Lift-to-drag ratio at each angle of attack."""
        return tuple(cl / cd for cl, cd in zip(self.cl, self.cd, strict=True))


@dataclass(frozen=True)
class PolarMetrics:
    """Design numbers read off one section polar.

    Attributes:
        cl_max: Largest converged lift coefficient.
        alpha_cl_max: Angle of attack at ``cl_max``.
        stall_reached: Whether the lift falls after ``cl_max`` within the sweep.
        max_lift_to_drag: Largest lift-to-drag ratio.
        alpha_max_lift_to_drag: Angle of attack at ``max_lift_to_drag``.
        cd_min: Smallest drag coefficient.
        cl_at_cd_min: Lift coefficient at ``cd_min``.
        cl_alpha: Lift slope fitted near zero lift, or None without enough points.
        alpha_zero_lift: Zero-lift angle, or None if the lift does not change sign.
        cm_zero_lift: Pitching moment at zero lift, or None if the lift does not
            change sign.
    """

    cl_max: Dimensionless
    alpha_cl_max: Degrees
    stall_reached: bool
    max_lift_to_drag: Dimensionless
    alpha_max_lift_to_drag: Degrees
    cd_min: Dimensionless
    cl_at_cd_min: Dimensionless
    cl_alpha: PerRadian | None
    alpha_zero_lift: Degrees | None
    cm_zero_lift: Dimensionless | None


@dataclass(frozen=True)
class ReynoldsSweepPoint:
    """Polar of the same section at another Reynolds number.

    Attributes:
        polar: Converged XFOIL points.
        metrics: Design numbers of ``polar``.
    """

    polar: SectionPolar
    metrics: PolarMetrics


@dataclass(frozen=True)
class NeuralFoilComparison:
    """NeuralFoil polar at the angles XFOIL converged, and how far the two differ.

    Attributes:
        model_size: NeuralFoil network size.
        alpha: Angles of attack.
        cl: Lift coefficient, Prandtl-Glauert corrected.
        cd: Drag coefficient.
        cm: Quarter-chord pitching moment, Prandtl-Glauert corrected.
        min_confidence: Smallest NeuralFoil ``analysis_confidence`` over the angles.
        cl_rms: RMS difference of ``cl`` from XFOIL.
        cd_rms: RMS difference of ``cd`` from XFOIL.
    """

    model_size: str
    alpha: tuple[Degrees, ...]
    cl: tuple[Dimensionless, ...]
    cd: tuple[Dimensionless, ...]
    cm: tuple[Dimensionless, ...]
    min_confidence: Dimensionless
    cl_rms: Dimensionless
    cd_rms: Dimensionless


@dataclass(frozen=True)
class XfoilPolarResults(BaseAnalysisResults):
    """XFOIL polar of the section of one lifting surface at one flight condition.

    Attributes:
        surface: Name of the analysed component in ``vehicle.aero_surfaces``.
        airfoil: Airfoil as given: a NACA designation or a coordinate file.
        geometry: Section coordinates XFOIL analysed.
        thickness_to_chord: Maximum thickness over chord of ``geometry``.
        chord: Chord of the Reynolds number, the surface's mean aerodynamic chord
            unless overridden.
        altitude: ISA altitude of the flight condition.
        mach: Flight Mach number.
        velocity: Flight speed.
        reynolds: Chord Reynolds number.
        n_crit: e^n transition amplification exponent.
        xtr_trip_top: Forced transition x/c on the upper surface; 1 is free transition.
        xtr_trip_bottom: Forced transition x/c on the lower surface; 1 is free.
        neuralfoil: NeuralFoil comparison, or None if not asked for.
        neuralfoil_cl_rms: RMS lift difference NeuralFoil to XFOIL, or None.
        neuralfoil_cd_rms: RMS drag difference NeuralFoil to XFOIL, or None.
        alpha_requested: Angles of attack XFOIL was asked to solve.
        polar: Converged points.
        n_converged: Number of converged angles.
        cl_max: Largest converged lift coefficient.
        alpha_cl_max: Angle of attack at ``cl_max``.
        stall_reached: Whether the lift falls after ``cl_max`` within the sweep.
        max_lift_to_drag: Largest lift-to-drag ratio.
        alpha_max_lift_to_drag: Angle of attack at ``max_lift_to_drag``.
        cd_min: Smallest drag coefficient.
        cl_at_cd_min: Lift coefficient at ``cd_min``.
        cl_alpha: Lift slope fitted near zero lift.
        alpha_zero_lift: Zero-lift angle.
        cm_zero_lift: Quarter-chord pitching moment at zero lift.
        assumptions: Conditions that limit how far the results can be trusted.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("cl_max", "max_lift_to_drag", "cd_min")

    surface: str
    airfoil: str
    geometry: AirfoilGeometry
    thickness_to_chord: Dimensionless
    chord: Meters
    altitude: Meters
    mach: Dimensionless
    velocity: MetersPerSecond
    reynolds: Dimensionless
    n_crit: Dimensionless
    xtr_trip_top: Dimensionless
    xtr_trip_bottom: Dimensionless
    neuralfoil: NeuralFoilComparison | None
    neuralfoil_cl_rms: Dimensionless | None
    neuralfoil_cd_rms: Dimensionless | None
    alpha_requested: tuple[Degrees, ...]
    polar: SectionPolar
    n_converged: int
    cl_max: Dimensionless
    alpha_cl_max: Degrees
    stall_reached: bool
    max_lift_to_drag: Dimensionless
    alpha_max_lift_to_drag: Degrees
    cd_min: Dimensionless
    cl_at_cd_min: Dimensionless
    cl_alpha: PerRadian | None
    alpha_zero_lift: Degrees | None
    cm_zero_lift: Dimensionless | None
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class SU2Case:
    """One SU2 configuration deck.

    Attributes:
        mach: Freestream Mach number.
        alpha: Angle of attack.
        filename: Name of the ``.cfg`` deck.
    """

    mach: Dimensionless
    alpha: Degrees
    filename: str


@dataclass(frozen=True)
class SU2ConfigResults(BaseAnalysisResults):
    """SU2 Euler configuration decks for a Mach and angle-of-attack grid.

    Attributes:
        cases: One deck per (Mach, angle of attack) pair, Mach-major.
        n_configs: Number of decks.
        altitude: ISA altitude of the freestream state.
        freestream_temperature: Static temperature at ``altitude``.
        freestream_pressure: Static pressure at ``altitude``.
        freestream_density: Density at ``altitude``.
        ref_area: Reference area of the force coefficients.
        ref_length: Reference length of the moment coefficients.
        moment_origin_x: Moment reference point, from the nose tip.
        mesh_filename: Mesh every deck reads; it is not generated here.
        is_half: Whether the decks are for a mesh of half of the vehicle.
        assumptions: Conditions that limit how far the decks can be trusted.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("n_configs", "ref_area", "freestream_pressure")

    cases: tuple[SU2Case, ...]
    n_configs: int
    altitude: Meters
    freestream_temperature: Kelvin
    freestream_pressure: Pascals
    freestream_density: KilogramsPerCubicMeter
    ref_area: SquareMeters
    ref_length: Meters
    moment_origin_x: Meters
    mesh_filename: str
    is_half: bool
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class SU2EulerPoint:
    """Converged SU2 Euler solution at one Mach number and angle of attack.

    Coefficients are of the whole vehicle about the moment reference point, in the axes of
    the mesh: x aft, z up.

    Attributes:
        mach: Freestream Mach number.
        alpha: Angle of attack.
        cd: Drag coefficient, base included.
        cl: Lift coefficient.
        cm: Pitching moment coefficient, nose up positive.
        ca: Axial force coefficient, aft positive.
        cn: Normal force coefficient, up positive.
        cd_forebody: Drag coefficient of everything but the base.
        cd_base: Drag coefficient of the base; inviscid, so not to be trusted.
        iterations: Iterations SU2 ran.
        residual_drop: Orders of magnitude the density residual fell.
        converged: Whether SU2 reached its residual target before the iteration limit.
    """

    mach: Dimensionless
    alpha: Degrees
    cd: Dimensionless
    cl: Dimensionless
    cm: Dimensionless
    ca: Dimensionless
    cn: Dimensionless
    cd_forebody: Dimensionless
    cd_base: Dimensionless
    iterations: int
    residual_drop: Dimensionless
    converged: bool


@dataclass(frozen=True)
class SU2MachSummary:
    """Design numbers of the solutions at one Mach number.

    Attributes:
        mach: Freestream Mach number.
        cd0: Drag coefficient at the angle of attack nearest zero.
        cd0_forebody: Same, without the base.
        cn_alpha: Normal-force slope, from two or more angles of attack.
        cm_alpha: Pitching-moment slope about the moment reference point.
        x_ac: Aerodynamic center (where the normal-force slope acts) from the nose tip.
    """

    mach: Dimensionless
    cd0: Dimensionless
    cd0_forebody: Dimensionless
    cn_alpha: PerRadian | None
    cm_alpha: PerRadian | None
    x_ac: Meters | None


@dataclass(frozen=True)
class ResidualHistory:
    """Density residual of one case per iteration.

    Attributes:
        mach: Freestream Mach number.
        alpha: Angle of attack.
        iteration: Iteration numbers.
        rms_density: log10 of the RMS density residual.
    """

    mach: Dimensionless
    alpha: Degrees
    iteration: tuple[int, ...]
    rms_density: tuple[Dimensionless, ...]


@dataclass(frozen=True)
class SU2EulerResults(BaseAnalysisResults):
    """SU2 Euler solutions of a vehicle over a Mach and angle-of-attack grid.

    Attributes:
        points: One solution per case, Mach-major.
        summaries: Slopes and zero-lift drag per Mach number.
        histories: Density residual of every case.
        n_cases: Cases run.
        n_converged: Cases that reached the residual target.
        cd0: Drag coefficient near zero angle of attack at the first Mach number.
        cd0_forebody: Same, without the base.
        cn_alpha: Normal-force slope at the first Mach number.
        x_ac: Aerodynamic center at the first Mach number.
        altitude: ISA altitude of the freestream.
        freestream_temperature: Static temperature.
        freestream_pressure: Static pressure.
        freestream_density: Density.
        ref_area: Force reference area.
        ref_length: Moment reference length.
        moment_origin_x: Moment reference point from the nose tip.
        is_half: Whether the mesh holds half of the vehicle.
        mesh_file: Mesh the cases ran on.
        n_tetrahedra: Cells of a mesh made for this run, or None for a mesh from elsewhere.
        su2_version: Version of SU2_CFD.
        threads: OpenMP threads of SU2_CFD.
        assumptions: Conditions that limit how far the results can be trusted.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("cd0", "cn_alpha", "x_ac")

    points: tuple[SU2EulerPoint, ...]
    summaries: tuple[SU2MachSummary, ...]
    histories: tuple[ResidualHistory, ...]
    n_cases: int
    n_converged: int
    cd0: Dimensionless
    cd0_forebody: Dimensionless
    cn_alpha: PerRadian | None
    x_ac: Meters | None
    altitude: Meters
    freestream_temperature: Kelvin
    freestream_pressure: Pascals
    freestream_density: KilogramsPerCubicMeter
    ref_area: SquareMeters
    ref_length: Meters
    moment_origin_x: Meters
    is_half: bool
    mesh_file: str
    n_tetrahedra: int | None
    su2_version: str
    threads: int
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class AvlSweepPoint:
    """AVL coefficients at one angle of attack.

    Attributes:
        alpha: Angle of attack.
        cl: Lift coefficient.
        cd_induced: Induced drag coefficient in the Trefftz plane.
        cm: Pitching moment coefficient about the moment reference point.
    """

    alpha: Degrees
    cl: Dimensionless
    cd_induced: Dimensionless
    cm: Dimensionless


@dataclass(frozen=True)
class AvlControlDerivatives:
    """Coefficient changes per radian of one control variable, in stability axes.

    Attributes:
        name: Control variable.
        lift: Lift coefficient.
        side_force: Side force coefficient.
        roll_moment: Rolling moment coefficient.
        pitch_moment: Pitching moment coefficient.
        yaw_moment: Yawing moment coefficient.
    """

    name: str
    lift: PerRadian
    side_force: PerRadian
    roll_moment: PerRadian
    pitch_moment: PerRadian
    yaw_moment: PerRadian


@dataclass(frozen=True)
class AvlTrim:
    """Pitch trim at one lift coefficient: no pitching moment about the reference point.

    Attributes:
        control: Control surface that was deflected.
        cl: Lift coefficient reached.
        alpha: Angle of attack.
        deflection: Deflection of the control surface.
        cd_induced: Induced drag coefficient in the Trefftz plane.
    """

    control: str
    cl: Dimensionless
    alpha: Degrees
    deflection: Degrees
    cd_induced: Dimensionless


@dataclass(frozen=True)
class AvlLatticeSurface:
    """Vortex lattice of one AVL surface as AVL built it, loaded at the design angle.

    Attributes:
        name: AVL surface name; a mirrored wing half ends in ``(YDUP)``.
        component: Component in ``vehicle.aero_surfaces``.
        x: Corner x of every vortex panel: one row per strip edge, one column per
            chordwise panel edge.
        y: Corner y, same layout.
        z: Corner z, same layout.
        delta_cp: Pressure difference across each panel, positive where it pushes the panel
            up, or toward starboard on a vertical panel: one row per strip, one column per
            chordwise panel.
        strip_offset: Distance of each strip's center from the x axis.
        strip_chord: Chord of each strip.
        strip_cl: Lift coefficient of each strip on its own area.
    """

    name: str
    component: str
    x: tuple[tuple[Meters, ...], ...]
    y: tuple[tuple[Meters, ...], ...]
    z: tuple[tuple[Meters, ...], ...]
    delta_cp: tuple[tuple[Dimensionless, ...], ...]
    strip_offset: tuple[Meters, ...]
    strip_chord: tuple[Meters, ...]
    strip_cl: tuple[Dimensionless, ...]


@dataclass(frozen=True)
class AvlResults(BaseAnalysisResults):
    """AVL vortex-lattice aerodynamics of a vehicle at one Mach number.

    Derivatives are in stability axes at the design angle of attack; rate derivatives
    are per radian of the nondimensional rates p b/2V, q c/2V and r b/2V.

    Attributes:
        mach: Mach number of the Prandtl-Glauert correction.
        alpha_design: Angle of attack of the derivatives and the loading.
        ref_area: Force reference area.
        ref_length: Reference chord and span of the moment coefficients.
        moment_origin_x: Moment reference point from the nose tip.
        cl_alpha: Lift slope.
        cm_alpha: Pitching moment slope.
        neutral_point: Neutral point from the nose tip.
        static_margin: Neutral point behind the moment reference point, over the
            reference length: calibers with the body diameter as reference.
        cy_beta: Side force per sideslip.
        roll_beta: Rolling moment per sideslip.
        yaw_beta: Yawing moment per sideslip.
        pitch_damping: Pitching moment per pitch rate.
        roll_damping: Rolling moment per roll rate.
        yaw_damping: Yawing moment per yaw rate.
        cl_design: Lift coefficient at the design angle.
        cd_induced_design: Induced drag coefficient at the design angle.
        cm_design: Pitching moment coefficient at the design angle.
        alpha_trim: Angle of attack where the pitching moment changes sign in the sweep,
            or None if it does not.
        trim_control: Control surface deflected to trim, or None without a trim.
        trim_cl: Lift coefficient of the trim.
        trim_alpha: Angle of attack of the trim.
        trim_deflection: Deflection of ``trim_control`` at the trim.
        trim_cd_induced: Induced drag coefficient at the trim.
        n_vortices: Horseshoe vortices of the lattice.
        n_surfaces: AVL surfaces, mirrored halves included.
        body: Body component in the model, or None if it was left out.
        sweep: Coefficients at every angle of attack.
        controls: Derivatives of every control variable.
        lattice: Lattice of every surface.
        body_profile: (x, radius) of the AVL body from the nose tip to the base.
        deck_file: Name of the AVL geometry deck.
        assumptions: Conditions that limit how far the results can be trusted.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("static_margin", "neutral_point", "cl_alpha")

    mach: Dimensionless
    alpha_design: Degrees
    ref_area: SquareMeters
    ref_length: Meters
    moment_origin_x: Meters
    cl_alpha: PerRadian
    cm_alpha: PerRadian
    neutral_point: Meters
    static_margin: Calibers
    cy_beta: PerRadian
    roll_beta: PerRadian
    yaw_beta: PerRadian
    pitch_damping: PerRadian
    roll_damping: PerRadian
    yaw_damping: PerRadian
    cl_design: Dimensionless
    cd_induced_design: Dimensionless
    cm_design: Dimensionless
    alpha_trim: Degrees | None
    trim_control: str | None
    trim_cl: Dimensionless | None
    trim_alpha: Degrees | None
    trim_deflection: Degrees | None
    trim_cd_induced: Dimensionless | None
    n_vortices: int
    n_surfaces: int
    body: str | None
    sweep: tuple[AvlSweepPoint, ...]
    controls: tuple[AvlControlDerivatives, ...]
    lattice: tuple[AvlLatticeSurface, ...]
    body_profile: tuple[tuple[Meters, Meters], ...]
    deck_file: str
    assumptions: tuple[str, ...]
