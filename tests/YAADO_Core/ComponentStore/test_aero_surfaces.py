import math

import numpy as np
import pytest

from YAADO_Core.ComponentStore.aero_surfaces import (
    ControlSurface,
    Fins,
    Wings,
    control_problems,
)
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig


def test_fins_with_nested_control_surfaces():
    """Test that Pydantic correctly parses nested control surfaces from a raw dictionary."""
    
    # This is exactly what yaml.safe_load() returns to Python behind the scenes!
    raw_data = {
        "type": "fins",
        "count": 4,
        "span": 0.5,
        "sweep": 30.0,
        "chord_root": 0.4,
        "chord_tip": 0.1,
        "control_surfaces": [
            {
                "name": "pitch_elevon",
                "function": "elevator",
                "span_fraction_start": 0.0,
                "span_fraction_end": 1.0,
                "chord_fraction": 0.25,
                "max_deflection": 15.0
            }
        ]
    }
    
    # Hand the raw dictionary to Pydantic for validation and object creation
    my_fins = Fins.model_validate(raw_data)
    
    # 1. Verify the parent fin parsed correctly
    assert my_fins.count == 4
    assert my_fins.span == 0.5
    assert Fins.UNITS["span"] == "m"
    assert Fins.UNITS["sweep"] == "deg"
    assert ControlSurface.UNITS["max_deflection"] == "deg"
    
    # 2. Verify the nested control surface list was created!
    assert len(my_fins.control_surfaces) == 1
    
    # 3. Verify Pydantic actually converted the inner dictionary into a real ControlSurface object
    elevon = my_fins.control_surfaces[0]
    assert isinstance(elevon, ControlSurface)
    assert elevon.name == "pitch_elevon"
    assert elevon.function == "elevator"
    assert elevon.chord_fraction == 0.25
    assert elevon.max_deflection == 15.0

def _control(name, start, end, chord=0.25, function="aileron"):
    return ControlSurface(
        name=name, function=function, span_fraction_start=start, span_fraction_end=end,
        chord_fraction=chord, max_deflection=20.0,
    )


AILERON = _control("aileron", 0.6, 0.95)


@pytest.mark.parametrize(
    "controls",
    [
        [],
        [AILERON],
        [_control("flap", 0.1, 0.6, function="flap"), AILERON],  # they touch
        [AILERON, _control("trim", 0.7, 0.8, 0.05, "tab")],
        [_control("trim", 0.6, 0.95, 0.05, "tab"), AILERON],  # as long as the aileron, listed first
        [AILERON, _control("trim", 0.6, 0.7, 0.05, "tab"), _control("servo", 0.7, 0.8, 0.05, "tab")],
    ],
)
def test_control_surfaces_can_touch_and_carry_tabs(controls):
    """Neighbors and tabs are normal parts of a wing."""
    assert control_problems("wing", controls) == ()


@pytest.mark.parametrize(
    ("controls", "field", "message"),
    [
        ([AILERON, _control("second", 0.6, 0.7, 0.8)], "span_fraction_start",
         "On 'wing', 'second' overlaps 'aileron' from 0.6 to 0.7 of the span"),
        ([AILERON, _control("flap", 0.1, 0.65, function="flap")], "span_fraction_end",
         "'flap' overlaps 'aileron' from 0.6 to 0.65"),
        ([AILERON, _control("aileron", 0.6, 0.95)], "span_fraction_start", "'aileron' overlaps 'aileron'"),
        ([AILERON, _control("back", 0.5, 0.2)], "span_fraction_end",
         "'back' ends at 0.2 of the span, not beyond its start at 0.5"),
        ([AILERON, _control("empty", 0.5, 0.5)], "span_fraction_end", "'empty' ends at 0.5"),
        ([AILERON, _control("trim", 0.5, 0.7, 0.05, "tab")], "function", "the tab 'trim' must lie within"),
        ([AILERON, _control("trim", 0.6, 0.7, 0.25, "tab")], "function", "a smaller chord_fraction"),
        ([AILERON, _control("trim", 0.6, 0.8, 0.05, "tab"), _control("servo", 0.7, 0.9, 0.05, "tab")],
         "span_fraction_start", "'servo' overlaps 'trim' from 0.7 to 0.8"),
    ],
)
def test_impossible_control_surfaces_are_found(controls, field, message):
    """The message names the surfaces, and the field is the one to change."""
    (problem,) = control_problems("wing", controls)
    assert message in problem.message
    assert (problem.surface, problem.index, problem.field) == ("wing", len(controls) - 1, field)


def test_a_wing_with_overlapping_controls_still_opens():
    """Someone has to open the vehicle to repair it."""
    controls = [AILERON, _control("second", 0.6, 0.7)]
    wing = Wings(
        aspect_ratio=8.0, sweep=0.0, taper_ratio=0.6, span=2.0, airfoil_root="NACA0010",
        control_surfaces=controls,
    )
    vehicle = BaseVehicleConfig(name="Test", aero_surfaces={"main": wing})
    assert [problem.surface for problem in vehicle.control_problems()] == ["main"]


def test_fins_without_control_surfaces():
    """Test that omitting the list defaults to an empty list safely."""
    raw_data = {
        "type": "fins",
        "count": 3,
        "span": 0.2,
        "sweep": 0.0
    }
    
    my_fins = Fins.model_validate(raw_data)
    
    # The default_factory=list kicks in and makes it safe!
    assert my_fins.control_surfaces == []
    assert len(my_fins.control_surfaces) == 0



def test_fins_root_le_position_is_optional_and_non_negative():
    """The fin root leading-edge position defaults to None and rejects negative values."""
    fins = Fins(count=4, span=0.1, sweep=30.0, chord_root=0.2, chord_tip=0.1)
    assert fins.root_le_from_nose is None
    assert Fins.UNITS["root_le_from_nose"] == "m"
    assert Fins(count=4, span=0.1, sweep=30.0, root_le_from_nose=1.2).root_le_from_nose == 1.2
    with pytest.raises(ValueError):
        Fins(count=4, span=0.1, sweep=30.0, root_le_from_nose=-0.1)


WING = {"aspect_ratio": 8.0, "sweep": 10.0, "taper_ratio": 0.5, "span": 2.0, "airfoil_root": "NACA2412"}


def test_a_wing_knows_its_planform():
    """Area, chords and panel span follow from the span, aspect ratio and taper."""
    wing = Wings(**WING)
    assert wing.area == pytest.approx(0.5)
    assert wing.chord_root == pytest.approx(2 * 0.5 / (2.0 * 1.5))
    assert wing.panel_span == 1.0
    assert wing.mean_aerodynamic_chord == pytest.approx(wing.chord_root * 7.0 / 9.0)
    assert Wings(**WING, mirrored=False).panel_span == 2.0


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"dihedral": 90.0}, "mirrored = false"),
        ({"root_y": -0.1}, "starboard root"),
        ({"dihedral": 91.0}, "less than or equal to 90"),
        ({"is_reference": True, "mirrored": False}, "is_reference needs"),
        ({"is_reference": True, "dihedral": 60.0}, "is_reference needs"),
    ],
)
def test_impossible_wings_are_refused(change, message):
    """Halves that coincide or cross, and references without a real span."""
    with pytest.raises(ValueError, match=message):
        Wings(**{**WING, **change})


def test_vertical_surfaces_are_allowed():
    """One central fin, or a pair beside the symmetry plane."""
    assert Wings(**WING, dihedral=90.0, mirrored=False).dihedral == 90.0
    assert Wings(**WING, dihedral=90.0, root_y=0.3).mirrored


CRANK = {"span_fraction": 0.5, "chord_ratio": 1.0, "sweep": 20.0}


def test_a_break_keeps_the_area_and_span():
    """A constant chord to half span, then a taper: the area still comes from the span."""
    wing = Wings(**{**WING, "sweep": 0.0, "breaks": [CRANK]})
    # Mean chord ratio: half at 1, half between 1 and 0.5.
    assert wing.area == pytest.approx(0.5)
    assert wing.chord_root == pytest.approx(0.25 / 0.875)
    root, crank, tip = wing.stations
    assert (root.chord, crank.chord, tip.chord) == pytest.approx(
        (wing.chord_root, wing.chord_root, wing.chord_root / 2.0)
    )
    assert crank.le_offset == 0.0
    swept = 0.5 * math.tan(math.radians(20.0))
    assert tip.le_offset == pytest.approx(swept + 0.25 * (crank.chord - tip.chord))


def test_the_mean_chord_of_a_cranked_wing_is_the_integral_over_its_span():
    """Area, mean chord and its position against a fine numerical integral."""
    wing = Wings(
        **{**WING, "breaks": [CRANK, {"span_fraction": 0.8, "chord_ratio": 0.7, "sweep": -5.0}]}
    )
    fractions = [station.span_fraction for station in wing.stations]
    along = np.linspace(0.0, 1.0, 200001)
    chord = np.interp(along, fractions, [station.chord for station in wing.stations])
    edge = np.interp(along, fractions, [station.le_offset for station in wing.stations])
    area = wing.span * float(np.trapezoid(chord, along))
    assert wing.area == pytest.approx(area)
    assert wing.mean_aerodynamic_chord == pytest.approx(
        wing.span * float(np.trapezoid(chord**2, along)) / area
    )
    assert wing.mean_chord_le_offset == pytest.approx(
        wing.span * float(np.trapezoid(chord * edge, along)) / area
    )


def test_a_break_that_changes_nothing_leaves_the_planform():
    """The formulas for stations agree with those of a plain trapezoid."""
    plain = Wings(**WING)
    same = {"span_fraction": 0.4, "chord_ratio": 0.8, "sweep": 10.0}
    broken = Wings(**{**WING, "breaks": [same]})
    for name in ("chord_root", "mean_aerodynamic_chord", "mean_chord_le_offset", "tip_le_offset",
                 "mean_sweep", "equivalent_taper_ratio"):
        assert getattr(broken, name) == pytest.approx(getattr(plain, name)), name


def test_a_winglet_turns_the_span_up():
    """Dihedral outboard of a break; the airfoil and dihedral go on until they are changed."""
    winglet = {"span_fraction": 0.9, "chord_ratio": 0.6, "sweep": 30.0, "dihedral": 90.0,
               "airfoil": "NACA0010"}
    *_, last, tip = Wings(**{**WING, "breaks": [CRANK, winglet], "airfoil_tip": "NACA0010"}).stations
    assert (last.y_offset, last.z_offset) == pytest.approx((0.9, 0.0))
    assert (tip.y_offset, tip.z_offset) == pytest.approx((0.9, 0.1))
    assert last.airfoil == "NACA0010"


def test_breaks_out_of_order_are_refused():
    """A break inboard of the one before it."""
    with pytest.raises(ValueError, match="from the root outward"):
        Wings(**{**WING, "breaks": [CRANK, {**CRANK, "span_fraction": 0.5}]})
