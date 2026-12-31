import pytest
from pydantic import ValidationError

from YAADO_Core.ComponentStore.body import AxisymmetricBody


def test_axisymmetric_body_valid():
    """Test parsing a standard airframe."""
    body = AxisymmetricBody.model_validate({
        "type": "axisymmetric_body",
        "length": 5.0,
        "diameter": 0.3,
        "nose_type": "conical",
        "nose_length": 0.5
    })
    assert body.length == 5.0
    assert body.diameter == 0.3
    assert body.nose_type == "conical"
    assert body.mass is None
    assert AxisymmetricBody.UNITS["length"] == "m"
    assert AxisymmetricBody.UNITS["diameter"] == "m"
    assert AxisymmetricBody.UNITS["nose_length"] == "m"

def test_axisymmetric_body_with_distributed_mass():
    """Test that the new distributed mass logic works perfectly."""
    body = AxisymmetricBody.model_validate({
        "type": "axisymmetric_body",
        "length": 5.0,
        "diameter": 0.3,
        "mass": {
            "type": "mass",
            "total_mass": 25.0,
            "cg_from_nose": 2.5
        }
    })
    assert body.mass is not None
    assert body.mass.total_mass == 25.0
    assert body.mass.cg_from_nose == 2.5

def test_axisymmetric_body_negative_dimension_fails():
    """Test that the geometry bounds block negative values."""
    with pytest.raises(ValidationError, match="Input should be greater than 0"):
        AxisymmetricBody.model_validate({
            "type": "axisymmetric_body",
            "length": -5.0,  # Impossible length
            "diameter": 0.3
        })


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"tail_length": 0.5}, "both tail_length and tail_diameter"),
        ({"tail_length": 0.5, "tail_diameter": 0.4}, "smaller than diameter"),
        ({"nose_length": 0.6, "tail_length": 1.5, "tail_diameter": 0.1}, "longer than the body"),
        ({"mirrored": True}, "needs y > 0"),
    ],
)
def test_impossible_tail_cones_and_pairs_are_refused(change, message):
    """A tail cone must be complete and fit, and a pair must not coincide."""
    with pytest.raises(ValidationError, match=message):
        AxisymmetricBody.model_validate({"length": 2.0, "diameter": 0.3, **change})


TAIL = {"length": 2.0, "diameter": 0.3, "tail_length": 0.5, "tail_diameter": 0.1}


@pytest.mark.parametrize("change", [{"tail_type": "smooth"}, {"tail_rise": 0.1}])
def test_a_tail_shape_needs_a_tail_cone(change):
    """The shape and the rise belong to a tail cone that has a length and an end."""
    with pytest.raises(ValidationError, match="need tail_length and tail_diameter"):
        AxisymmetricBody.model_validate({"length": 2.0, "diameter": 0.3, **change})
    assert AxisymmetricBody.model_validate({**TAIL, **change})


def test_a_tail_can_be_smooth_and_rise():
    """A tail is a straight cone on the axis unless the file says otherwise."""
    plain = AxisymmetricBody.model_validate(TAIL)
    assert (plain.tail_type, plain.tail_rise) == ("conical", 0.0)
    assert AxisymmetricBody.model_validate({**TAIL, "tail_rise": -0.1}).tail_rise == -0.1
    with pytest.raises(ValidationError, match="tail_rise is larger than tail_length"):
        AxisymmetricBody.model_validate({**TAIL, "tail_rise": 0.6})


def test_the_main_body_is_at_the_origin():
    """A body with a position is a pod or a boom."""
    assert AxisymmetricBody(length=2.0, diameter=0.3).is_at_origin
    assert not AxisymmetricBody(length=2.0, diameter=0.3, y=0.4, mirrored=True).is_at_origin


SIZE = {"length": 2.0, "diameter": 0.2, "nose_length": 0.5}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"nose_diameter": 0.3}, "set transition_length"),
        ({"transition_length": 0.2}, "needs nose_diameter"),
        ({"nose_diameter": 0.3, "transition_length": 1.6}, "longer than the body"),
        (
            {"nose_diameter": 0.3, "transition_length": 1.0, "tail_length": 0.6, "tail_diameter": 0.1},
            "longer than the body",
        ),
    ],
)
def test_impossible_transitions_are_refused(change, message):
    """A wider nose needs a cone behind it, and the cone needs a nose diameter and room."""
    with pytest.raises(ValidationError, match=message):
        AxisymmetricBody.model_validate({**SIZE, **change})


@pytest.mark.parametrize("nose_diameter", [0.12, 0.3])
def test_a_transition_joins_a_nose_of_any_diameter(nose_diameter):
    """The nose can be narrower or wider than the body."""
    body = AxisymmetricBody.model_validate(
        {**SIZE, "nose_diameter": nose_diameter, "transition_length": 0.3}
    )
    assert body.transition_length == 0.3
    assert AxisymmetricBody.model_validate(SIZE).nose_diameter is None
