"""Tests for the mass, center of gravity and inertia buildup."""

from __future__ import annotations

import math
import tomllib
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.YAADO_Core.modules.aircraft_layouts import LAYOUTS, WING, aircraft
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.airfoil_sections import double_wedge
from YAADO_Core.modules.airframe.containers import InertiaBuildupResults
from YAADO_Core.modules.airframe.gmsh_process import gmsh_problem, gmsh_session
from YAADO_Core.modules.airframe.mass_methods.inertia_buildup import (
    BodyFill,
    InertiaBuildupAnalysis,
    Piece,
    body_per_unit_mass,
    combine,
    cylinder_inertia,
    format_mass_properties_toml,
    panel_plate,
    point_piece,
    surface_piece,
)
from YAADO_Core.modules.airframe.mesher_methods.gmsh_euler import build_vehicle
from YAADO_Core.modules.airframe.outer_shape import (
    BodyShape,
    OuterShape,
    Panel,
    default_fin_roll,
)

REPO_ROOT = Path(__file__).resolve().parents[5]
HARPOON = REPO_ROOT / "Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml"
ALVRJ = REPO_ROOT / "Hangar/examples/ALVRJ/ALVRJ.toml"


def _cone(length: float, radius: float) -> BodyShape:
    return BodyShape("cone", length, radius, "conical", length, radius)


def _cone_cylinder(nose: float, tail: float, radius: float) -> BodyShape:
    return BodyShape("cc", nose + tail, radius, "conical", nose, radius)


BODY: dict[str, Any] = {
    "type": "axisymmetric_body", "length": 2.0, "diameter": 0.2, "nose_type": "conical", "nose_length": 0.5,
}


def _motor(mass: float, cg_from_nose: float, **data: Any) -> dict[str, Any]:
    """Solid motor, 1 m long and as wide as the body."""
    return {
        "type": "solid_motor", "isp_vacuum": 250.0, "isp_sl": 230.0, "propellant_mass": 40.0,
        "burn_time": 2.0, "thrust_mean": 45000.0, "thrust_peak": 50000.0, "propellant_density": 1700.0,
        "casing_length": 1.0, "casing_diameter": 0.2,
        "mass": {"type": "mass", "cg_from_nose": cg_from_nose, "total_mass": mass, **data},
    }


def _build(vehicle: dict[str, Any], **settings: Any) -> InertiaBuildupAnalysis:
    analysis = InertiaBuildupAnalysis()
    analysis.setup(BaseVehicleConfig.model_validate(vehicle), enable_logging=False, **settings)
    return analysis


def test_solid_cone_matches_closed_form() -> None:
    length, radius = 2.0, 0.3
    cone = body_per_unit_mass(_cone(length, radius), "solid")
    assert cone.cg == pytest.approx([0.75 * length, 0.0, 0.0], rel=1e-6)
    assert cone.inertia[0, 0] == pytest.approx(0.3 * radius**2, rel=1e-6)
    assert cone.inertia[1, 1] == pytest.approx(3.0 * (4.0 * radius**2 + length**2) / 80.0, rel=1e-6)


def test_cone_cylinder_matches_composite_closed_form() -> None:
    nose, tail, radius = 0.8, 1.7, 0.2
    cone_mass = math.pi * radius**2 * nose / 3.0
    cylinder_mass = math.pi * radius**2 * tail
    cone_transverse = 3.0 * cone_mass * (4.0 * radius**2 + nose**2) / 80.0
    cone = Piece(
        cone_mass,
        np.array([0.75 * nose, 0.0, 0.0]),
        np.diag([0.3 * cone_mass * radius**2, cone_transverse, cone_transverse]),
    )
    cylinder = Piece(
        cylinder_mass,
        np.array([nose + tail / 2.0, 0.0, 0.0]),
        cylinder_inertia(cylinder_mass, tail, 2.0 * radius),
    )
    expected = combine([cone, cylinder])
    unit = body_per_unit_mass(_cone_cylinder(nose, tail, radius), "solid")
    assert unit.cg == pytest.approx(expected.cg, rel=1e-5)
    assert unit.inertia == pytest.approx(expected.inertia / expected.mass, rel=1e-5)


def test_solid_cylinder_and_thin_rod_limits() -> None:
    mass, length, diameter = 12.0, 3.0, 0.4
    inertia = cylinder_inertia(mass, length, diameter)
    assert inertia[0, 0] == pytest.approx(mass * (diameter / 2.0) ** 2 / 2.0)
    assert inertia[1, 1] == pytest.approx(mass * (3.0 * (diameter / 2.0) ** 2 + length**2) / 12.0)
    rod = cylinder_inertia(mass, length, 1e-9)
    assert rod[1, 1] == pytest.approx(mass * length**2 / 12.0, rel=1e-9)
    assert rod[0, 0] == pytest.approx(0.0, abs=1e-9)


def test_rectangular_plate_matches_closed_form() -> None:
    span, chord, mass = 0.6, 0.2, 2.0
    panel = Panel(
        surface="fin", is_wing=False, angle=90.0, root_le=1.0, root_offset=0.0,
        root_chord=chord, tip_le=1.0, tip_offset=span, tip_chord=chord,
        root_section=double_wedge(0.04), tip_section=double_wedge(0.04),
    )
    piece = surface_piece([panel], mass)
    assert piece.mass == pytest.approx(mass)
    assert piece.cg == pytest.approx([1.0 + chord / 2.0, span / 2.0, 0.0])
    assert piece.inertia[0, 0] == pytest.approx(mass * span**2 / 12.0)
    assert piece.inertia[1, 1] == pytest.approx(mass * chord**2 / 12.0)
    assert piece.inertia[2, 2] == pytest.approx(mass * (span**2 + chord**2) / 12.0)
    assert piece.inertia[0, 1] == pytest.approx(0.0, abs=1e-12)


def test_right_triangle_plate_has_its_product_of_inertia() -> None:
    span, chord, mass = 0.5, 0.3, 1.0
    panel = Panel(
        surface="fin", is_wing=False, angle=90.0, root_le=0.0, root_offset=0.0,
        root_chord=chord, tip_le=0.0, tip_offset=span, tip_chord=0.0,
        root_section=double_wedge(0.04), tip_section=double_wedge(0.04),
    )
    plate = panel_plate(panel, mass / (span * chord / 2.0))
    assert plate.cg == pytest.approx([chord / 3.0, span / 3.0, 0.0])
    assert plate.inertia[0, 0] == pytest.approx(mass * span**2 / 18.0)
    assert plate.inertia[1, 1] == pytest.approx(mass * chord**2 / 18.0)
    assert plate.inertia[0, 1] == pytest.approx(mass * span * chord / 36.0)


def test_four_equal_fins_are_symmetric() -> None:
    fins = {
        "type": "fins", "count": 4, "span": 0.2, "sweep": 30.0, "chord_root": 0.3,
        "chord_tip": 0.1, "root_le_from_nose": 1.5,
        "mass": {"type": "mass", "cg_from_nose": 1.8, "total_mass": 4.0},
    }
    analysis = _build({"name": "Four", "bodies": {"tube": BODY}, "aero_surfaces": {"fins": fins},
                       "mass_properties": {"type": "mass", "cg_from_nose": 1.8, "total_mass": 4.0}},
                      components="fins")
    fin_piece = analysis.build.parts[0].piece
    assert default_fin_roll(4) == pytest.approx(45.0)
    assert fin_piece.inertia[1, 1] == pytest.approx(fin_piece.inertia[2, 2], rel=1e-9)
    assert np.allclose(fin_piece.inertia[[0, 0, 1], [1, 2, 2]], 0.0, atol=1e-12)


def test_parallel_axis_rule_with_offset_point() -> None:
    total = combine([point_piece(1.0, [0.0, 0.0, 0.0]), point_piece(3.0, [2.0, 0.0, 0.0])])
    assert total.cg == pytest.approx([1.5, 0.0, 0.0])
    assert total.inertia[1, 1] == pytest.approx(3.0)
    assert total.inertia[2, 2] == pytest.approx(3.0)
    assert total.inertia[0, 0] == pytest.approx(0.0)


def test_harpoon_example_closes_mass_and_cg() -> None:
    analysis = InertiaBuildupAnalysis()
    analysis.setup(BaseVehicleConfig.from_toml(HARPOON), enable_logging=False)
    results = analysis.execute()
    assert results.total_mass == pytest.approx(520.0)
    assert results.cg_from_nose == pytest.approx(2.05, abs=1e-6)
    assert results.burnout_total_mass == pytest.approx(450.0)
    assert {part.name for part in results.parts} == {
        "fuselage", "sustainer", "launch_booster", "mid_body_wings", "aft_control_fins"
    }
    assert any("planar_equivalent" in note for note in results.assumptions)
    assert any(note.startswith("The body takes the 294 kg") for note in results.assumptions)
    assert analysis.validate_results(results)


def test_alvrj_example_runs() -> None:
    analysis = InertiaBuildupAnalysis()
    analysis.setup(BaseVehicleConfig.from_toml(ALVRJ), enable_logging=False)
    results = analysis.execute()
    assert results.total_mass == pytest.approx(1020.0)
    assert results.cg_from_nose == pytest.approx(2.1, abs=1e-6)
    assert results.burnout_total_mass == pytest.approx(748.0)
    assert results.radius_of_gyration_pitch == pytest.approx(math.sqrt(results.iyy / 1020.0))
    text = format_mass_properties_toml(results)
    assert "[mass_properties.inertia]" in text


def test_mass_properties_table_round_trips_through_toml() -> None:
    analysis = InertiaBuildupAnalysis()
    analysis.setup(BaseVehicleConfig.from_toml(HARPOON), enable_logging=False)
    results = analysis.execute()
    table = tomllib.loads(format_mass_properties_toml(results))["mass_properties"]
    rebuilt = BaseVehicleConfig.model_validate({"name": "Round", "mass_properties": table})
    assert rebuilt.mass_properties is not None
    assert rebuilt.mass_properties.inertia is not None
    assert rebuilt.mass_properties.inertia.ixx == pytest.approx(results.ixx, rel=1e-8)
    assert rebuilt.mass_properties.cg_from_nose == pytest.approx(results.cg_from_nose, rel=1e-8)


def _vehicle(
    body: dict[str, Any], motor: dict[str, Any] | None = None, total: tuple[float, float] | None = None
) -> dict[str, Any]:
    """Vehicle with a body, and maybe a motor and a total mass with its center of gravity."""
    vehicle: dict[str, Any] = {"name": "Rocket", "bodies": {"tube": body}}
    if motor is not None:
        vehicle["propulsion"] = {"motor": motor}
    if total is not None:
        vehicle["mass_properties"] = {"type": "mass", "total_mass": total[0], "cg_from_nose": total[1]}
    return vehicle


def test_a_balanced_body_keeps_its_own_data() -> None:
    inertia = {"ixx": 2.0, "iyy": 90.0, "izz": 90.0}
    body = {**BODY, "mass": {"type": "mass", "cg_from_nose": 1.0, "total_mass": 250.0, "inertia": inertia}}
    build = _build(_vehicle(body, _motor(250.0, 1.5), (500.0, 1.25))).build
    assert build.launch.mass == pytest.approx(500.0)
    assert build.launch.cg[0] == pytest.approx(1.25)
    motor = cylinder_inertia(250.0, 1.0, 0.2)
    assert build.launch.inertia[0, 0] == pytest.approx(2.0 + motor[0, 0])
    assert build.launch.inertia[1, 1] == pytest.approx(90.0 + motor[1, 1] + 500.0 * 0.25**2)
    assert build.assumptions == ()

    build = _build(_vehicle(body, _motor(250.0, 1.5), (500.0, 1.1))).build
    assert build.assumptions == (
        "The parts give a total center of gravity of 1.25 m, not the 1.1 m of mass_properties.",
    )


def test_the_body_takes_the_mass_that_is_left() -> None:
    build = _build(_vehicle(BODY, _motor(100.0, 1.5), (150.0, 1.3))).build
    body = build.parts[0].piece
    assert body.mass == pytest.approx(50.0)
    assert body.cg == pytest.approx([(150.0 * 1.3 - 100.0 * 1.5) / 50.0, 0.0, 0.0])
    assert build.launch.cg[0] == pytest.approx(1.3)
    assert build.assumptions[0].startswith("The body takes the 50 kg that the parts leave of the 150 kg.")


def test_only_a_given_lateral_position_moves_the_body_off_its_axis() -> None:
    vehicle = _vehicle(BODY, _motor(100.0, 1.5, cg_z=-0.06), (150.0, 1.3))
    build = _build(vehicle).build
    assert build.parts[0].piece.cg[2] == 0.0
    assert build.launch.cg[2] == pytest.approx(-0.04)
    vehicle["mass_properties"]["cg_z"] = 0.0
    build = _build(vehicle).build
    assert build.parts[0].piece.cg[2] == pytest.approx(0.12)
    assert build.launch.cg[2] == pytest.approx(0.0, abs=1e-12)


def test_a_total_cg_that_the_body_cannot_reach_is_listed() -> None:
    build = _build(_vehicle(BODY, _motor(100.0, 1.9), (110.0, 0.5))).build
    centroid = body_per_unit_mass(_cone_cylinder(0.5, 1.5, 0.1), "solid").cg[0]
    reached = (100.0 * 1.9 + 10.0 * centroid) / 110.0
    assert build.launch.cg[0] == pytest.approx(reached, rel=1e-6)
    assert f"the total is {reached:.3g} m" in build.assumptions[0]


def test_without_a_total_the_parts_are_summed() -> None:
    body = {**BODY, "mass": {"type": "mass", "cg_from_nose": 1.0, "total_mass": 20.0}}
    assert _build(_vehicle(body, _motor(60.0, 1.5))).build.launch.mass == pytest.approx(80.0)
    build = _build(_vehicle(BODY, _motor(60.0, 1.5))).build
    assert build.launch.mass == pytest.approx(60.0)
    assert build.assumptions == ("Neither the body nor the vehicle has a mass: the body is left out.",)


def test_parts_heavier_than_the_total_are_refused() -> None:
    with pytest.raises(ValueError, match="leaves nothing of the vehicle's 200 kg"):
        _build(_vehicle(BODY, _motor(300.0, 1.5), (200.0, 1.0)))


def test_burnout_removes_the_propellant_at_the_motor() -> None:
    results = _build(_vehicle(BODY, _motor(100.0, 1.5), (150.0, 1.3))).execute()
    assert results.burnout_total_mass == pytest.approx(110.0)
    assert results.burnout_cg_from_nose == pytest.approx((150.0 * 1.3 - 40.0 * 1.5) / 110.0)
    with pytest.raises(ValueError, match="propellant_mass 40 kg is not less than its mass 30 kg"):
        _build(_vehicle(BODY, _motor(30.0, 1.5), (150.0, 1.3)))


def test_a_motor_without_a_mass_keeps_its_propellant_and_says_so() -> None:
    motor = _motor(1.0, 1.0)
    del motor["mass"]
    build = _build(_vehicle(BODY, motor, (150.0, 1.3))).build
    assert build.burnout_total.mass == pytest.approx(150.0)
    assert "Its 40 kg of propellant are still on board at burnout." in build.assumptions[0]


def test_a_part_beside_the_axis_gives_a_product_of_inertia() -> None:
    body = {**BODY, "mass": {"type": "mass", "cg_from_nose": 1.0, "total_mass": 60.0}}
    results = _build(_vehicle(body, _motor(60.0, 1.5, cg_y=0.3, cg_z=-0.1))).execute()
    # Two equal masses: the reduced mass is 30 kg and the distance (0.5, 0.3, -0.1) m.
    assert (results.cg_y, results.cg_z) == pytest.approx((0.15, -0.05))
    assert (results.ixy, results.ixz, results.iyz) == pytest.approx((4.5, -1.5, -0.9))


def test_a_list_of_parts_replaces_the_default_one() -> None:
    vehicle = _vehicle(BODY, _motor(60.0, 1.5), (150.0, 1.3))
    build = _build(vehicle, components="motor, motor").build
    assert build.launch.mass == pytest.approx(60.0)
    assert "not the 150 kg of the vehicle" in build.assumptions[0]
    with pytest.raises(ValueError, match="Unknown parts: nope. Available: tube, motor"):
        _build(vehicle, components="nope")


TAIL_CONE = BodyShape("tail cone", 2.5, 0.2, "ogive", 0.8, 0.2, tail_length=0.9, tail_radius=0.05)


@pytest.mark.skipif(gmsh_problem() is not None, reason="Gmsh is not available")
@pytest.mark.parametrize(
    "body",
    [
        BodyShape("cone", 2.5, 0.2, "conical", 0.8, 0.2),
        BodyShape("ogive", 2.5, 0.2, "ogive", 0.8, 0.2),
        BodyShape("hemisphere", 1.5, 0.2, "hemispherical", 0.2, 0.2),
        BodyShape("step", 2.5, 0.2, "ogive", 0.8, 0.15),
        BodyShape("transition", 2.5, 0.2, "ogive", 0.8, 0.15, transition_length=0.3),
        BodyShape("wider nose", 2.5, 0.2, "ogive", 0.8, 0.3, 0.9, 0.05, transition_length=0.3),
        TAIL_CONE,
        replace(TAIL_CONE, name="smooth tail", tail_type="smooth"),
        replace(TAIL_CONE, name="raised cone", tail_rise=0.3),
        replace(TAIL_CONE, name="raised smooth tail", tail_type="smooth", tail_rise=0.15),
        replace(TAIL_CONE, name="lowered tail", tail_type="smooth", tail_rise=-0.1),
    ],
    ids=lambda body: body.name,
)
@pytest.mark.parametrize(("fill", "dimension"), [("solid", 3), ("shell", 2)])
def test_body_agrees_with_the_opencascade_kernel(body: BodyShape, fill: BodyFill, dimension: int) -> None:
    with gmsh_session("inertia_check") as gmsh:
        occ = gmsh.model.occ
        build_vehicle(gmsh, OuterShape("check", body, (), (), ()))
        pieces = [
            Piece(
                occ.getMass(*entity),
                np.array(occ.getCenterOfMass(*entity)),
                np.array(occ.getMatrixOfInertia(*entity)).reshape(3, 3),
            )
            for entity in occ.getEntities(dimension)
        ]
    expected = combine(pieces)
    unit = body_per_unit_mass(body, fill)
    assert unit.cg == pytest.approx(expected.cg, rel=1e-4, abs=1e-6)
    assert unit.inertia == pytest.approx(expected.inertia / expected.mass, rel=1e-4, abs=2e-6)


def test_a_raised_tail_lifts_the_center_of_gravity_of_the_body() -> None:
    raised = {**BODY, "tail_length": 0.6, "tail_diameter": 0.05, "tail_rise": 0.1}
    body = {**raised, "mass": {"type": "mass", "cg_from_nose": 1.0, "total_mass": 20.0}}
    build = _build({"name": "Raised", "bodies": {"tube": body}}).build
    assert 0.0 < build.launch.cg[2] < 0.05
    assert build.launch.inertia[0, 2] < 0.0  # its mass is aft and high, or forward and low


def _mass(total_mass: float, cg_from_nose: float, **data: Any) -> dict[str, Any]:
    return {"type": "mass", "total_mass": total_mass, "cg_from_nose": cg_from_nose, **data}


TANK = {
    "type": "fuel_tank", "fuel_mass": 2.0, "cg_from_nose": 0.7, "cg_z": 0.02,
    "length": 0.3, "diameter": 0.15, "mass": _mass(0.2, 0.7),
}
CAMERA = {"type": "equipment", "is_payload": True, "mass": _mass(0.5, 0.2)}


def test_fuel_and_payload_give_the_loading_cases() -> None:
    results = _build_aircraft(equipment={"tank": TANK, "camera": CAMERA})
    cases = {case.name: case for case in results.cases}
    assert list(cases) == [
        "full", "half fuel", "no fuel",
        "full, no payload", "half fuel, no payload", "no fuel, no payload",
    ]
    assert [cases[name].mass for name in cases] == pytest.approx([8.0, 7.0, 6.0, 7.5, 6.5, 5.5])
    assert [cases[name].fuel for name in cases] == pytest.approx([2.0, 1.0, 0.0] * 2)
    # The vehicle weighs 8 kg at 0.55 m with everything on board.
    assert cases["full"].cg_from_nose == pytest.approx(0.55)
    assert cases["no fuel"].cg_from_nose == pytest.approx((8.0 * 0.55 - 2.0 * 0.7) / 6.0)
    assert cases["no fuel, no payload"].cg_from_nose == pytest.approx(
        (8.0 * 0.55 - 2.0 * 0.7 - 0.5 * 0.2) / 5.5
    )
    assert results.burnout_total_mass == pytest.approx(6.0)
    fuel = next(part for part in results.parts if part.name == "tank fuel")
    assert (fuel.mass, fuel.cg_x, fuel.cg_z) == (2.0, 0.7, 0.02)
    assert fuel.iyy == pytest.approx(2.0 * (3.0 * 0.075**2 + 0.3**2) / 12.0)


def test_the_cg_is_also_given_on_the_mean_chord() -> None:
    vehicle = aircraft("canard")
    assert vehicle.reference_wing is not None
    _, wing = vehicle.reference_wing
    # Mean chord of a swept trapezoid, from its own quarter-chord line.
    y_mean = 1.2 / 3.0 * (1.0 + 2.0 * 0.6) / 1.6
    quarter = 1.0 + 0.25 * wing.chord_root + y_mean * math.tan(math.radians(15.0))
    leading_edge = quarter - 0.25 * wing.mean_aerodynamic_chord
    (case,) = _build_aircraft("canard").cases
    expected = (0.55 - leading_edge) / wing.mean_aerodynamic_chord
    assert case.cg_chord_fraction == pytest.approx(expected)
    plain = {**LAYOUTS["tailless"]["aero_surfaces"], "wing": {**WING, "is_reference": False}}
    assert _build_aircraft("tailless", aero_surfaces=plain).cases[0].cg_chord_fraction is None


def test_a_pair_of_booms_shares_its_mass_beside_the_axis() -> None:
    bodies = LAYOUTS["twin_boom"]["bodies"]
    boom = {**bodies["boom"], "mass": _mass(1.0, 1.2)}
    results = _build_aircraft("twin_boom", bodies={**bodies, "boom": boom})
    part = next(part for part in results.parts if part.name == "boom")
    assert part.shape == "solid of revolution"
    assert (part.cg_x, part.cg_y, part.cg_z) == pytest.approx((1.2, 0.0, 0.02))
    # Two slender rods of 0.5 kg, 0.35 m from the axis.
    assert part.ixx == pytest.approx(1.0 * 0.35**2, rel=0.01)
    assert part.izz == pytest.approx(1.0 * (1.3**2 / 12.0 + 0.35**2), rel=0.05)
    assert results.cg_from_nose == pytest.approx(0.55)


def test_a_vertical_fin_has_its_mass_above_the_axis() -> None:
    surfaces = LAYOUTS["conventional"]["aero_surfaces"]
    fin = {**surfaces["fin"], "mass": _mass(0.1, 1.45)}
    results = _build_aircraft(aero_surfaces={**surfaces, "fin": fin})
    part = next(part for part in results.parts if part.name == "fin")
    assert part.cg_y == 0.0
    assert 0.03 + 0.1 < part.cg_z < 0.03 + 0.15


def test_an_empty_tank_without_a_mass_still_carries_its_fuel() -> None:
    results = _build_aircraft(equipment={"tank": {**TANK, "mass": None}})
    assert [part.name for part in results.parts if part.name.startswith("tank")] == ["tank fuel"]
    assert any("only its fuel counts" in note for note in results.assumptions)


def _build_aircraft(layout: str = "conventional", **parts: Any) -> InertiaBuildupResults:
    analysis = InertiaBuildupAnalysis()
    analysis.setup(aircraft(layout, **parts), enable_logging=False)
    return analysis.execute()
