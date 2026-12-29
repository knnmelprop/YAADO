import pytest

from YAADO_Core.ComponentStore.aero_surfaces import ControlSurface, Fins, Wings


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
