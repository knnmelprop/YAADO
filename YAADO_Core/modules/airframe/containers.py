"""Typed result containers for airframe analyses."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from YAADO_Core.Foundation.analysis_base import BaseAnalysisResults
from YAADO_Core.Foundation.units import (
    CubicMeters,
    Dimensionless,
    KilogramMetersSquared,
    Kilograms,
    Meters,
    SquareMeters,
)
from YAADO_Core.modules.airframe.outer_shape import BodyShape


@dataclass(frozen=True)
class SolidSection:
    """Cross-section of one solid of a CAD model.

    Attributes:
        solid: Number of the solid, from 1 in STEP file order.
        area: Material area, holes excluded.
        hole_area: Area of the holes.
        n_faces: Separate pieces of material.
        n_holes: Holes in those pieces.
    """

    solid: int
    area: SquareMeters
    hole_area: SquareMeters
    n_faces: int
    n_holes: int


@dataclass(frozen=True)
class StationSection:
    """Cross-section of a whole CAD model at one station.

    Attributes:
        x: Distance from the forward end of the model.
        area: Material area of all solids, holes excluded.
        outline_area: Area inside the outer outline, with every hole filled.
        equivalent_diameter: Diameter of the circle with ``outline_area``.
        max_radius: Largest distance of the outline from the model axis.
        solids: Cross-section of each solid the plane cuts.
    """

    x: Meters
    area: SquareMeters
    outline_area: SquareMeters
    equivalent_diameter: Meters
    max_radius: Meters
    solids: tuple[SolidSection, ...]


@dataclass(frozen=True)
class EnvelopeCheck:
    """One dimension of the CAD model compared with the vehicle.

    Attributes:
        metric: Name of the dimension.
        measured: Value read off the CAD model.
        expected: Value from the vehicle configuration.
        difference: ``(measured - expected) / expected``.
        matches: Whether the difference is within the tolerance.
    """

    metric: str
    measured: Meters
    expected: Meters
    difference: Dimensionless
    matches: bool


@dataclass(frozen=True)
class GmshSliceResults(BaseAnalysisResults):
    """Cross-sections of a STEP model along its axis.

    Attributes:
        step_file: STEP file that was sliced.
        n_solids: Solids in the file.
        n_stations: Number of stations.
        length: Axial length of the model.
        max_radius: Largest distance of a section outline from the axis.
        axis_offset: Distance of the center of volume from the axis.
        max_outline_area: Largest section outline area.
        equivalent_diameter: Diameter of the circle with ``max_outline_area``.
        volume: Material volume of the solids, from the CAD kernel.
        sliced_volume: Material volume integrated over the stations.
        outline_volume: Volume inside the outer outline, integrated over the stations.
        has_holes: Whether any section has a hole, such as a bore.
        stations: Cross-sections, front to back.
        checks: Comparison with the vehicle.
        assumptions: Conditions that limit how far the results can be trusted.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = (
        "length",
        "max_radius",
        "max_outline_area",
        "volume",
    )

    step_file: str
    n_solids: int
    n_stations: int
    length: Meters
    max_radius: Meters
    axis_offset: Meters
    max_outline_area: SquareMeters
    equivalent_diameter: Meters
    volume: CubicMeters
    sliced_volume: CubicMeters
    outline_volume: CubicMeters
    has_holes: bool
    stations: tuple[StationSection, ...]
    checks: tuple[EnvelopeCheck, ...]
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class MarkerMesh:
    """Boundary marker of a volume mesh.

    Attributes:
        name: Marker name.
        n_triangles: Triangles on the marker.
        area: Area of those triangles, of the meshed half if only half is meshed.
    """

    name: str
    n_triangles: int
    area: SquareMeters


@dataclass(frozen=True)
class GmshMeshResults(BaseAnalysisResults):
    """Volume mesh around a vehicle for an inviscid or a viscous flow solver.

    Attributes:
        mesh_file: SU2 mesh among the run's artifacts.
        step_file: STEP file of the meshed vehicle among the run's artifacts.
        is_half: Whether only the half at y > 0 is meshed.
        surfaces: Fin sets and wings in the mesh.
        left_out: Lifting surfaces that are not in the mesh.
        cells_per_diameter: Cells across the body diameter.
        n_nodes: Mesh nodes.
        n_tetrahedra: Tetrahedra.
        n_prisms: Prisms of the boundary-layer cells; 0 in a mesh for inviscid flow.
        n_layers: Layers of boundary-layer cells.
        first_layer_height: Height of the cells on the wall, or None without layers.
        layer_height: Height of all layers away from corners, or None without layers.
        n_wall_triangles: Triangles on the vehicle.
        markers: Boundary markers.
        min_quality: Smallest signed inverse condition number of the tetrahedra (1 is ideal).
        n_poor: Tetrahedra with a poor quality.
        farfield_radius: Radius of the far field.
        volume: Volume of the whole vehicle.
        wetted_area: Surface area of the whole vehicle without its base.
        base_area: Area of the base.
        assumptions: Choices made where the vehicle leaves the shape open.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = (
        "n_tetrahedra",
        "n_nodes",
        "min_quality",
        "wetted_area",
    )

    mesh_file: str
    step_file: str
    is_half: bool
    surfaces: tuple[str, ...]
    left_out: tuple[str, ...]
    cells_per_diameter: int
    n_nodes: int
    n_tetrahedra: int
    n_prisms: int
    n_layers: int
    first_layer_height: Meters | None
    layer_height: Meters | None
    n_wall_triangles: int
    markers: tuple[MarkerMesh, ...]
    min_quality: Dimensionless
    n_poor: int
    farfield_radius: Meters
    volume: CubicMeters
    wetted_area: SquareMeters
    base_area: SquareMeters
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class OpenVSPComponent:
    """One vehicle component in the OpenVSP model.

    Attributes:
        name: Component name in the vehicle.
        geoms: Names of its OpenVSP geoms: one per fin, one for a mirrored wing.
        expected_volume: Volume of its geoms from YAADO's outer shape, fins and wings
            measured to their roots inside the body.
        volume: The same volume as OpenVSP measured it, or None if OpenVSP did not run.
        wetted_area: Its exposed surface in OpenVSP, or None if OpenVSP did not run.
    """

    name: str
    geoms: tuple[str, ...]
    expected_volume: CubicMeters
    volume: CubicMeters | None
    wetted_area: SquareMeters | None


@dataclass(frozen=True)
class OpenVSPExportResults(BaseAnalysisResults):
    """OpenVSP model of a vehicle: the script that builds it, and the model if OpenVSP ran.

    Attributes:
        script_file: AngelScript among the run's artifacts that builds the model.
        model_file: OpenVSP model (``.vsp3``) among the run's artifacts, or None if
            OpenVSP did not run.
        stl_file: Surface triangles OpenVSP exported, or None if OpenVSP did not run.
        openvsp_version: Version of OpenVSP that ran the script, or None.
        surfaces: Fin sets and wings in the model.
        left_out: Lifting surfaces that are not in the model.
        n_geoms: OpenVSP geoms the script adds.
        components: Body, fin sets and wings with their volumes.
        expected_volume: Sum of the components' expected volumes.
        volume: Sum of the components' volumes in OpenVSP, or None.
        volume_error: ``volume`` over ``expected_volume`` minus one, or None.
        wetted_area: Exposed surface of the whole model in OpenVSP, or None.
        assumptions: Choices made where the vehicle leaves the shape open.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = ("n_geoms", "wetted_area", "volume_error")

    script_file: str
    model_file: str | None
    stl_file: str | None
    openvsp_version: str | None
    surfaces: tuple[str, ...]
    left_out: tuple[str, ...]
    n_geoms: int
    components: tuple[OpenVSPComponent, ...]
    expected_volume: CubicMeters
    volume: CubicMeters | None
    volume_error: Dimensionless | None
    wetted_area: SquareMeters | None
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class PartInertia:
    """Mass and inertia of one part of the vehicle.

    Attributes:
        name: Component name.
        shape: How its inertia was found.
        mass: Mass of the part.
        cg_x: Longitudinal position of its center of gravity from the nose tip.
        cg_y: Lateral position of its center of gravity, positive to starboard.
        cg_z: Vertical position of its center of gravity, positive up.
        ixx: Moment of inertia about x through its own center of gravity.
        iyy: Moment of inertia about y through its own center of gravity.
        izz: Moment of inertia about z through its own center of gravity.
    """

    name: str
    shape: str
    mass: Kilograms
    cg_x: Meters
    cg_y: Meters
    cg_z: Meters
    ixx: KilogramMetersSquared
    iyy: KilogramMetersSquared
    izz: KilogramMetersSquared


@dataclass(frozen=True)
class LoadingCase:
    """The whole vehicle with some of its fuel, with or without its payload.

    Attributes:
        name: Loading, e.g. ``half fuel, no payload``.
        fuel: Fuel and propellant on board.
        mass: Mass of the vehicle.
        cg_from_nose: Longitudinal center of gravity from the nose tip.
        cg_z: Height of the center of gravity.
        cg_chord_fraction: Center of gravity behind the leading edge of the reference wing's
            mean chord, as a fraction of that chord, or None without a placed reference wing.
        ixx: Moment of inertia about x through the center of gravity.
        iyy: Moment of inertia about y.
        izz: Moment of inertia about z.
        ixz: Product of inertia, integral of x*z dm.
    """

    name: str
    fuel: Kilograms
    mass: Kilograms
    cg_from_nose: Meters
    cg_z: Meters
    cg_chord_fraction: Dimensionless | None
    ixx: KilogramMetersSquared
    iyy: KilogramMetersSquared
    izz: KilogramMetersSquared
    ixz: KilogramMetersSquared


@dataclass(frozen=True)
class InertiaBuildupResults(BaseAnalysisResults):
    """Mass, center of gravity and inertia of the vehicle, at launch and at burnout.

    Inertia is about the total center of gravity, along the body axes.

    Attributes:
        body: Shape of the body, for the figure.
        attached: Shapes of the other bodies.
        total_mass: Launch mass, with full fuel and payload.
        cg_from_nose: Longitudinal center of gravity from the nose tip.
        cg_y: Lateral center of gravity.
        cg_z: Vertical center of gravity.
        ixx: Moment of inertia about x.
        iyy: Moment of inertia about y.
        izz: Moment of inertia about z.
        ixy: Product of inertia, integral of x*y dm.
        ixz: Product of inertia, integral of x*z dm.
        iyz: Product of inertia, integral of y*z dm.
        radius_of_gyration_pitch: Radius of gyration about y at launch.
        burnout_total_mass: Mass with the propellant of the solid motors and the fuel in the
            tanks used up.
        burnout_cg_from_nose: Longitudinal center of gravity at burnout.
        burnout_cg_y: Lateral center of gravity at burnout.
        burnout_cg_z: Vertical center of gravity at burnout.
        burnout_ixx: Moment of inertia about x at burnout.
        burnout_iyy: Moment of inertia about y at burnout.
        burnout_izz: Moment of inertia about z at burnout.
        burnout_ixy: Product of inertia at burnout.
        burnout_ixz: Product of inertia at burnout.
        burnout_iyz: Product of inertia at burnout.
        parts: Mass and inertia of each part.
        cases: The vehicle with all, half and none of its fuel, each also without payload.
        assumptions: Choices made where the vehicle leaves the inertia open.
    """

    HEADLINE_METRICS: ClassVar[tuple[str, ...]] = (
        "total_mass",
        "cg_from_nose",
        "ixx",
        "iyy",
        "izz",
    )

    body: BodyShape
    attached: tuple[BodyShape, ...]
    total_mass: Kilograms
    cg_from_nose: Meters
    cg_y: Meters
    cg_z: Meters
    ixx: KilogramMetersSquared
    iyy: KilogramMetersSquared
    izz: KilogramMetersSquared
    ixy: KilogramMetersSquared
    ixz: KilogramMetersSquared
    iyz: KilogramMetersSquared
    radius_of_gyration_pitch: Meters
    burnout_total_mass: Kilograms
    burnout_cg_from_nose: Meters
    burnout_cg_y: Meters
    burnout_cg_z: Meters
    burnout_ixx: KilogramMetersSquared
    burnout_iyy: KilogramMetersSquared
    burnout_izz: KilogramMetersSquared
    burnout_ixy: KilogramMetersSquared
    burnout_ixz: KilogramMetersSquared
    burnout_iyz: KilogramMetersSquared
    parts: tuple[PartInertia, ...]
    cases: tuple[LoadingCase, ...]
    assumptions: tuple[str, ...]
