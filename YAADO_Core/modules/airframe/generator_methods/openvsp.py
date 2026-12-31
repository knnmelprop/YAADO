"""OpenVSP model of a vehicle, built from its outer shape.

The model is written as an OpenVSP AngelScript (``.vspscript``). If OpenVSP's script
runner ``vspscript`` is on PATH, the analysis runs it: OpenVSP builds the model, saves it
as ``<vehicle>.vsp3``, measures it with CompGeom and exports its surface as STL. Without
OpenVSP the script is the result; it builds the same model in OpenVSP with File > Run
Script.

The geometry is the outer shape the Gmsh mesher and AVL use: the body as a fuselage of
circular sections along its profile, each fin as a wing at its roll angle with its root
just inside the body, and each placed wing as a mirrored wing. Sections are given as
airfoil points. Lengths are in meters, in body axes from the nose tip: x aft, y to
starboard, z up.
"""

from __future__ import annotations

import csv
import functools
import io
import itertools
import math
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

from YAADO_Core.Foundation.analysis_base import BaseAnalysis, FidelityLevel
from YAADO_Core.Foundation.docs import readme_url
from YAADO_Core.Foundation.processes import run_process
from YAADO_Core.Foundation.solver_registry import DEFAULT_REGISTRY, SolverInfo
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.airfoil_sections import Point, Section
from YAADO_Core.modules.airframe.containers import (
    OpenVSPComponent,
    OpenVSPExportResults,
)
from YAADO_Core.modules.airframe.mesher_methods.gmsh_euler import (
    GmshMeshAnalysis,
    parse_surfaces,
    root_section,
)
from YAADO_Core.modules.airframe.outer_shape import (
    BodyShape,
    BodyStation,
    OuterShape,
    Panel,
    outer_shape_from_vehicle,
    surface_stretch,
)

DEFAULT_REGISTRY.register(
    SolverInfo(name="openvsp", executable="vspscript", description="OpenVSP script runner")
)

#: Installation instructions on GitHub, given in every message about a missing OpenVSP.
INSTALL_URL = readme_url(Path(__file__).parent, "Installing OpenVSP")
MISSING_MESSAGE = (
    "OpenVSP's script runner 'vspscript' is not on PATH, so only the script is written. "
    f"Installing OpenVSP: {INSTALL_URL}"
)
#: Body sections along the nose, clustered at its tip and base.
NOSE_STATIONS = 16
#: Points along each straight side of a section such as a double wedge.
STRAIGHT_POINTS = 10
#: Circumferential points of the body's tessellation.
BODY_TESSELLATION = 49
_VERSION_PATTERN = re.compile(r"Vehicle Sketch Pad\s+(\S+)")
#: Console lines of OpenVSP that mean the script did not build the model it describes.
_ERROR_PATTERN = re.compile(r"Error Code:|YAADO_ERROR|: ERR\s*:")
_LOG_LINES = 8
#: Step that keeps a nose base narrower than the body as a flat ring [body lengths].
_STEP = 1e-5


class OpenVSPError(RuntimeError):
    """OpenVSP could not run the script or build the model it describes."""


@dataclass(frozen=True)
class VspSpan:
    """The part of a wing geom between two of its sections.

    Attributes:
        length: Length along the panel.
        tip_chord: Chord of the outer section.
        sweep: Leading-edge sweep [deg].
        dihedral: Dihedral over that of the first part [deg].
        tip_section: Outer section.
        tip_twist: Angle of the outer chord to x, positive with the leading edge up [deg].
    """

    length: float
    tip_chord: float
    sweep: float
    dihedral: float
    tip_section: Section
    tip_twist: float = 0.0


@dataclass(frozen=True)
class VspPanel:
    """One OpenVSP wing geom: a fin, or a wing mirrored about y = 0.

    Attributes:
        name: Geom name.
        component: Component in ``vehicle.aero_surfaces``.
        root_le: Leading-edge point of the root section, the geom's origin.
        rotation: Rotation about x that turns the geom's span from +y to the panel [deg].
        root_chord: Chord of the root section.
        root_section: Section at the root.
        spans: Parts from the root outward; a wing has one more than it has breaks.
        mirrored: Whether OpenVSP mirrors it about y = 0.
        root_twist: Angle of the root chord to x, positive with the leading edge up [deg].
    """

    name: str
    component: str
    root_le: tuple[float, float, float]
    rotation: float
    root_chord: float
    root_section: Section
    spans: tuple[VspSpan, ...]
    mirrored: bool
    root_twist: float = 0.0


@dataclass(frozen=True)
class CompGeom:
    """What OpenVSP's CompGeom measured.

    Attributes:
        names: Geom name of each surface; a mirrored wing has two.
        volumes: Volume of each surface before the surfaces are joined.
        areas: Area of each surface before the surfaces are joined.
        wetted_areas: Exposed area of each surface after they are joined.
        total_volume: Sum of ``volumes``.
        total_wetted_area: Exposed area of the joined model.
    """

    names: tuple[str, ...]
    volumes: tuple[float, ...]
    areas: tuple[float, ...]
    wetted_areas: tuple[float, ...]
    total_volume: float
    total_wetted_area: float


def openvsp_executable() -> str | None:
    """Path of the registered OpenVSP script runner, or None if it is not on PATH."""
    return shutil.which(DEFAULT_REGISTRY.get("openvsp").executable)


@functools.lru_cache(maxsize=8)
def _probe(executable: str, modified: float) -> tuple[str | None, str | None]:
    """Version and problem of an OpenVSP executable, from its help text."""
    try:
        completed = subprocess.run(
            [executable, "-help"], capture_output=True, text=True, timeout=30.0, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"OpenVSP at {executable} does not run: {exc}. Installing OpenVSP: {INSTALL_URL}"
    match = _VERSION_PATTERN.search(completed.stdout + completed.stderr)
    if match is None:
        tail = " ".join((completed.stdout + completed.stderr).strip().splitlines()[-2:])
        return None, (
            f"OpenVSP at {executable} exits with status {completed.returncode} ({tail}). "
            f"Installing OpenVSP: {INSTALL_URL}"
        )
    return match.group(1), None


def openvsp_status() -> tuple[str | None, str | None]:
    """Version of the OpenVSP on PATH, and why it cannot run, or None if it works."""
    executable = openvsp_executable()
    if executable is None:
        return None, MISSING_MESSAGE
    try:
        modified = Path(executable).stat().st_mtime
    except OSError as exc:
        return None, f"OpenVSP at {executable} does not run: {exc}. Installing OpenVSP: {INSTALL_URL}"
    return _probe(executable, modified)


def file_stem(name: str) -> str:
    """A name made of letters, digits, dashes and underscores."""
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "vehicle"


def body_stations(body: BodyShape) -> tuple[BodyStation, ...]:
    """The body's sections: along the nose and a curved tail, and at both ends of the rest."""
    nose = [
        body.nose_length * 0.5 * (1.0 - math.cos(math.pi * k / (NOSE_STATIONS - 1)))
        for k in range(NOSE_STATIONS)
    ]
    stations = [BodyStation(x, body.radius_at(x), 0.0) for x in nose[:-1]]
    for station in body.stations_behind_nose():
        # Two sections in one place would leave out the flat ring between them.
        x = max(station.x, stations[-1].x + _STEP * body.length)
        stations.append(replace(station, x=x))
    return tuple(stations)


def body_area(body: BodyShape) -> float:
    """Surface of the cones between a body's sections, with its flat base [m^2]."""
    stations = body_stations(body)
    turn = 2.0 * math.pi * np.arange(BODY_TESSELLATION) / BODY_TESSELLATION
    sides = 0.0
    for front, aft in itertools.pairwise(stations):
        dx = aft.x - front.x
        slopes = (aft.radius - front.radius) / dx, (aft.height - front.height) / dx
        sides += (
            math.pi * (front.radius + aft.radius) * dx * float(surface_stretch(*slopes, turn).mean())
        )
    return sides + math.pi * stations[-1].radius ** 2


def vsp_bodies(shape: OuterShape) -> tuple[tuple[str, BodyShape], ...]:
    """Name and shape of the OpenVSP geom of every body."""
    return tuple(
        (file_stem(f"{body.name}_port" if body.nose_tip[1] < 0.0 else body.name), body)
        for body in shape.bodies
    )


def _wrap(angle: float) -> float:
    """An angle in (-180, 180] deg; OpenVSP clamps rotations to that range."""
    wrapped = math.remainder(angle, 360.0)
    return 180.0 if math.isclose(wrapped, -180.0) else wrapped + 0.0


def _vsp_span(panel: Panel, root_le: float, length: float, dihedral: float) -> VspSpan:
    """The part of a wing geom that a panel makes."""
    return VspSpan(
        length=length,
        tip_chord=panel.tip_chord,
        sweep=math.degrees(math.atan2(panel.tip_le - root_le, length)),
        dihedral=dihedral,
        tip_section=panel.tip_section,
        tip_twist=panel.tip_incidence,
    )


def vsp_panels(shape: OuterShape) -> tuple[VspPanel, ...]:
    """OpenVSP wing geoms of the fins and of the starboard halves of the wings.

    A fin's root goes just below the body surface, as in the Gmsh mesher, so OpenVSP joins
    it to the body without slivers. A wing root that stands on a body goes into it along the
    lines of its edges.
    """
    panels: list[VspPanel] = []
    numbers: dict[str, int] = {}
    for panel in shape.panels:
        if panel.is_port or not panel.is_innermost:
            continue
        outer = [
            other
            for other in shape.panels
            if panel.is_wing
            and other.surface == panel.surface
            and not other.is_port
            and not other.is_innermost
        ]
        root = root_section(panel, shape.body)
        _, sin_angle, cos_angle = panel.span_direction
        if panel.is_wing:
            name = panel.surface
        else:
            numbers[panel.surface] = numbers.get(panel.surface, 0) + 1
            name = f"{panel.surface}_{numbers[panel.surface]}"
        first = _vsp_span(panel, root.le, panel.tip_offset - root.offset, 0.0)
        panels.append(
            VspPanel(
                name=file_stem(name),
                component=panel.surface,
                root_le=(
                    root.le,
                    panel.origin_y + root.offset * sin_angle,
                    panel.origin_z + root.offset * cos_angle,
                ),
                rotation=_wrap(90.0 - panel.angle),
                root_chord=root.chord,
                root_section=panel.root_section,
                spans=(
                    first,
                    *(
                        _vsp_span(other, other.root_le, other.tip_offset, panel.angle - other.angle)
                        for other in outer
                    ),
                ),
                mirrored=any(p.is_port and p.surface == panel.surface for p in shape.panels),
                root_twist=root.incidence,
            )
        )
    return tuple(panels)


def _densified(points: tuple[Point, ...]) -> list[Point]:
    """Points along a straight-sided outline, with each inner corner listed twice."""
    dense: list[Point] = [points[0]]
    for (x0, y0), (x1, y1) in itertools.pairwise(points):
        dense += [
            (x0 + (x1 - x0) * k / STRAIGHT_POINTS, y0 + (y1 - y0) * k / STRAIGHT_POINTS)
            for k in range(1, STRAIGHT_POINTS + 1)
        ]
        if (x1, y1) != points[-1]:
            dense.append((x1, y1))
    return dense


def airfoil_points(section: Section) -> tuple[list[Point], list[Point]]:
    """Upper and lower points of a section from leading to trailing edge, unit chord.

    OpenVSP fits a curve through airfoil points, so a straight-sided section gets points
    along its sides and its corners twice.
    """
    if section.straight:
        return _densified(section.upper), _densified(section.lower)
    return list(section.upper), list(section.lower)


def section_area(section: Section) -> float:
    """Area of a section at unit chord, from the points OpenVSP gets."""
    upper, lower = airfoil_points(section)
    outline = np.array(upper + lower[::-1])
    x, y = outline[:, 0], outline[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2.0)


def panel_volume(panel: VspPanel) -> float:
    """Volume of a wing geom: its sections over its span, both halves if mirrored.

    The section area is linear along the span and the chord too, so the integrand is a
    cubic and Simpson's rule is exact.
    """
    volume = 0.0
    chord, area = panel.root_chord, section_area(panel.root_section)
    for span in panel.spans:
        tip_area = section_area(span.tip_section)
        ends = chord**2 * area + span.tip_chord**2 * tip_area
        middle = ((chord + span.tip_chord) / 2.0) ** 2 * (area + tip_area) / 2.0
        volume += span.length * (ends + 4.0 * middle) / 6.0
        chord, area = span.tip_chord, tip_area
    return volume * (2.0 if panel.mirrored else 1.0)


def _numbers(values: list[float]) -> str:
    """An AngelScript initializer list of doubles."""
    return "{ " + ", ".join(f"{value:.8g}" for value in values) + " }"


def _points(points: list[Point]) -> str:
    """An AngelScript initializer list of vec3d airfoil points."""
    return "{ " + ", ".join(f"vec3d( {x:.6f}, {y:.6f}, 0 )" for x, y in points) + " }"


_ADD_PANEL = """\
// One wing geom with its root section: a fin, or a wing mirrored about y = 0.
string AddPanel( const string &in name, double x, double y, double z, double rotation,
                 double root_twist, bool mirrored,
                 array<vec3d> &in root_upper, array<vec3d> &in root_lower )
{
    string wing = AddGeom( "WING", "" );
    SetGeomName( wing, name );
    if ( !mirrored ) { SetParmVal( wing, "Sym_Planar_Flag", "Sym", 0 ); }
    SetParmVal( wing, "Twist_Location", "XSec_0", 0.0 );
    SetParmVal( wing, "Twist", "XSec_0", root_twist );
    SetParmVal( wing, "X_Rel_Location", "XForm", x );
    SetParmVal( wing, "Y_Rel_Location", "XForm", y );
    SetParmVal( wing, "Z_Rel_Location", "XForm", z );
    SetParmVal( wing, "X_Rel_Rotation", "XForm", rotation );
    string surf = GetXSecSurf( wing, 0 );
    ChangeXSecShape( surf, 0, XS_FILE_AIRFOIL );
    SetAirfoilPnts( GetXSec( surf, 0 ), root_upper, root_lower );
    return wing;
}

// The part of a wing geom out to section number index; a new wing already has the first.
void AddSpan( const string &in wing, int index, double length, double root_chord,
              double tip_chord, double sweep, double dihedral, double tip_twist,
              array<vec3d> &in tip_upper, array<vec3d> &in tip_lower )
{
    if ( index > 1 ) { InsertXSec( wing, index - 1, XS_FILE_AIRFOIL ); Update(); }
    string group = "XSec_" + index;
    SetDriverGroup( wing, index, SPAN_WSECT_DRIVER, ROOTC_WSECT_DRIVER, TIPC_WSECT_DRIVER );
    SetParmVal( wing, "Span", group, length );
    SetParmVal( wing, "Root_Chord", group, root_chord );
    SetParmVal( wing, "Tip_Chord", group, tip_chord );
    SetParmVal( wing, "Sweep", group, sweep );
    SetParmVal( wing, "Sweep_Location", group, 0.0 );
    SetParmVal( wing, "Dihedral", group, dihedral );
    SetParmVal( wing, "Twist_Location", group, 0.0 );
    SetParmVal( wing, "Twist", group, tip_twist );
    string surf = GetXSecSurf( wing, 0 );
    ChangeXSecShape( surf, index, XS_FILE_AIRFOIL );
    SetAirfoilPnts( GetXSec( surf, index ), tip_upper, tip_lower );
    Update();
}
"""


_ADD_BODY = """\
// One body: circular sections along its profile. Their places along x and the heights of their
// centers are over its length, from its own nose tip.
string AddBody( const string &in name, double x, double y, double z, double length,
                array<double> &in station, array<double> &in height,
                array<double> &in diameter )
{
    string body = AddGeom( "FUSELAGE", "" );
    SetGeomName( body, name );
    SetParmVal( body, "X_Rel_Location", "XForm", x );
    SetParmVal( body, "Y_Rel_Location", "XForm", y );
    SetParmVal( body, "Z_Rel_Location", "XForm", z );
    SetParmVal( body, "Tess_W", "Shape", TESSELLATION );
    string body_surf = GetXSecSurf( body, 0 );
    while ( GetNumXSec( body_surf ) < int( station.length() ) ) { InsertXSec( body, 1, XS_CIRCLE ); }
    // The length comes after the sections, with an update: set before them, a length of
    // exactly 1 leaves one section where the default length of 30 puts it.
    SetParmVal( body, "Length", "Design", length );
    Update();
    ChangeXSecShape( body_surf, 0, XS_POINT );
    for ( uint i = 1; i < station.length(); i++ ) { ChangeXSecShape( body_surf, i, XS_CIRCLE ); }
    // Twice, because OpenVSP keeps each section between its neighbors.
    for ( int pass = 0; pass < 2; pass++ )
    {
        for ( uint i = 0; i < station.length(); i++ )
        { SetParmVal( GetXSecParm( GetXSec( body_surf, i ), "XLocPercent" ), station[i] ); }
    }
    for ( uint i = 1; i < station.length(); i++ )
    {
        SetParmVal( GetXSecParm( GetXSec( body_surf, i ), "ZLocPercent" ), height[i] );
        SetParmVal( GetXSecParm( GetXSec( body_surf, i ), "Circle_Diameter" ), diameter[i] );
    }
    // Straight lines between sections: a smooth fit overshoots along a long cylinder.
    for ( uint i = 0; i < station.length(); i++ )
    {
        string section = GetXSec( body_surf, i );
        SetParmVal( GetXSecParm( section, "AllSym" ), 1 );
        SetParmVal( GetXSecParm( section, "TopLStrength" ), 0 );
        SetParmVal( GetXSecParm( section, "TopRStrength" ), 0 );
    }
    SetParmVal( body, "CapUMaxOption", "EndCap", FLAT_END_CAP );
    return body;
}
""".replace("TESSELLATION", str(BODY_TESSELLATION))


def build_vspscript(shape: OuterShape, panels: tuple[VspPanel, ...]) -> str:
    """AngelScript that builds the vehicle in OpenVSP, saves it, measures it and exports it.

    Args:
        shape: Bodies and panels of the vehicle.
        panels: Wing geoms from :func:`vsp_panels`.

    Returns:
        The script text.
    """
    stem = file_stem(shape.vehicle)
    sections = {
        s.name: s for p in panels for s in (p.root_section, *(span.tip_section for span in p.spans))
    }
    lines = [
        f"// {shape.vehicle}: OpenVSP model written by YAADO.",
        "// Meters, in body axes from the nose tip: x aft, y starboard, z up.",
        f"// Build it with 'vspscript -script {stem}.vspscript', or in OpenVSP with File > Run Script.",
        f"// It saves {stem}.vsp3, measures the model into {stem}_compgeom.csv and exports {stem}.stl.",
        "",
        _ADD_BODY,
        _ADD_PANEL,
        "void main()",
        "{",
        "    //==== Bodies ====//",
    ]
    for index, (name, body) in enumerate(vsp_bodies(shape)):
        stations = body_stations(body)
        x, y, z = body.nose_tip
        lines += [
            f"    array<double> station_{index} = {_numbers([s.x / body.length for s in stations])};",
            f"    array<double> height_{index} = {_numbers([s.height / body.length for s in stations])};",
            f"    array<double> diameter_{index} = {_numbers([2.0 * s.radius for s in stations])};",
            (
                f'    AddBody( "{name}", {x:.8g}, {y:.8g}, {z:.8g}, {body.length:.8g}, '
                f"station_{index}, height_{index}, diameter_{index} );"
            ),
        ]
    lines.append("")
    if sections:
        lines.append("    //==== Sections: upper and lower points from the leading edge, unit chord ====//")
    variables: dict[str, str] = {}
    for index, (name, section) in enumerate(sections.items()):
        variable = f"section_{index}"
        variables[name] = variable
        upper, lower = airfoil_points(section)
        lines += [
            f"    // {name}",
            f"    array<vec3d> {variable}_upper = {_points(upper)};",
            f"    array<vec3d> {variable}_lower = {_points(lower)};",
        ]
    if panels:
        lines += ["", "    //==== Fins and wings ====//"]
    for index, panel in enumerate(panels):
        x, y, z = panel.root_le
        root = variables[panel.root_section.name]
        lines.append(
            f'    string wing_{index} = AddPanel( "{panel.name}", {x:.8g}, {y:.8g}, {z:.8g}, '
            f"{panel.rotation:.8g}, {panel.root_twist:.8g}, "
            f"{'true' if panel.mirrored else 'false'}, {root}_upper, {root}_lower );"
        )
        chord = panel.root_chord
        for number, span in enumerate(panel.spans, start=1):
            tip = variables[span.tip_section.name]
            lines.append(
                f"    AddSpan( wing_{index}, {number}, {span.length:.8g}, {chord:.8g}, "
                f"{span.tip_chord:.8g}, {span.sweep:.8g}, {span.dihedral:.8g}, "
                f"{span.tip_twist:.8g}, {tip}_upper, {tip}_lower );"
            )
            chord = span.tip_chord
    lines += [
        "",
        "    Update();",
        f'    WriteVSPFile( "{stem}.vsp3", SET_ALL );',
        "",
        "    //==== Measure and export ====//",
        "    ComputeCompGeom( SET_ALL, false, 0 );",
        f'    WriteResultsCSVFile( FindLatestResultsID( "Comp_Geom" ), "{stem}_compgeom.csv" );',
        f'    ExportFile( "{stem}.stl", SET_ALL, EXPORT_STL );',
        "",
        "    while ( GetNumTotalErrors() > 0 )",
        '    { ErrorObj error = PopLastError(); Print( "YAADO_ERROR " + error.GetErrorString() ); }',
        "}",
    ]
    return "\n".join(lines) + "\n"


def parse_compgeom(text: str) -> CompGeom:
    """Read the rows of an OpenVSP CompGeom results file.

    Raises:
        OpenVSPError: If a row is missing.
    """
    rows = {row[0]: row[1:] for row in csv.reader(io.StringIO(text)) if row}
    try:
        return CompGeom(
            names=tuple(rows["Comp_Name"]),
            volumes=tuple(float(v) for v in rows["Theo_Vol"]),
            areas=tuple(float(v) for v in rows["Theo_Area"]),
            wetted_areas=tuple(float(v) for v in rows["Wet_Area"]),
            total_volume=float(rows["Total_Theo_Vol"][0]),
            total_wetted_area=float(rows["Total_Wet_Area"][0]),
        )
    except (KeyError, IndexError, ValueError) as exc:
        raise OpenVSPError(f"OpenVSP's CompGeom file lacks {exc}") from exc


def read_stl(text: str) -> np.ndarray:
    """Triangles of an ASCII STL file, shape (n, 3, 3)."""
    vertices = re.findall(r"vertex\s+(\S+)\s+(\S+)\s+(\S+)", text)
    return np.array(vertices, dtype=float).reshape(-1, 3, 3)


class OpenVSPExporter(BaseAnalysis[OpenVSPExportResults]):
    """OpenVSP model of a vehicle's body, fins and placed wings.

    Example:
        analysis = OpenVSPExporter()
        analysis.setup(vehicle)
        results = analysis.execute()
        model = results.model_file
    """

    fidelity = FidelityLevel.LEVEL_1

    DEFAULT_FIN_THICKNESS_RATIO: ClassVar[float] = GmshMeshAnalysis.DEFAULT_FIN_THICKNESS_RATIO
    TIMEOUT_S: ClassVar[float] = 120.0
    #: Largest difference between OpenVSP's volume and YAADO's that counts as the same shape.
    VOLUME_TOLERANCE: ClassVar[float] = 0.02
    #: Largest difference between the surface of an OpenVSP body and YAADO's.
    AREA_TOLERANCE: ClassVar[float] = 0.05

    def __init__(self, name: str = "openvsp_model") -> None:
        super().__init__(name)
        self._shape: OuterShape | None = None
        self._panels: tuple[VspPanel, ...] = ()
        self._executable: str | None = None
        self._version: str | None = None
        self._assumptions: tuple[str, ...] = ()

    def _setup(
        self,
        vehicle: BaseVehicleConfig,
        *,
        surfaces: str | None = None,
        fin_roll_deg: float | None = None,
        fin_thickness_ratio: float = DEFAULT_FIN_THICKNESS_RATIO,
        body_name: str | None = None,
        build_model: bool = True,
        **kwargs: Any,
    ) -> None:
        """Resolve the vehicle shape and find OpenVSP.

        Args:
            vehicle: Vehicle with an axisymmetric body at the origin.
            surfaces: Comma-separated lifting surfaces to include, or ``none`` for the body
                alone. Defaults to every surface that is placed.
            fin_roll_deg: Angle of the first fin from up [deg]. Defaults to a cross for an
                even set and one fin up for an odd set.
            fin_thickness_ratio: Thickness over chord of fins that give none.
            body_name: Main body, if several are at the origin.
            build_model: Whether OpenVSP builds the model, if it is installed. Otherwise
                only the script is written.
            **kwargs: Not accepted; present for the ``BaseAnalysis`` signature.

        Raises:
            TypeError: If an unknown setting is passed.
            ValueError: If the shape cannot be resolved.
        """
        if kwargs:
            raise TypeError(f"Unknown settings for '{self.name}': {sorted(kwargs)}")
        shape = outer_shape_from_vehicle(
            vehicle,
            body_name=body_name,
            surfaces=parse_surfaces(surfaces),
            fin_roll=fin_roll_deg,
            fin_thickness_ratio=fin_thickness_ratio,
        )
        assumptions = list(shape.assumptions)
        self._executable, self._version = None, None
        if build_model:
            version, problem = openvsp_status()
            if problem is None:
                self._executable, self._version = openvsp_executable(), version
            else:
                assumptions.append(problem)
        self._shape = shape
        self._panels = vsp_panels(shape)
        self._assumptions = tuple(assumptions)
        self.logger.info(
            "OpenVSP model of '%s': %d bodies and %d other geoms, %s",
            vehicle.name,
            len(shape.bodies),
            len(self._panels),
            f"OpenVSP {self._version}" if self._executable else "script only",
        )

    def _compute(self) -> OpenVSPExportResults:
        """Write the script, and run it in the run folder (or a temporary one) if possible."""
        if self.logger.enabled:
            return self._export_into(self.logger.artifacts_dir)
        with tempfile.TemporaryDirectory(prefix="yaado_openvsp_") as folder:
            return self._export_into(Path(folder))

    def _export_into(self, folder: Path) -> OpenVSPExportResults:
        """Write the script into a folder and let OpenVSP build the model there."""
        shape = self._shape
        assert shape is not None
        stem = file_stem(shape.vehicle)
        script = f"{stem}.vspscript"
        (folder / script).write_text(build_vspscript(shape, self._panels), encoding="utf-8")
        bodies = vsp_bodies(shape)
        expected = {name: body.volume for name, body in bodies}
        expected.update({panel.name: panel_volume(panel) for panel in self._panels})

        measured: CompGeom | None = None
        if self._executable is not None:
            measured = self._run(folder, script, stem)
            self._check_areas(bodies, measured)
        assumptions = list(self._assumptions)

        components: list[OpenVSPComponent] = []
        geoms_of: dict[str, tuple[str, ...]] = {}
        for name, body in bodies:
            geoms_of[body.name] = (*geoms_of.get(body.name, ()), name)
        for panel in self._panels:
            geoms_of[panel.component] = (*geoms_of.get(panel.component, ()), panel.name)
        for component, geoms in geoms_of.items():
            volume = area = None
            if measured is not None:
                volume = sum(v for n, v in zip(measured.names, measured.volumes) if n in geoms)
                area = sum(a for n, a in zip(measured.names, measured.wetted_areas) if n in geoms)
            expected_volume = sum(expected[geom] for geom in geoms)
            if volume is not None and abs(volume / expected_volume - 1.0) > self.VOLUME_TOLERANCE:
                assumptions.append(
                    f"OpenVSP's '{component}' has {volume / expected_volume - 1.0:+.1%} of the "
                    "volume of YAADO's shape: check it in OpenVSP."
                )
            components.append(OpenVSPComponent(component, geoms, expected_volume, volume, area))

        expected_volume = sum(expected.values())
        volume = None if measured is None else measured.total_volume
        return OpenVSPExportResults(
            name=self.name,
            fidelity=self.fidelity,
            script_file=script,
            model_file=None if measured is None else f"{stem}.vsp3",
            stl_file=None if measured is None else f"{stem}.stl",
            openvsp_version=self._version if measured is not None else None,
            surfaces=tuple(sorted({panel.surface for panel in shape.panels})),
            left_out=shape.left_out,
            n_geoms=len(bodies) + len(self._panels),
            components=tuple(components),
            expected_volume=expected_volume,
            volume=volume,
            volume_error=None if volume is None else volume / expected_volume - 1.0,
            wetted_area=None if measured is None else measured.total_wetted_area,
            assumptions=tuple(assumptions),
        )

    def _check_areas(self, bodies: tuple[tuple[str, BodyShape], ...], measured: CompGeom) -> None:
        """Check that no body's surface folds back on itself, which leaves its volume right.

        Raises:
            OpenVSPError: If a body has another surface area than YAADO's shape.
        """
        areas = dict(zip(measured.names, measured.areas))
        for name, body in bodies:
            error = areas[name] / body_area(body) - 1.0
            if abs(error) > self.AREA_TOLERANCE:
                raise OpenVSPError(
                    f"OpenVSP's body '{name}' has {error:+.0%} of the surface of YAADO's shape: "
                    "its sections are in the wrong places."
                )

    def _run(self, folder: Path, script: str, stem: str) -> CompGeom:
        """Run the script with OpenVSP and read its CompGeom results.

        Raises:
            OpenVSPError: If OpenVSP fails, reports an error, or writes no results.
        """
        assert self._executable is not None
        try:
            done = run_process(
                [self._executable, "-script", script],
                cwd=folder,
                timeout=self.TIMEOUT_S,
                cancel_token=self.cancel_token,
            )
        except subprocess.TimeoutExpired as exc:
            raise OpenVSPError(f"OpenVSP did not finish within {self.TIMEOUT_S:g} s") from exc
        log = done.stdout + done.stderr
        (folder / "openvsp.log").write_text(log, encoding="utf-8")
        errors = [line.strip() for line in log.splitlines() if _ERROR_PATTERN.search(line)]
        results = folder / f"{stem}_compgeom.csv"
        if done.returncode != 0 or errors or not results.is_file():
            shown = errors or log.strip().splitlines()[-_LOG_LINES:]
            raise OpenVSPError(
                f"OpenVSP stopped with status {done.returncode} on {script}:\n"
                + "\n".join(shown[:_LOG_LINES])
            )
        self.logger.info("OpenVSP built %s.vsp3", stem)
        return parse_compgeom(results.read_text(encoding="utf-8"))

    def validate_results(self, results: OpenVSPExportResults) -> bool:
        """Check that OpenVSP built about the volume YAADO's shape has, when it ran."""
        if results.volume_error is None:
            return results.expected_volume > 0.0
        return abs(results.volume_error) <= self.VOLUME_TOLERANCE


def plot_model(triangles: np.ndarray, results: OpenVSPExportResults) -> Figure:
    """Draw the surface OpenVSP exported in three views and in 3-D.

    Args:
        triangles: Triangles of the exported STL, shape (n, 3, 3).
        results: Results of the run.

    Returns:
        The matplotlib Figure instance.
    """
    import matplotlib.pyplot as plt
    from matplotlib.collections import PolyCollection
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    points = triangles.reshape(-1, 3)
    low, high = points.min(axis=0), points.max(axis=0)
    extent = np.maximum(high - low, 1e-9)
    # Rows for the top and side views as tall as the full-width view at true scale, plus
    # room for the labels.
    top, side = (min(max(11.0 * float(extent[k] / extent[0]) + 0.9, 1.6), 7.0) for k in (1, 2))
    fig = plt.figure(figsize=(12.0, top + side + 5.5))
    grid = fig.add_gridspec(3, 2, height_ratios=(top, side, 5.0))
    views: list[tuple[Axes, int, int, str, str, str]] = [
        (fig.add_subplot(grid[0, :]), 0, 1, "Top", "x [m]", "y [m]"),
        (fig.add_subplot(grid[1, :]), 0, 2, "Side", "x [m]", "z [m]"),
        (fig.add_subplot(grid[2, 0]), 1, 2, "Rear, looking forward", "y [m]", "z [m]"),
    ]
    for ax, first, second, title, xlabel, ylabel in views:
        ax.add_collection(
            PolyCollection(
                list(triangles[:, :, [first, second]]),
                facecolors="#cde2fb",
                edgecolors="#2a78d6",
                linewidths=0.15,
            )
        )
        ax.autoscale_view()
        ax.set_aspect("equal", adjustable="box")
        ax.set_title(title)
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.grid(True, alpha=0.3)

    ax_3d = fig.add_subplot(grid[2, 1], projection="3d")
    ax_3d.add_collection3d(
        Poly3DCollection(triangles, facecolors="#cde2fb", edgecolors="#2a78d6", linewidths=0.1)
    )
    ranges = np.maximum(high - low, 0.02 * float((high - low).max()))
    middle = (low + high) / 2.0
    ax_3d.set_xlim(middle[0] - ranges[0] / 2, middle[0] + ranges[0] / 2)
    ax_3d.set_ylim(middle[1] - ranges[1] / 2, middle[1] + ranges[1] / 2)
    ax_3d.set_zlim(middle[2] - ranges[2] / 2, middle[2] + ranges[2] / 2)
    ax_3d.set_box_aspect(tuple(ranges))
    ax_3d.locator_params(axis="y", nbins=3)
    ax_3d.locator_params(axis="z", nbins=3)
    ax_3d.tick_params(labelsize=7)
    ax_3d.view_init(elev=22.0, azim=-58.0)
    ax_3d.set_title("3-D")

    measured = "" if results.volume_error is None else f", volume {results.volume_error:+.2%} from YAADO's"
    fig.suptitle(
        f"OpenVSP {results.openvsp_version} model: {results.n_geoms} geoms, "
        f"{len(triangles)} triangles{measured}"
    )
    fig.tight_layout()
    return fig
