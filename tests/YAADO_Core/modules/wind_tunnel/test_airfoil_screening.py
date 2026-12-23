"""Tests of the NeuralFoil-then-XFOIL airfoil screening."""

from pathlib import Path
from typing import Any

import pytest

from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.methods.airfoil_screening import (
    analysis as screening,
)
from YAADO_Core.modules.wind_tunnel.methods.xfoil import (
    neuralfoil_comparison,
    xfoil_runner,
)

ALVRJ = Path("Hangar/examples/ALVRJ/ALVRJ.toml")


def test_drag_at_lift_interpolates_on_the_rising_branch() -> None:
    point = screening.at_lift((0.0, 2.0, 4.0), (0.2, 0.4, 0.6), (0.010, 0.012, 0.016), 0.5)
    assert point == pytest.approx((3.0, 0.014))
    assert screening.at_lift((0.0, 2.0), (0.2, 0.4), (0.01, 0.012), 0.9) is None


@pytest.mark.parametrize(
    ("settings", "message"),
    [({"airfoils": " , "}, "airfoils"), ({"top_n": 0}, "top_n"), ({"xtr_top": 0.0}, "xtr_top")],
)
def test_setup_rejects_bad_settings(
    monkeypatch: pytest.MonkeyPatch, settings: dict[str, Any], message: str
) -> None:
    monkeypatch.setattr(xfoil_runner, "xfoil_executable", lambda: "xfoil")
    monkeypatch.setattr(neuralfoil_comparison, "neuralfoil_installed", lambda: True)
    analysis = screening.AirfoilScreeningAnalysis()
    with pytest.raises(ValueError, match=message):
        analysis.setup(
            BaseVehicleConfig.from_toml(ALVRJ), enable_logging=False, reynolds=5e5, **settings
        )


@pytest.mark.skipif(
    xfoil_runner.xfoil_problem() is not None or not neuralfoil_comparison.neuralfoil_installed(),
    reason="needs a working XFOIL and the neuralfoil extra",
)
def test_screening_confirms_only_the_best_candidates_with_xfoil() -> None:
    analysis = screening.AirfoilScreeningAnalysis()
    analysis.setup(
        BaseVehicleConfig.from_toml(ALVRJ),
        enable_logging=False,
        airfoils="NACA0012, NACA2412, NACA4412",
        top_n=2,
        reynolds=5e5,
    )
    results = analysis.execute()

    assert [c.source for c in results.candidates] == ["XFOIL", "XFOIL", "NeuralFoil only"]
    assert results.best_airfoil == results.candidates[0].airfoil
    assert results.best_cd_xfoil == pytest.approx(results.best_cd_neuralfoil, rel=0.15)
