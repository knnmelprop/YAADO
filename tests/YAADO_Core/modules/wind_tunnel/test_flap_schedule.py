"""Tests of the flap schedule and its thin-airfoil cross-check."""

from pathlib import Path
from typing import Any

import pytest

from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.flap_schedule import analysis as flaps
from YAADO_Core.modules.wind_tunnel.methods.xfoil import xfoil_runner

ALVRJ = Path("Hangar/examples/ALVRJ/ALVRJ.toml")


def test_thin_airfoil_flap_slope_hand_checks() -> None:
    """E = 0.2 gives 3.455 per rad, E = 1 the whole-section 2 pi, small E 8 sqrt(E)."""
    assert flaps.thin_airfoil_flap_slope(0.2) == pytest.approx(3.4546, abs=1e-4)
    assert flaps.thin_airfoil_flap_slope(1.0) == pytest.approx(6.2832, abs=1e-4)
    assert flaps.thin_airfoil_flap_slope(1e-4) == pytest.approx(0.08, rel=1e-3)


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"flap_chord_ratio": 0.9}, "flap_chord_ratio"),
        ({"deflections_deg": "5, x"}, "deflections_deg"),
        ({"deflections_deg": "60"}, "within"),
        ({"flight_cl": " "}, "flight_cl"),
    ],
)
def test_setup_rejects_bad_settings(
    monkeypatch: pytest.MonkeyPatch, settings: dict[str, Any], message: str
) -> None:
    monkeypatch.setattr(xfoil_runner, "xfoil_executable", lambda: "xfoil")
    with pytest.raises(ValueError, match=message):
        flaps.FlapScheduleAnalysis().setup(
            BaseVehicleConfig.from_toml(ALVRJ),
            enable_logging=False,
            surface="aft_control_fins",
            airfoil="NACA2412",
            reynolds=5e5,
            **settings,
        )


@pytest.mark.skipif(xfoil_runner.xfoil_problem() is not None, reason="needs a working XFOIL")
def test_flap_adds_lift_and_is_chosen_for_high_lift() -> None:
    analysis = flaps.FlapScheduleAnalysis()
    analysis.setup(
        BaseVehicleConfig.from_toml(ALVRJ),
        enable_logging=False,
        surface="aft_control_fins",
        airfoil="NACA2412",
        deflections_deg="-5, 5, 10",
        flight_cl="0.1, 1.1",
        reynolds=5e5,
    )
    results = analysis.execute()

    low, high = results.points
    assert low.deflection is not None and high.deflection is not None
    assert low.deflection < high.deflection
    assert results.flap_effectiveness == pytest.approx(1.0, abs=0.2)
