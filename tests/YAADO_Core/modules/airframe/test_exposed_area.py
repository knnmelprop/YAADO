"""Tests for the exposed surface of the parts."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from tests.YAADO_Core.modules.aircraft_layouts import LAYOUTS, aircraft
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.airframe.airfoil_sections import (
    double_wedge,
    section_from_airfoil,
)
from YAADO_Core.modules.airframe.exposed_area import (
    exposed_parts,
    section_area,
    section_perimeter,
)
from YAADO_Core.modules.airframe.gmsh_process import gmsh_problem, gmsh_session
from YAADO_Core.modules.airframe.mesher_methods.gmsh_euler import build_vehicle
from YAADO_Core.modules.airframe.outer_shape import (
    BodyShape,
    OuterShape,
    outer_shape_from_vehicle,
)

EXAMPLES = Path(__file__).resolve().parents[4] / "Hangar/examples"


def test_sections_match_closed_forms() -> None:
    wedge = double_wedge(0.1)
    assert section_area(wedge) == pytest.approx(0.05)
    assert section_perimeter(wedge) == pytest.approx(4.0 * math.hypot(0.5, 0.05))
    # NACA four-digit sections enclose 0.685 of thickness times chord.
    assert section_area(section_from_airfoil("NACA0012")) == pytest.approx(0.0822, rel=0.01)


def test_a_lone_cone_cylinder_matches_its_closed_form() -> None:
    body = BodyShape("body", 3.0, 0.1, "conical", 0.5, 0.1, tail_length=0.6, tail_radius=0.04)
    (part,) = exposed_parts(OuterShape("lone", body, (), (), ()))
    nose = math.pi * 0.1 * math.hypot(0.5, 0.1)
    tail = math.pi * 0.14 * math.hypot(0.6, 0.06)
    assert part.wetted_area == pytest.approx(nose + 2.0 * math.pi * 0.1 * 1.9 + tail, rel=1e-3)
    assert part.base_area == pytest.approx(math.pi * 0.04**2)


def test_a_raised_cone_has_the_surface_of_an_oblique_one() -> None:
    straight = BodyShape("body", 3.0, 0.1, "conical", 0.5, 0.1, tail_length=0.6, tail_radius=0.04)
    raised = replace(straight, tail_rise=0.3)
    (before,), (after,) = (exposed_parts(OuterShape("lone", b, (), (), ())) for b in (straight, raised))
    angle = np.linspace(0.0, 2.0 * math.pi, 3601)[:-1]
    slope = (-0.06 + 0.3 * np.cos(angle)) / 0.6
    expected = math.pi * 0.14 * (0.6 * np.hypot(1.0, slope).mean() - math.hypot(0.6, 0.06))
    assert after.wetted_area - before.wetted_area == pytest.approx(expected, rel=0.01)
    assert (before.upsweep, after.upsweep) == (0.0, pytest.approx(math.degrees(math.atan(0.5))))


@pytest.mark.parametrize("nose_radius", [0.06, 0.15])
def test_a_transition_matches_its_closed_form(nose_radius: float) -> None:
    body = BodyShape("body", 3.0, 0.1, "conical", 0.5, nose_radius, transition_length=0.4)
    (part,) = exposed_parts(OuterShape("lone", body, (), (), ()))
    nose = math.pi * nose_radius * math.hypot(0.5, nose_radius)
    cone = math.pi * (nose_radius + 0.1) * math.hypot(0.4, nose_radius - 0.1)
    assert part.wetted_area == pytest.approx(nose + cone + 2.0 * math.pi * 0.1 * 2.1, rel=1e-3)
    assert part.frontal_area == pytest.approx(math.pi * max(nose_radius, 0.1) ** 2)
    assert part.transition_area == pytest.approx(math.pi * (0.1**2 - nose_radius**2))


@pytest.mark.skipif(gmsh_problem() is not None, reason="Gmsh is not available")
@pytest.mark.parametrize("vehicle", [*LAYOUTS, "AGM-84_HARPOON", "ALVRJ"])
def test_the_exposed_surface_agrees_with_the_solid_model(vehicle: str) -> None:
    config = (
        aircraft(vehicle)
        if vehicle in LAYOUTS
        else BaseVehicleConfig.from_toml(EXAMPLES / vehicle / f"{vehicle}.toml")
    )
    shape = outer_shape_from_vehicle(config)
    with gmsh_session("exposed") as gmsh:
        build_vehicle(gmsh, shape)
        surface = sum(gmsh.model.occ.getMass(2, tag) for _, tag in gmsh.model.occ.getEntities(2))
    parts = exposed_parts(shape)
    assert sum(part.wetted_area + part.base_area for part in parts) == pytest.approx(surface, rel=0.01)
