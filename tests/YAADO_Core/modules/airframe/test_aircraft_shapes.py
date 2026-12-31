"""Tests for the outer shape of aircraft, on several layouts and in every tool that draws it."""

from __future__ import annotations

import itertools
import math

import numpy as np
import pytest

from Terminal.gui.shapes import vehicle_shape
from tests.YAADO_Core.modules.aircraft_layouts import (
    BOOM,
    FUSELAGE,
    LAYOUTS,
    RAISED,
    TAILPLANE,
    VERTICAL,
    WING,
    aircraft,
)
from YAADO_Core.modules.airframe.exposed_area import exposed_parts
from YAADO_Core.modules.airframe.generator_methods.openvsp import (
    OpenVSPExporter,
    openvsp_status,
)
from YAADO_Core.modules.airframe.gmsh_process import gmsh_problem, gmsh_session
from YAADO_Core.modules.airframe.mesher_methods.gmsh_euler import (
    GmshError,
    GmshMeshAnalysis,
    build_vehicle,
)
from YAADO_Core.modules.airframe.outer_shape import OuterShape, outer_shape_from_vehicle

needs_gmsh = pytest.mark.skipif(gmsh_problem() is not None, reason="Gmsh is not available")
needs_openvsp = pytest.mark.skipif(openvsp_status()[1] is not None, reason="OpenVSP is not installed")


def _shape(layout: str = "conventional", **parts: object) -> OuterShape:
    return outer_shape_from_vehicle(aircraft(layout, **parts))


@pytest.mark.parametrize("layout", LAYOUTS)
def test_every_layout_is_complete_and_symmetric(layout: str) -> None:
    shape = _shape(layout)
    assert shape.left_out == ()
    assert {panel.surface for panel in shape.panels} == set(LAYOUTS[layout]["aero_surfaces"])
    assert {body.name for body in shape.bodies} == set(LAYOUTS[layout]["bodies"])
    assert shape.has_symmetry_plane


@needs_gmsh
@pytest.mark.parametrize("layout", LAYOUTS)
def test_the_solid_fills_the_same_box_as_the_3d_view(layout: str) -> None:
    vehicle = aircraft(layout)
    drawn = np.vstack([np.array(p.vertices).reshape(-1, 3) for p in vehicle_shape(vehicle).parts])
    with gmsh_session("layout") as gmsh:
        solid = build_vehicle(gmsh, outer_shape_from_vehicle(vehicle))
        box = np.array(gmsh.model.occ.getBoundingBox(3, solid)).reshape(2, 3)
    assert box[0] == pytest.approx(drawn.min(axis=0), abs=2e-3)
    assert box[1] == pytest.approx(drawn.max(axis=0), abs=2e-3)


@needs_gmsh
@needs_openvsp
@pytest.mark.parametrize("layout", ["twin_boom", "canard", "cranked", "raised_tail"])
def test_gmsh_and_openvsp_agree_on_the_wetted_area(layout: str) -> None:
    vehicle = aircraft(layout)
    mesh, model = GmshMeshAnalysis(), OpenVSPExporter()
    mesh.setup(vehicle, enable_logging=False, cells_per_diameter=6, farfield_lengths=4.0)
    model.setup(vehicle, enable_logging=False)
    meshed, exported = mesh.execute(), model.execute()
    assert exported.volume_error == pytest.approx(0.0, abs=0.01)
    assert exported.wetted_area == pytest.approx(meshed.wetted_area + meshed.base_area, rel=0.01)


def test_incidence_and_twist_turn_the_chords_about_their_leading_edges() -> None:
    starboard = _shape().panels[0]
    root, tip = (points([[0.0, 0.0], [1.0, 0.0]]) for points in (starboard.root_points, starboard.tip_points))
    assert root[0] == pytest.approx((0.45, 0.0, 0.0))
    # 2 deg of incidence puts the trailing edge down; 2 deg of washout cancels it at the tip.
    assert root[1, 2] == pytest.approx(-0.375 * math.sin(math.radians(2.0)) * math.cos(math.radians(3.0)))
    assert tip[1, 2] == pytest.approx(tip[0, 2])


def test_the_panels_of_a_cranked_wing_share_their_sections() -> None:
    wing = [panel for panel in _shape("cranked").panels if panel.surface == "wing"]
    outline = [[0.0, 0.0], [0.3, 0.06], [0.3, -0.05], [1.0, 0.0]]
    for half in (wing[:3], wing[3:]):
        assert len({panel.is_port for panel in half}) == 1
        assert [panel.is_outermost for panel in half] == [False, False, True]
        for inner, outer in itertools.pairwise(half):
            assert inner.outer_fraction == outer.inner_fraction
            assert outer.root_points(outline) == pytest.approx(inner.tip_points(outline), abs=1e-12)
    starboard, port = wing[2].tip_points(outline), wing[5].tip_points(outline)
    assert port == pytest.approx(starboard * [1.0, -1.0, 1.0])


def test_a_break_that_changes_nothing_changes_no_surface() -> None:
    # On the straight line between the root and the tip, at taper 0.6 and twist -2 deg.
    same = {"span_fraction": 0.3, "chord_ratio": 0.88, "sweep": 0.0, "twist": -0.6}
    plain, broken = (
        exposed_parts(_shape(aero_surfaces={"wing": {**WING, "breaks": breaks}}))
        for breaks in ([], [same])
    )
    for before, after in zip(plain, broken, strict=True):
        assert after.wetted_area == pytest.approx(before.wetted_area, rel=2e-3)
        assert after.length == pytest.approx(before.length, rel=2e-3)


def test_a_central_fin_is_one_panel_that_starts_inside_the_body() -> None:
    fin = next(panel for panel in _shape().panels if panel.surface == "fin")
    assert fin.span_direction == pytest.approx((0.0, 0.0, 1.0))
    assert fin.tip_points([[0.0, 0.0]])[0, 2] == pytest.approx(0.33)
    assert fin.root_extension > 0.0


def test_a_fin_above_a_narrowing_tail_is_extended_down_to_it() -> None:
    surfaces = {"wing": WING, "fin": {**VERTICAL, "root_z": 0.05}}
    shape = _shape(aero_surfaces=surfaces)
    assert any("root of 'fin' is off the surface of 'fuselage'" in note for note in shape.assumptions)


def test_a_cambered_or_offset_central_fin_breaks_the_symmetry() -> None:
    for change in ({"airfoil_root": "NACA2412"}, {"incidence": 2.0}, {"root_y": 0.05}):
        assert not _shape(aero_surfaces={"fin": {**VERTICAL, **change}}).has_symmetry_plane


def test_a_single_boom_breaks_the_symmetry_and_a_pair_keeps_it() -> None:
    single = _shape(bodies={"fuselage": FUSELAGE, "boom": {**BOOM, "mirrored": False}})
    assert not single.has_symmetry_plane
    pair = _shape(bodies={"fuselage": FUSELAGE, "boom": BOOM})
    assert pair.has_symmetry_plane
    assert [body.nose_tip for body in pair.attached] == [(0.5, 0.35, 0.02), (0.5, -0.35, 0.02)]
    assert pair.length == pytest.approx(1.8)


def test_the_tail_cone_narrows_the_body_and_its_volume() -> None:
    body = _shape().body
    assert body.radius_at(0.9) == pytest.approx(0.1)
    assert body.radius_at(1.25) == pytest.approx((0.1 + 0.025) / 2.0)
    assert body.base_radius == 0.025
    assert body.radius_at(1.6) == pytest.approx(0.025)
    x = np.linspace(0.0, 1.6, 20001)
    radii = np.array([body.radius_at(float(v)) for v in x])
    assert body.volume == pytest.approx(float(np.trapezoid(math.pi * radii**2, x)), rel=1e-4)


def test_a_smooth_tail_has_no_corner_and_can_rise() -> None:
    body = _shape(bodies={"fuselage": RAISED}).body
    x = np.linspace(0.0, body.length, 20001)
    radii = np.array([body.radius_at(float(v)) for v in x])
    heights = np.array([body.height_at(float(v)) for v in x])
    assert body.volume == pytest.approx(float(np.trapezoid(math.pi * radii**2, x)), rel=1e-4)

    # Behind the nose the slope changes gradually, up to 4/3 of the mean one of the tail.
    slopes = np.gradient(radii, x)[x > 0.3][:-1]
    assert np.abs(np.diff(slopes)).max() < 1e-3
    assert slopes.min() == pytest.approx(-4.0 / 3.0 * 0.075 / 0.7, rel=1e-3)
    assert (radii[-1], heights[-1]) == (pytest.approx(0.025), pytest.approx(0.075))
    assert (heights + radii)[x > 0.25] == pytest.approx(0.1)  # the top stays level
    assert body.upsweep == pytest.approx(math.degrees(math.atan2(0.075, 0.7)))


def test_a_steep_tail_reaches_farther_than_the_body_is_wide() -> None:
    body = _shape(bodies={"fuselage": {**RAISED, "tail_rise": 0.3}}).body
    assert body.reach == pytest.approx(0.325)
    assert body.max_radius == pytest.approx(0.1)


def test_a_fin_on_top_of_a_raised_tail_stands_on_it() -> None:
    fin = {"fin": {**VERTICAL, "root_z": 0.098}}
    raised = _shape(bodies={"fuselage": RAISED}, aero_surfaces=fin)
    straight = _shape(aero_surfaces=fin)
    assert not any("off the surface" in note for note in raised.assumptions)
    assert raised.panels[0].root_extension > 0.0
    assert straight.panels[0].root_extension == 0.0  # in the air, far above the cone


def test_the_body_of_the_vehicle_is_the_one_at_the_origin() -> None:
    twin = aircraft("twin_boom")
    assert twin.main_body()[0] == "pod"
    with pytest.raises(ValueError, match="no main body 'boom'"):
        twin.main_body("boom")
    two = aircraft("conventional", bodies={"a": FUSELAGE, "b": FUSELAGE})
    with pytest.raises(ValueError, match="multiple components"):
        two.main_body()
    shape = outer_shape_from_vehicle(two, body_name="a")
    assert shape.attached == ()
    assert any("'b' is in the same place as 'a'" in note for note in shape.assumptions)


@needs_gmsh
def test_a_tailplane_in_the_air_is_reported() -> None:
    loose = {"wing": WING, "tailplane": {**TAILPLANE, "root_z": 0.5}}
    with gmsh_session("loose") as gmsh, pytest.raises(GmshError, match="do not all touch"):
        build_vehicle(gmsh, _shape(aero_surfaces=loose))
