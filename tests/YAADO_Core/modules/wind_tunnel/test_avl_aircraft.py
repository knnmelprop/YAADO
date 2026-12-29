"""Tests for the AVL model of aircraft, on several layouts."""

from __future__ import annotations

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


def test_a_vertical_fin_gives_yaw_stiffness_and_no_lift() -> None:
    wing = {"wing": FLAT}
    alone = _solve("conventional", include_body=False, aero_surfaces=wing)
    finned = _solve("conventional", include_body=False, aero_surfaces={**wing, "fin": VERTICAL})
    assert finned.cl_alpha == pytest.approx(alone.cl_alpha, rel=0.02)
    assert finned.yaw_beta > alone.yaw_beta + 0.1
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
