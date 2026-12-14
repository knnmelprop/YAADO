"""Tests for the supersonic nose wave-drag correlation of issue #129."""

from __future__ import annotations

import math
from itertools import pairwise
from pathlib import Path
from typing import Literal

import pytest

from YAADO_Core.ComponentStore import BODY_COMPONENTS, AxisymmetricBody
from YAADO_Core.Foundation.constants import GAMMA_AIR
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.powerplant.inlet_methods.taylor_maccoll import (
    solve_conical_shock,
)
from YAADO_Core.modules.wind_tunnel.methods.wave_drag.nose_wave_drag import (
    NoseShape,
    nose_wave_drag,
    nose_wave_drag_coefficient,
    nose_wave_drag_from_body,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
ALVRJ = REPO_ROOT / "Hangar/examples/ALVRJ/ALVRJ.toml"

SHAPES: tuple[NoseShape, ...] = ("cone", "tangent_ogive", "von_karman")
FINENESS = (3.0, 5.0, 7.0)
MACHS = (1.5, 2.0, 3.0, 5.0)

# Issue #129: exact Taylor-Maccoll cone and Fluent Euler CFD, rows f = 3, 5, 7.
ISSUE_129_CD: dict[NoseShape, tuple[tuple[float, ...], ...]] = {
    "cone": (
        (0.113151, 0.095529, 0.0798356, 0.0678669),
        (0.0494477, 0.0421646, 0.0350234, 0.0287201),
        (0.028344, 0.0243975, 0.0203685, 0.0165577),
    ),
    "tangent_ogive": (
        (0.105271, 0.098458, 0.089638, 0.080135),
        (0.041774, 0.039637, 0.036606, 0.032824),
        (0.022186, 0.021304, 0.019939, 0.018081),
    ),
    "von_karman": (
        (0.085944, 0.080258, 0.072638, 0.064086),
        (0.034413, 0.032612, 0.030059, 0.026711),
        (0.018347, 0.017574, 0.016428, 0.014824),
    ),
}


def exact_cone_cd(mach: float, fineness_ratio: float) -> float:
    """Cone surface pressure coefficient from the Taylor-Maccoll solution (= cone CD)."""
    shock = solve_conical_shock(mach, math.atan(0.5 / fineness_ratio))
    assert shock is not None
    g = GAMMA_AIR
    pt_free = (1.0 + 0.5 * (g - 1.0) * mach**2) ** (g / (g - 1.0))
    p_surface = (
        shock.pt_ratio * pt_free
        * (1.0 + 0.5 * (g - 1.0) * shock.mach_cone_surface**2) ** (-g / (g - 1.0))
    )
    return (p_surface - 1.0) / (0.5 * g * mach**2)


@pytest.mark.parametrize("shape", SHAPES)
def test_matches_issue_129_values(shape: NoseShape) -> None:
    for i, f in enumerate(FINENESS):
        for j, mach in enumerate(MACHS):
            cd = nose_wave_drag_coefficient(mach, f, shape)
            assert cd == pytest.approx(ISSUE_129_CD[shape][i][j], rel=0.005)


@pytest.mark.parametrize(
    ("mach", "fineness_ratio"), [(1.7, 3.4), (2.5, 4.2), (3.6, 6.1), (4.4, 3.9), (1.5, 7.0)]
)
def test_cone_matches_taylor_maccoll_between_data_points(
    mach: float, fineness_ratio: float
) -> None:
    cd = nose_wave_drag_coefficient(mach, fineness_ratio, "cone")
    assert cd == pytest.approx(exact_cone_cd(mach, fineness_ratio), rel=0.002)


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("mach", [1.5, 1.8, 2.5, 3.5, 5.0])
def test_drag_falls_as_fineness_ratio_rises(shape: NoseShape, mach: float) -> None:
    cds = [nose_wave_drag_coefficient(mach, 3.0 + 0.25 * k, shape) for k in range(17)]
    assert all(b < a for a, b in pairwise(cds))


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("fineness_ratio", FINENESS)
def test_drag_falls_as_mach_rises(shape: NoseShape, fineness_ratio: float) -> None:
    cds = [nose_wave_drag_coefficient(1.5 + 0.25 * k, fineness_ratio, shape) for k in range(15)]
    assert all(b < a for a, b in pairwise(cds))


@pytest.mark.parametrize("fineness_ratio", [3.0, 4.0, 5.0, 6.0, 7.0])
@pytest.mark.parametrize("mach", [1.5, 2.0, 3.0, 4.0, 5.0])
def test_von_karman_below_cone(mach: float, fineness_ratio: float) -> None:
    vk = nose_wave_drag_coefficient(mach, fineness_ratio, "von_karman")
    assert vk < nose_wave_drag_coefficient(mach, fineness_ratio, "cone")


@pytest.mark.parametrize(
    ("mach", "fineness_ratio"), [(1.49, 5.0), (5.01, 5.0), (0.8, 5.0), (2.0, 2.99), (2.0, 7.01)]
)
def test_out_of_range_raises(mach: float, fineness_ratio: float) -> None:
    with pytest.raises(ValueError, match="valid range"):
        nose_wave_drag_coefficient(mach, fineness_ratio, "cone")


def test_unknown_shape_raises() -> None:
    with pytest.raises(ValueError, match="Unknown nose shape"):
        nose_wave_drag_coefficient(2.0, 5.0, "parabolic")  # type: ignore[arg-type]


def test_nose_wave_drag_result() -> None:
    result = nose_wave_drag(2.0, "von_karman", nose_length=0.5, diameter=0.1)
    assert result.fineness_ratio == pytest.approx(5.0)
    assert result.reference_area == pytest.approx(math.pi * 0.1**2 / 4.0)
    assert result.cd == pytest.approx(0.032612, rel=0.005)


@pytest.mark.parametrize(
    ("nose_type", "shape"), [("conical", "cone"), ("ogive", "tangent_ogive")]
)
def test_body_nose_type_mapping(
    nose_type: Literal["conical", "ogive"], shape: NoseShape
) -> None:
    body = AxisymmetricBody(length=2.0, diameter=0.1, nose_type=nose_type, nose_length=0.5)
    result = nose_wave_drag_from_body(body, 2.0)
    assert result.shape == shape
    assert result.cd == pytest.approx(nose_wave_drag_coefficient(2.0, 5.0, shape))


def test_body_von_karman_override() -> None:
    body = AxisymmetricBody(length=2.0, diameter=0.1, nose_type="ogive", nose_length=0.3)
    assert nose_wave_drag_from_body(body, 2.0, shape="von_karman").shape == "von_karman"


def test_body_with_narrower_nose_uses_body_reference_area() -> None:
    body = AxisymmetricBody(
        length=2.0, diameter=0.12, nose_type="conical", nose_length=0.5, nose_diameter=0.1
    )
    result = nose_wave_drag_from_body(body, 2.0)
    assert result.fineness_ratio == pytest.approx(5.0)
    assert result.reference_area == pytest.approx(math.pi * 0.12**2 / 4.0)
    nose_cd = nose_wave_drag_coefficient(2.0, 5.0, "cone")
    assert result.cd == pytest.approx(nose_cd * (0.1 / 0.12) ** 2)


@pytest.mark.parametrize("shape", [None, "von_karman"])
def test_hemispherical_raises(shape: NoseShape | None) -> None:
    body = AxisymmetricBody(length=2.0, diameter=0.1, nose_type="hemispherical", nose_length=0.05)
    with pytest.raises(ValueError, match="hemispherical"):
        nose_wave_drag_from_body(body, 2.0, shape=shape)


def test_missing_nose_length_raises() -> None:
    body = AxisymmetricBody(length=2.0, diameter=0.1, nose_type="ogive")
    with pytest.raises(ValueError, match="nose_length"):
        nose_wave_drag_from_body(body, 2.0)


def test_example_vehicle() -> None:
    """The ALVRJ nose (f = 2.49) lies below the fitted range; a longer nose lies inside it."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ)
    body = vehicle.find_single_component(BODY_COMPONENTS)
    with pytest.raises(ValueError, match="fineness ratio"):
        nose_wave_drag_from_body(body, 2.0)

    longer = body.model_copy(update={"nose_length": 4.0 * body.diameter})
    result = nose_wave_drag_from_body(longer, 2.0)
    assert result.shape == "tangent_ogive"
    assert 0.0 < result.cd < nose_wave_drag_coefficient(2.0, 3.0, "tangent_ogive")
