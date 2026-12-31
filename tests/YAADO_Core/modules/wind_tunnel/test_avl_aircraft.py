"""Tests for the AVL model of aircraft, on several layouts."""

from __future__ import annotations

import math

import pytest

from tests.YAADO_Core.modules.aircraft_layouts import (
    LAYOUTS,
    TAILPLANE,
    VERTICAL,
    WING,
    aircraft,
)
from YAADO_Core.modules.wind_tunnel.containers import AvlResults
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import (
    AVLAnalysis,
    avl_problem,
)

pytestmark = pytest.mark.skipif(avl_problem() is not None, reason="OptVL does not load here")

FLAT = {**WING, "dihedral": 0.0, "incidence": 0.0, "twist": 0.0, "airfoil_root": "NACA0012"}
RUDDER = {"name": "rudder", "function": "rudder", "span_fraction_start": 0.0,
          "span_fraction_end": 1.0, "chord_fraction": 0.3, "max_deflection": 20.0}
ELEVATOR = {**RUDDER, "name": "elevator", "function": "elevator"}
AILERON = {**RUDDER, "name": "aileron", "function": "aileron"}


def _solve(layout: str, *, alpha: float = 4.0, include_body: bool = True, **parts: object) -> AvlResults:
    analysis = AVLAnalysis()
    analysis.setup(
        aircraft(layout, **parts), enable_logging=False, mach=0.1, alpha_list_deg=(0.0, alpha),
        alpha_design_deg=alpha, include_body=include_body,
    )
    return analysis.execute()


@pytest.mark.parametrize("layout", LAYOUTS)
def test_avl_solves_every_layout(layout: str) -> None:
    results = _solve(layout)
    assert results.cl_alpha > 0.0
    assert results.neutral_point > 0.4
    assert {surface.component for surface in results.lattice} == set(LAYOUTS[layout]["aero_surfaces"])
    assert len(results.bodies) == (3 if layout == "twin_boom" else 1)


def test_incidence_acts_like_an_angle_of_attack() -> None:
    parallel = _solve("tailless", alpha=3.0, include_body=False, aero_surfaces={"wing": FLAT})
    turned = _solve(
        "tailless", alpha=0.0, include_body=False, aero_surfaces={"wing": {**FLAT, "incidence": 3.0}}
    )
    assert turned.cl_design == pytest.approx(parallel.cl_design, rel=0.01)


def test_a_break_that_changes_nothing_keeps_the_results() -> None:
    crank = {"span_fraction": 0.5, "chord_ratio": 0.8, "sweep": 0.0}
    plain, broken = (
        _solve("tailless", include_body=False, aero_surfaces={"wing": {**FLAT, "breaks": breaks}})
        for breaks in ([], [crank])
    )
    assert broken.cl_alpha == pytest.approx(plain.cl_alpha, rel=0.005)
    assert broken.neutral_point == pytest.approx(plain.neutral_point, abs=1e-3)


def test_winglets_lower_the_induced_drag() -> None:
    winglet = {"span_fraction": 0.9, "chord_ratio": 0.64, "sweep": 0.0, "dihedral": 80.0}
    flat, turned = (
        _solve("tailless", include_body=False, aero_surfaces={"wing": {**FLAT, "breaks": breaks}})
        for breaks in ([], [winglet])
    )
    width = 0.9 + 0.1 * math.cos(math.radians(80.0))
    lift, drag = turned.cl_design, turned.sweep[-1].cd_induced
    # Better than a flat wing as wide as the one with winglets.
    flat_factor = flat.sweep[-1].cd_induced / flat.cl_design**2
    assert flat_factor < drag / lift**2 < 0.95 * flat_factor / width**2


def test_a_vertical_fin_gives_yaw_stiffness_and_no_lift() -> None:
    wing = {"wing": FLAT}
    alone = _solve("conventional", include_body=False, aero_surfaces=wing)
    finned = _solve("conventional", include_body=False, aero_surfaces={**wing, "fin": VERTICAL})
    assert finned.cl_alpha == pytest.approx(alone.cl_alpha, rel=0.02)
    assert finned.yaw_beta > alone.yaw_beta + 0.03
    assert finned.cy_beta < alone.cy_beta


def test_rudders_yaw_the_same_way_on_every_kind_of_tail() -> None:
    tails = {
        "central": {**VERTICAL, "control_surfaces": [RUDDER]},
        "twin": {**VERTICAL, "mirrored": True, "root_y": 0.3, "control_surfaces": [RUDDER]},
        "v_tail": {**TAILPLANE, "dihedral": 40.0, "control_surfaces": [RUDDER]},
        "inverted": {**TAILPLANE, "dihedral": -40.0, "control_surfaces": [RUDDER]},
    }
    moments = {}
    for name, tail in tails.items():
        results = _solve("conventional", include_body=False, aero_surfaces={"wing": FLAT, "tail": tail})
        (control,) = results.controls
        moments[name] = control.yaw_moment
        assert abs(control.pitch_moment) < 0.05 * abs(control.yaw_moment)
    assert all(moment * moments["central"] > 0.0 for moment in moments.values()), moments


def test_an_elevator_on_a_v_tail_pitches_and_does_not_yaw() -> None:
    tail = {**TAILPLANE, "dihedral": 40.0, "control_surfaces": [ELEVATOR]}
    results = _solve("conventional", include_body=False, aero_surfaces={"wing": FLAT, "tail": tail})
    (control,) = results.controls
    assert control.pitch_moment < 0.0 < control.lift
    assert control.yaw_moment == pytest.approx(0.0, abs=1e-3 * abs(control.pitch_moment))


@pytest.mark.parametrize(("carrier", "turns"), [(ELEVATOR, "pitch_moment"), (AILERON, "roll_moment")])
def test_a_tab_turns_the_vehicle_the_way_of_its_carrier(carrier: dict, turns: str) -> None:
    tab = {**carrier, "name": "trim", "function": "tab", "chord_fraction": 0.08,
           "span_fraction_start": 0.4, "span_fraction_end": 0.6}
    tail = {**TAILPLANE, "control_surfaces": [carrier, tab]}
    results = _solve("conventional", include_body=False, aero_surfaces={"wing": FLAT, "tail": tail})
    main, trim = (getattr(control, turns) for control in results.controls)
    assert 0.02 < trim / main < 0.5
    assert [control.name for control in results.controls] == [carrier["name"], "trim"]


def test_overlapping_control_surfaces_are_refused_by_avl() -> None:
    second = {**AILERON, "name": "second", "span_fraction_start": 0.5}
    wing = {**FLAT, "control_surfaces": [AILERON, second]}
    with pytest.raises(ValueError, match="'second' overlaps 'aileron' from 0.5 to 1 of the span"):
        _solve("conventional", aero_surfaces={"wing": wing})


def test_the_references_come_from_the_reference_wing() -> None:
    vehicle = aircraft("conventional")
    results = _solve("conventional")
    assert vehicle.reference_wing is not None
    name, wing = vehicle.reference_wing
    assert results.reference_wing == name == "wing"
    assert (results.ref_area, results.ref_length, results.ref_span) == pytest.approx(
        (wing.area, wing.mean_aerodynamic_chord, 2.4)
    )
    assert results.static_margin == pytest.approx(
        (results.neutral_point - 0.55) / wing.mean_aerodynamic_chord
    )
    # A plausible lift coefficient at 4 deg, not one over a small frontal area.
    assert 0.3 < results.cl_design < 1.0


def test_only_the_scale_of_the_coefficients_depends_on_the_references() -> None:
    marked = _solve("conventional")
    plain = _solve("conventional", aero_surfaces={
        **LAYOUTS["conventional"]["aero_surfaces"], "wing": {**WING, "is_reference": False},
    })
    assert plain.reference_wing is None and plain.span_efficiency is None
    assert plain.ref_length == plain.ref_span == 0.2
    assert plain.neutral_point == pytest.approx(marked.neutral_point, abs=1e-4)
    assert plain.cl_design * plain.ref_area == pytest.approx(marked.cl_design * marked.ref_area)
    assert plain.yaw_beta * plain.ref_area * 0.2 == pytest.approx(
        marked.yaw_beta * marked.ref_area * 2.4, rel=1e-3
    )


def test_an_elliptic_like_wing_has_a_span_efficiency_near_one() -> None:
    wing = {**FLAT, "taper_ratio": 0.45, "is_reference": True}
    results = _solve("tailless", include_body=False, aero_surfaces={"wing": wing})
    assert results.span_efficiency == pytest.approx(0.99, abs=0.02)
