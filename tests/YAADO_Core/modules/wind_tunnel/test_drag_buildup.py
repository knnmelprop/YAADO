"""Tests for the subsonic drag buildup."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import pytest

from tests.YAADO_Core.modules.aircraft_layouts import FUSELAGE, LAYOUTS, WING, aircraft
from YAADO_Core.Foundation.atmosphere import isa_atmosphere
from YAADO_Core.Foundation.constants import G0
from YAADO_Core.modules.airframe.exposed_area import ExposedPart
from YAADO_Core.modules.wind_tunnel.containers import DragBuildupResults, DragPart
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import (
    AVLAnalysis,
    avl_problem,
)
from YAADO_Core.modules.wind_tunnel.methods.drag_buildup.drag_buildup import (
    DragBuildupAnalysis,
    drag_model_from_vehicle,
    form_factor,
    format_parts_csv,
    skin_friction,
    theoretical_span_efficiency,
    transition_drag_area,
    upsweep_drag_area,
)
from YAADO_Core.modules.wind_tunnel.methods.xfoil import xfoil_runner


def _run(layout: str = "conventional", parts: dict[str, Any] | None = None, **settings: Any) -> DragBuildupResults:
    analysis = DragBuildupAnalysis()
    analysis.setup(aircraft(layout, **(parts or {})), enable_logging=False, **settings)
    return analysis.execute()


def test_the_friction_of_a_plate_matches_the_textbook_values() -> None:
    assert skin_friction(1.0e5, 0.0, 1.0) == pytest.approx(0.00420, rel=1e-3)
    assert skin_friction(1.0e7, 0.0, 0.0) == pytest.approx(0.00300, rel=1e-2)
    # Schlichting's transition curve for a transition Reynolds number of 5e5: minus 1700/Re.
    mixed = skin_friction(5.0e6, 0.0, 0.1)
    assert mixed == pytest.approx(skin_friction(5.0e6, 0.0, 0.0) - 1700.0 / 5.0e6, rel=0.02)


def test_the_form_factors_are_those_of_hoerner() -> None:
    wing = ExposedPart("wing", False, 1.0, 1.0, 0.12)
    body = ExposedPart("body", True, 1.0, 1.0, 0.125)
    assert form_factor(wing) == pytest.approx(1.2524, abs=1e-4)
    assert form_factor(body) == pytest.approx(1.0800, abs=1e-4)


@pytest.mark.parametrize("layout", LAYOUTS)
def test_every_layout_gets_a_plausible_polar(layout: str) -> None:
    results = _run(layout)
    named = {part.name for part in results.parts}
    assert set(LAYOUTS[layout]["bodies"]) | set(LAYOUTS[layout]["aero_surfaces"]) <= named
    # Clean aircraft have an equivalent friction coefficient near 0.005.
    assert 0.004 < results.drag_area / results.wetted_area < 0.007
    assert 0.6 < results.oswald_efficiency < 1.0
    assert sum(part.drag_area for part in results.parts) == pytest.approx(results.drag_area)


def test_the_polar_is_consistent() -> None:
    results = _run(velocity=25.0, altitude_m=1000.0)
    density = isa_atmosphere(1000.0).density
    assert results.cl_level == pytest.approx(8.0 * G0 / (0.5 * density * 625.0 * 0.72))
    best = results.cl_best_glide
    drag = results.cd0 + results.induced_factor * best**2
    assert best / drag == pytest.approx(results.max_lift_to_drag)
    assert drag == pytest.approx(2.0 * results.cd0)
    induced = 1.0 / (math.pi * 8.0 * results.oswald_efficiency)
    assert results.induced_factor == pytest.approx(induced)


def test_the_default_speed_flies_level_at_the_cruise_lift() -> None:
    assert _run().cl_level == pytest.approx(DragBuildupAnalysis.CRUISE_CL)
    with pytest.raises(ValueError, match="Set the velocity"):
        _run(parts={"mass_properties": None})
    assert _run(parts={"mass_properties": None}, velocity=20.0).cl_level is None


def test_equipment_and_excrescences_add_their_drag() -> None:
    gear = {"gear": {"type": "equipment", "drag_area": 0.004}}
    clean, dirty = _run(velocity=20.0), _run(velocity=20.0, parts={"equipment": gear})
    assert dirty.drag_area - clean.drag_area == pytest.approx(0.004)
    assert any("drag_area" in note for note in clean.assumptions)
    assert not any("drag_area" in note for note in dirty.assumptions)
    bare = _run(velocity=20.0, excrescence_fraction=0.0)
    assert clean.cd0 == pytest.approx(1.1 * bare.cd0)


def test_a_tail_cone_saves_base_drag() -> None:
    blunt = {"fuselage": {k: v for k, v in FUSELAGE.items() if not k.startswith("tail")}}
    cone = next(part for part in _run(velocity=20.0).parts if part.name == "fuselage")
    flat = next(
        part for part in _run(velocity=20.0, parts={"bodies": blunt}).parts if part.name == "fuselage"
    )
    assert flat.base_drag_area > 10.0 * cone.base_drag_area > 0.0


@pytest.mark.parametrize(
    ("angle", "area", "expected"),
    [
        (90.0, 0.01, 0.8 * 0.01),  # flat ring facing the flow
        (30.0, 0.01, 0.8 * 0.25 * 0.01),
        (0.0, 0.0, 0.0),
        (90.0, -0.01, 0.12 * 0.01),  # step backward: a flat base
        (math.degrees(math.atan(0.25)), -0.01, 0.12 * 0.5 * 0.01),  # length twice the change
        (5.0, -0.01, 0.0),
    ],
)
def test_the_drag_of_a_change_of_diameter(angle: float, area: float, expected: float) -> None:
    part = ExposedPart(
        "body", True, 1.0, 1.0, 0.1, transition_area=area, transition_angle=angle
    )
    assert transition_drag_area(part, 0.0) == pytest.approx(expected)


def test_a_cone_behind_the_nose_saves_the_drag_of_the_step() -> None:
    def fuselage(**change: float) -> DragPart:
        bodies = {"fuselage": {**FUSELAGE, **change}}
        results = _run(velocity=20.0, parts={"bodies": bodies})
        return next(part for part in results.parts if part.name == "fuselage")

    diameter = 0.2
    assert FUSELAGE["diameter"] == diameter
    narrow = 0.7 * diameter
    even, step = fuselage(), fuselage(nose_diameter=narrow)
    cone = fuselage(nose_diameter=narrow, transition_length=0.2)
    assert even.transition_drag_area == 0.0
    ring = math.pi / 4.0 * (diameter**2 - narrow**2)
    assert step.transition_drag_area == pytest.approx(0.8 * ring)
    assert 0.0 < cone.transition_drag_area < 0.1 * step.transition_drag_area
    assert step.drag_area > even.drag_area


def test_a_rising_tail_adds_drag() -> None:
    part = ExposedPart("body", True, 1.0, 1.0, 0.1, frontal_area=0.5, upsweep=10.0)
    expected = 3.83 * math.radians(10.0) ** 2.5 * 0.5
    assert upsweep_drag_area(part) == pytest.approx(expected)
    assert upsweep_drag_area(replace(part, upsweep=-10.0)) == pytest.approx(expected)
    assert upsweep_drag_area(replace(part, upsweep=0.0)) == 0.0

    straight, raised = (
        _run(velocity=20.0, parts={"bodies": {"fuselage": {**FUSELAGE, "tail_rise": rise}}})
        for rise in (0.0, 0.075)
    )
    added = raised.parts[0].drag_area - straight.parts[0].drag_area
    assert raised.parts[0].upsweep_drag_area > 0.0 == straight.parts[0].upsweep_drag_area
    # The rest is the slightly larger surface.
    assert added == pytest.approx(raised.parts[0].upsweep_drag_area, rel=0.1)


def test_a_turbulent_surface_has_more_drag() -> None:
    assert _run(velocity=20.0, transition_reynolds=0.0).cd0 > 1.15 * _run(velocity=20.0).cd0


def test_unusable_vehicles_and_settings_are_refused() -> None:
    unmarked = {"aero_surfaces": {"wing": {**WING, "is_reference": False}}}
    with pytest.raises(ValueError, match="is_reference = true"):
        _run(parts=unmarked)
    with pytest.raises(ValueError, match="holds up to Mach 0.6"):
        _run(velocity=250.0)
    with pytest.raises(ValueError, match="oswald_efficiency"):
        _run(oswald_efficiency=0.0)
    with pytest.raises(TypeError, match="Unknown settings"):
        _run(speed=20.0)


def test_the_parts_table_holds_every_row() -> None:
    results = _run()
    rows = format_parts_csv(results).splitlines()
    assert len(rows) == 1 + len(results.parts)
    assert sum(float(row.rsplit(",", 1)[1]) for row in rows[1:]) == pytest.approx(results.cd0, rel=1e-4)


@pytest.mark.skipif(avl_problem() is not None, reason="OptVL does not load here")
@pytest.mark.parametrize(("aspect_ratio", "taper", "sweep"), [(6.0, 1.0, 0.0), (8.0, 0.45, 0.0), (12.0, 0.4, 10.0)])
def test_the_span_efficiency_agrees_with_avl(aspect_ratio: float, taper: float, sweep: float) -> None:
    wing = {
        **WING, "aspect_ratio": aspect_ratio, "taper_ratio": taper, "sweep": sweep,
        "dihedral": 0.0, "incidence": 0.0, "twist": 0.0, "airfoil_root": "NACA0012",
    }
    analysis = AVLAnalysis()
    analysis.setup(
        aircraft("tailless", aero_surfaces={"wing": wing}), enable_logging=False,
        mach=0.0, include_body=False, spanwise_vortices=30,
    )
    expected = analysis.execute().span_efficiency
    assert theoretical_span_efficiency(aspect_ratio, taper, sweep) == pytest.approx(expected, abs=0.03)


@pytest.mark.skipif(xfoil_runner.xfoil_problem() is not None, reason="XFOIL is not available")
@pytest.mark.parametrize("reynolds", [4.0e5, 3.0e6])
def test_a_wing_section_lies_between_xfoil_and_a_turbulent_plate(reynolds: float) -> None:
    vehicle = aircraft("tailless")
    analysis = xfoil_runner.XFOILAnalysis()
    analysis.setup(
        vehicle, enable_logging=False, airfoil="NACA2412", chord=1.0, reynolds=reynolds, mach=0.1,
        alpha_start_deg=-2.0, alpha_end_deg=4.0, alpha_step_deg=1.0,
    )
    smooth = analysis.execute().cd_min
    model, _ = drag_model_from_vehicle(vehicle)
    wing = next(part for part in model.parts if part.name == "wing")
    plate = 2.04 * form_factor(wing)
    laminar = min(model.max_laminar_fraction, model.transition_reynolds / reynolds)
    assert smooth < plate * skin_friction(reynolds, 0.1, laminar) < plate * skin_friction(reynolds, 0.1, 0.0)
