"""Tests for the OpenVSP model of a vehicle."""

from __future__ import annotations

import itertools
import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe import outer_shape as outer_shape_module
from YAADO_Core.modules.airframe.airfoil_sections import double_wedge
from YAADO_Core.modules.airframe.containers import OpenVSPExportResults
from YAADO_Core.modules.airframe.generator_methods import openvsp
from YAADO_Core.modules.airframe.generator_methods.openvsp import (
    NOSE_STATIONS,
    OpenVSPError,
    OpenVSPExporter,
    VspPanel,
    VspSpan,
    airfoil_points,
    body_stations,
    build_vspscript,
    panel_volume,
    parse_compgeom,
    plot_model,
    read_stl,
    section_area,
    vsp_panels,
)
from YAADO_Core.modules.airframe.outer_shape import (
    BodyStation,
    outer_shape_from_vehicle,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
HARPOON = REPO_ROOT / "Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml"
ALVRJ = REPO_ROOT / "Hangar/examples/ALVRJ/ALVRJ.toml"

needs_openvsp = pytest.mark.skipif(
    openvsp.openvsp_status()[1] is not None, reason="OpenVSP's vspscript is not available"
)

BODY = {"type": "axisymmetric_body", "length": 2.0, "diameter": 0.2, "nose_type": "hemispherical",
        "nose_length": 0.08, "nose_diameter": 0.16}
FINS = {"type": "fins", "count": 3, "span": 0.15, "sweep": 30.0, "chord_root": 0.25,
        "chord_tip": 0.1, "airfoil": "NACA0010"}
WING = {"type": "wing", "aspect_ratio": 8.0, "sweep": 5.0, "taper_ratio": 0.6, "span": 1.6,
        "dihedral": 4.0, "airfoil_root": "NACA2412", "airfoil_tip": "NACA2410",
        "root_le_from_nose": 0.6}


def _vehicle(**surfaces: dict[str, Any]) -> BaseVehicleConfig:
    return BaseVehicleConfig.model_validate(
        {"name": "Test Rocket", "bodies": {"tube": BODY}, "aero_surfaces": surfaces}
    )


def test_the_body_sections_follow_the_profile_with_a_ring_at_a_narrower_nose() -> None:
    body = outer_shape_from_vehicle(_vehicle()).body
    stations = body_stations(body)
    assert stations[0] == BodyStation(0.0, 0.0, 0.0)
    assert len(stations) == NOSE_STATIONS + 2
    nose_base = stations[NOSE_STATIONS - 1]
    assert (nose_base.x, nose_base.radius) == (0.08, pytest.approx(0.08))
    assert stations[NOSE_STATIONS].radius == 0.1  # the ring, just behind it
    assert stations[-1] == BodyStation(2.0, 0.1, 0.0)
    assert all(b.x > a.x for a, b in itertools.pairwise(stations))


def test_the_body_sections_follow_a_transition_to_a_wider_nose() -> None:
    cone = {**BODY, "nose_length": 0.3, "nose_diameter": 0.3, "transition_length": 0.4}
    vehicle = BaseVehicleConfig.model_validate({"name": "Wide", "bodies": {"tube": cone}})
    stations = body_stations(outer_shape_from_vehicle(vehicle).body)
    assert [(s.x, s.radius) for s in stations[NOSE_STATIONS - 1 :]] == [
        pytest.approx((0.3, 0.15)), pytest.approx((0.7, 0.1)), pytest.approx((2.0, 0.1))
    ]
    assert all(b.x > a.x for a, b in itertools.pairwise(stations))


def test_the_body_sections_follow_a_raised_tail_in_the_script() -> None:
    tail = {**BODY, "tail_length": 0.8, "tail_diameter": 0.05, "tail_type": "smooth", "tail_rise": 0.075}
    vehicle = BaseVehicleConfig.model_validate({"name": "Raised", "bodies": {"tube": tail}})
    shape = outer_shape_from_vehicle(vehicle)
    stations = body_stations(shape.body)
    end = stations[-1]
    assert (end.x, end.radius, end.height) == (2.0, pytest.approx(0.025), pytest.approx(0.075))
    top = [s.height + s.radius for s in stations if s.x >= 0.1]
    assert top == pytest.approx([0.1] * len(top))  # level
    script = build_vspscript(shape, ())
    heights = next(line for line in script.splitlines() if "height_0 =" in line)
    assert heights.rstrip("}; ").endswith(" 0.0375")  # over the length of the body


def test_every_fin_is_a_geom_turned_to_its_angle_with_its_root_inside_the_body() -> None:
    shape = outer_shape_from_vehicle(_vehicle(tail=FINS))
    panels = vsp_panels(shape)
    assert [p.name for p in panels] == ["tail_1", "tail_2", "tail_3"]
    # An odd set has its first fin up: span from +y turned 90 deg about x.
    assert [p.rotation for p in panels] == pytest.approx([90.0, -30.0, -150.0])
    for panel in panels:
        assert -180.0 < panel.rotation <= 180.0
        assert not panel.mirrored
        _, y, z = panel.root_le
        assert math.hypot(y, z) < 0.1  # just inside the body
        assert len(panel.spans) == 1 and panel.spans[0].length > 0.15


def test_rotations_stay_within_the_range_openvsp_accepts() -> None:
    shape = outer_shape_from_vehicle(_vehicle(tail={**FINS, "count": 4}), fin_roll=10.0)
    assert [p.rotation for p in vsp_panels(shape)] == pytest.approx([80.0, -10.0, -100.0, 170.0])


def test_a_wing_is_one_mirrored_geom_with_its_dihedral() -> None:
    shape = outer_shape_from_vehicle(_vehicle(main=WING))
    (wing,) = vsp_panels(shape)
    assert wing.name == "main" and wing.mirrored
    assert wing.rotation == pytest.approx(4.0)
    assert wing.root_le == (0.6, 0.0, 0.0)
    (only,) = wing.spans
    assert only.length == pytest.approx(0.8)  # half the span, along the wing
    assert wing.root_section.name != only.tip_section.name


def test_a_wing_with_breaks_is_one_geom_with_a_part_per_station() -> None:
    breaks = [
        {"span_fraction": 0.25, "chord_ratio": 1.0, "sweep": 0.0},
        {"span_fraction": 0.75, "chord_ratio": 0.8, "sweep": 20.0, "dihedral": 60.0},
    ]
    shape = outer_shape_from_vehicle(_vehicle(main={**WING, "sweep": 0.0, "breaks": breaks}))
    (wing,) = vsp_panels(shape)
    assert [part.length for part in wing.spans] == pytest.approx([0.2, 0.4, 0.2])
    assert [part.dihedral for part in wing.spans] == pytest.approx([0.0, 0.0, 56.0])
    script = build_vspscript(shape, (wing,))
    assert script.count("    AddSpan( wing_0, ") == 3


def test_a_double_wedge_gets_points_along_its_sides_and_a_sharp_corner() -> None:
    upper, lower = airfoil_points(double_wedge(0.04))
    assert upper[0] == (0.0, 0.0) and upper[-1] == (1.0, 0.0)
    assert upper.count((0.5, 0.02)) == 2
    assert len(upper) == len(lower) == 2 * openvsp.STRAIGHT_POINTS + 2
    assert all(abs(y - 0.04 * min(x, 1.0 - x)) < 1e-12 for x, y in upper)
    assert section_area(double_wedge(0.04)) == pytest.approx(0.02)


def test_the_volume_of_a_rectangular_fin() -> None:
    section = double_wedge(0.04)
    span = VspSpan(length=0.3, tip_chord=0.2, sweep=0.0, dihedral=0.0, tip_section=section)
    panel = VspPanel("fin", "fin", (0.0, 0.0, 0.0), 0.0, 0.2, section, (span,), False)
    assert panel_volume(panel) == pytest.approx(0.3 * 0.2**2 * 0.02)
    assert panel_volume(replace(panel, mirrored=True)) == pytest.approx(2.0 * panel_volume(panel))
    longer = replace(panel, spans=(span, span))
    assert panel_volume(longer) == pytest.approx(2.0 * panel_volume(panel))


def test_the_script_builds_saves_measures_and_exports_the_model() -> None:
    shape = outer_shape_from_vehicle(_vehicle(tail=FINS, main=WING))
    script = build_vspscript(shape, vsp_panels(shape))
    assert script.startswith("// Test Rocket: OpenVSP model written by YAADO.")
    assert 'AddGeom( "FUSELAGE", "" )' in script
    assert 'AddBody( "tube", 0, 0, 0,' in script
    assert script.count(' = AddPanel( "') == 4
    assert 'AddPanel( "main", 0.6, 0, 0, 4,' in script
    assert script.count("array<vec3d> section_") == 6  # NACA 0010, 2412 and 2410, upper and lower
    assert 'WriteVSPFile( "Test_Rocket.vsp3", SET_ALL );' in script
    assert '"Test_Rocket_compgeom.csv"' in script
    assert 'ExportFile( "Test_Rocket.stl", SET_ALL, EXPORT_STL );' in script
    assert "YAADO_ERROR" in script


COMPGEOM = """Results_Name,Comp_Geom
Comp_Name,tube,tail_1,main,main
Theo_Vol,0.06,0.001,0.0025,0.0025
Theo_Area,1.25,0.17,0.28,0.28
Wet_Area,1.2,0.16,0.27,0.27
Total_Theo_Vol,0.066
Total_Wet_Area,1.9
"""


def test_compgeom_results_are_read() -> None:
    results = parse_compgeom(COMPGEOM)
    assert results.names == ("tube", "tail_1", "main", "main")
    assert results.volumes == (0.06, 0.001, 0.0025, 0.0025)
    assert results.total_wetted_area == 1.9
    with pytest.raises(OpenVSPError, match="Total_Theo_Vol"):
        parse_compgeom(COMPGEOM.replace("Total_Theo_Vol,0.066\n", ""))


def test_stl_triangles_are_read() -> None:
    text = "solid\n facet normal 0 0 1\n  outer loop\n   vertex 0 0 0\n   vertex 1 0 0\n" \
           "   vertex 0 1 0\n  endloop\n endfacet\nendsolid\n"
    triangles = read_stl(text)
    assert triangles.shape == (1, 3, 3)
    assert triangles[0, 1].tolist() == [1.0, 0.0, 0.0]


def test_without_openvsp_only_the_script_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(openvsp, "openvsp_status", lambda: (None, openvsp.MISSING_MESSAGE))
    analysis = OpenVSPExporter()
    analysis.setup(_vehicle(tail=FINS))
    results = analysis.execute()
    assert results.model_file is None and results.volume is None and results.volume_error is None
    assert results.script_file == "Test_Rocket.vspscript"
    assert (analysis.logger.artifacts_dir / "Test_Rocket.vspscript").is_file()
    assert openvsp.MISSING_MESSAGE in results.assumptions
    assert results.n_geoms == 4
    assert [c.name for c in results.components] == ["tube", "tail"]


def test_a_missing_vspscript_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(openvsp, "openvsp_executable", lambda: None)
    assert openvsp.openvsp_status() == (None, openvsp.MISSING_MESSAGE)
    assert openvsp.MISSING_MESSAGE.endswith(openvsp.INSTALL_URL)


def test_unknown_settings_are_refused() -> None:
    with pytest.raises(TypeError, match="Unknown settings"):
        OpenVSPExporter().setup(_vehicle(), enable_logging=False, mach=0.3)


def test_a_vehicle_without_a_body_cannot_be_modeled() -> None:
    with pytest.raises(ValueError):
        OpenVSPExporter().setup(BaseVehicleConfig(name="Glider"), enable_logging=False)


def _built(vehicle: BaseVehicleConfig) -> tuple[OpenVSPExportResults, Path]:
    analysis = OpenVSPExporter()
    analysis.setup(vehicle)
    return analysis.execute(), analysis.logger.artifacts_dir


@needs_openvsp
@pytest.mark.parametrize("toml", [HARPOON, ALVRJ], ids=["Harpoon", "ALVRJ"])
def test_openvsp_builds_the_examples_with_yaados_volumes(
    toml: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    results, artifacts = _built(BaseVehicleConfig.from_toml(toml))
    assert results.openvsp_version is not None
    assert results.volume_error is not None and abs(results.volume_error) < 0.01
    for component in results.components:
        assert component.volume is not None and component.wetted_area is not None
        assert component.volume == pytest.approx(component.expected_volume, rel=0.01)
    for name in (results.script_file, results.model_file, results.stl_file):
        assert name is not None and (artifacts / name).is_file()
    assert (artifacts / "openvsp.log").is_file()


@needs_openvsp
@pytest.mark.parametrize("length", [0.5, 1.0, 30.0])
def test_openvsp_builds_a_body_of_any_length(
    length: float, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    vehicle = BaseVehicleConfig.model_validate(
        {"name": "Tube", "bodies": {"tube": {**BODY, "length": length}}}
    )
    results, artifacts = _built(vehicle)
    assert results.stl_file is not None
    points = read_stl((artifacts / results.stl_file).read_text()).reshape(-1, 3)
    assert points[:, 0].min() == pytest.approx(0.0, abs=1e-6)
    assert points[:, 0].max() == pytest.approx(length)


@needs_openvsp
def test_a_body_that_folds_back_on_itself_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    def folded(*args: Any) -> str:
        length = 'SetParmVal( body, "Length", "Design", length );'
        first = 'SetGeomName( body, name );'
        script = build_vspscript(*args)
        assert script.count(length) == script.count(first) == 1
        return script.replace(length, "").replace(first, f"{first}\n    {length}")

    monkeypatch.setattr(openvsp, "build_vspscript", folded)
    vehicle = BaseVehicleConfig.model_validate(
        {"name": "Tube", "bodies": {"tube": {**BODY, "length": 1.0}}}
    )
    with pytest.raises(OpenVSPError, match="'tube' has .* of the surface"):
        _built(vehicle)


@needs_openvsp
def test_openvsp_builds_an_odd_fin_set_a_nose_step_and_a_cambered_wing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import matplotlib.pyplot as plt

    monkeypatch.chdir(tmp_path)
    results, artifacts = _built(_vehicle(tail=FINS, main=WING))
    assert results.n_geoms == 5
    assert results.volume_error is not None and abs(results.volume_error) < 0.01
    for component in results.components:
        assert component.volume == pytest.approx(component.expected_volume, rel=0.015)
    assert results.stl_file is not None
    figure = plot_model(read_stl((artifacts / results.stl_file).read_text()), results)
    assert len(figure.axes) == 4
    plt.close(figure)


@needs_openvsp
def test_an_openvsp_error_stops_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    def broken(*args: object) -> str:
        return 'void main()\n{\n    string w = AddGeom( "WING", "" );\n' \
               '    SetParmVal( w, "NoSuchParm", "XSec_1", 1.0 );\n}\n'

    monkeypatch.setattr(openvsp, "build_vspscript", broken)
    with pytest.raises(OpenVSPError, match="Can't Find Parm"):
        _built(_vehicle())


def test_the_outer_shape_module_is_the_geometry_source() -> None:
    """The model uses the mesher's shape, so a change there reaches OpenVSP too."""
    assert openvsp.outer_shape_from_vehicle is outer_shape_module.outer_shape_from_vehicle
