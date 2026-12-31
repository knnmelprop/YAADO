"""Labels and units of result columns."""

from __future__ import annotations

import pytest

from Terminal.gui.quantities import describe


@pytest.mark.parametrize(
    ("name", "label", "unit"),
    [
        ("q_pa", "Dynamic pressure", "Pa"),
        ("burnout_altitude_m", "Burnout altitude", "m"),
        ("ackeret_static_margin", "Ackeret static margin", "cal"),
        ("static_margin_cal", "Static margin", "cal"),
        ("root_chord", "Root chord", "m"),
        ("cg_x", "CG x", "m"),
    ],
)
def test_names_become_labels_with_units(name: str, label: str, unit: str) -> None:
    quantity = describe(name, {})
    assert (quantity.label, quantity.unit) == (label, unit)


def test_recorded_units_win_over_the_name() -> None:
    assert describe("static_margin", {"static_margin": "m"}).unit == "m"
    assert describe("mach", {"mach": "-"}).unit == ""
    # Over the mean chord of a wing, the margin has no unit.
    assert describe("static_margin", {"static_margin": "-"}).unit == ""
