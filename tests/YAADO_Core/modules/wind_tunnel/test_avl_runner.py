"""Tests for the AVL vortex-lattice analysis run through OptVL."""

from __future__ import annotations

import csv
import io
import math
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from YAADO_Core.Foundation.cancellation import CancelToken, RunCancelledError
from YAADO_Core.Foundation.processes import ChildOutcome, run_in_child
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.wind_tunnel.containers import AvlResults, AvlSweepPoint
from YAADO_Core.modules.wind_tunnel.methods.avl import avl_runner
from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import (
    AVLAnalysis,
    AvlError,
    AvlJob,
    format_controls_csv,
    format_sweep_csv,
    plot_coefficients,
    plot_loading,
    plot_model,
    solve_avl,
    trim_angle,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
HARPOON = REPO_ROOT / "Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml"
ALVRJ = REPO_ROOT / "Hangar/examples/ALVRJ/ALVRJ.toml"

needs_optvl = pytest.mark.skipif(avl_runner.avl_problem() is not None, reason="OptVL does not load")

SPAN = 2.0
ASPECT_RATIO = 8.0
CHORD = SPAN / ASPECT_RATIO
WING_LE = 0.3


def _plank() -> BaseVehicleConfig:
    """A thin rectangular wing on a negligible body."""
    return BaseVehicleConfig.model_validate(
        {
            "name": "Plank",
            "bodies": {"tube": {"type": "axisymmetric_body", "length": 1.0, "diameter": 0.05,
                                "nose_type": "conical", "nose_length": 0.2}},
            "aero_surfaces": {"wing": {"type": "wing", "aspect_ratio": ASPECT_RATIO, "sweep": 0.0,
                                       "taper_ratio": 1.0, "span": SPAN, "airfoil_root": "NACA0012",
                                       "root_le_from_nose": WING_LE}},
        }
    )


def _run(vehicle: BaseVehicleConfig, **settings: Any) -> AvlResults:
    analysis = AVLAnalysis()
    analysis.setup(vehicle, enable_logging=False, **settings)
    return analysis.execute()


@pytest.fixture(scope="module")
def plank() -> AvlResults:
    return _run(
        _plank(),
        include_body=False,
        mach=0.0,
        ref_area=SPAN * CHORD,
        ref_length=CHORD,
        cg_from_nose=WING_LE,
        alpha_list_deg=(-2.0, 0.0, 2.0, 4.0),
    )


@pytest.fixture(scope="module")
def harpoon() -> AvlResults:
    return _run(BaseVehicleConfig.from_toml(HARPOON))


@needs_optvl
def test_a_rectangular_wing_agrees_with_lifting_line_theory(plank: AvlResults) -> None:
    """AVL's lift slope sits a few percent under Helmbold's, its neutral point near c/4."""
    helmbold = 2.0 * math.pi * ASPECT_RATIO / (2.0 + math.sqrt(ASPECT_RATIO**2 + 4.0))
    assert 0.88 * helmbold < plank.cl_alpha < helmbold
    assert (plank.neutral_point - WING_LE) / CHORD == pytest.approx(0.25, abs=0.02)
    assert plank.static_margin == pytest.approx((plank.neutral_point - WING_LE) / CHORD)
    # A rectangular wing has a span efficiency a little under 1.
    efficiency = plank.cl_design**2 / (math.pi * ASPECT_RATIO * plank.cd_induced_design)
    assert 0.9 < efficiency < 1.0


@needs_optvl
def test_the_mirrored_wing_half_is_drawn_without_crossing_strips(plank: AvlResults) -> None:
    names = [surface.name for surface in plank.lattice]
    assert names == ["wing", "wing (YDUP)"]
    for surface in plank.lattice:
        root_to_tip = np.array(surface.y)[:, 0]
        assert np.all(np.diff(np.abs(root_to_tip)) > 0.0)
        assert np.array(surface.delta_cp).sum() > 0.0  # both halves push up


@needs_optvl
def test_a_symmetric_rocket_has_no_lift_or_moment_at_zero(harpoon: AvlResults) -> None:
    zero = next(point for point in harpoon.sweep if point.alpha == 0.0)
    assert zero.cl == pytest.approx(0.0, abs=1e-9)
    assert zero.cm == pytest.approx(0.0, abs=1e-9)
    assert harpoon.alpha_trim == pytest.approx(0.0, abs=1e-6)
    assert [p.alpha for p in harpoon.sweep] == sorted(p.alpha for p in harpoon.sweep)
    assert harpoon.cl_alpha > 0.0
    assert harpoon.static_margin == pytest.approx(
        (harpoon.neutral_point - harpoon.moment_origin_x) / harpoon.ref_length
    )
    assert harpoon.body == "fuselage"
    assert harpoon.deck_file == "AGM-84_HARPOON.avl"


@needs_optvl
def test_the_elevator_pitches_without_side_force_or_roll(harpoon: AvlResults) -> None:
    (elevator,) = harpoon.controls
    assert elevator.name == "aft_fin_actuator_tab"
    assert elevator.pitch_moment < 0.0  # trailing edges down on a tail pitch the nose down
    assert elevator.lift > 0.0
    assert abs(elevator.side_force) < 1e-6 * abs(elevator.pitch_moment)
    assert abs(elevator.roll_moment) < 1e-6 * abs(elevator.pitch_moment)


@needs_optvl
def test_the_lattice_covers_every_surface_and_every_fin_pushes_up(harpoon: AvlResults) -> None:
    assert len(harpoon.lattice) == harpoon.n_surfaces == 8
    n_panels = 0
    for surface in harpoon.lattice:
        corners = np.array(surface.x)
        loads = np.array(surface.delta_cp)
        assert corners.shape == (loads.shape[0] + 1, loads.shape[1] + 1)
        assert np.array(surface.y).shape == np.array(surface.z).shape == corners.shape
        assert len(surface.strip_offset) == loads.shape[0]
        assert loads.sum() > 0.0
        n_panels += loads.size
    assert n_panels == harpoon.n_vortices
    assert len(harpoon.body_profile) > 10


@needs_optvl
def test_a_logged_run_leaves_a_deck_avl_opens_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    vehicle = BaseVehicleConfig.from_toml(ALVRJ)
    analysis = AVLAnalysis()
    analysis.setup(vehicle, alpha_list_deg=(0.0, 4.0))
    results = analysis.execute()
    artifacts = analysis.logger.artifacts_dir
    assert (artifacts / "ALVRJ.avl").is_file()
    assert (artifacts / "fuselage_body.dat").is_file()

    job = AvlJob(
        deck_file="ALVRJ.avl", mach=results.mach, alphas=(4.0,), alpha_design=4.0,
        surface_names=tuple(s.name for s in results.lattice),
        components=tuple(s.component for s in results.lattice), body_names=("fuselage",),
    )
    again = run_in_child(solve_avl, job, error=AvlError, tool="AVL", cwd=artifacts).value
    assert again.stability.neutral_point == pytest.approx(results.neutral_point)


@needs_optvl
@pytest.mark.parametrize(
    "fin",
    ["SURFACE\nfin\n4 1.0\nSECTION\n1.6 0 0.1 0.3 0 4 1.0\nSECTION\n1.7 0 0.3 0.2 0\n", ""],
    ids=["with a fin", "body only"],
)
def test_a_body_file_avl_cannot_read_stops_the_run(tmp_path: Path, fin: str) -> None:
    """AVL may run on with an empty body or stop in its own routines; either way the run fails."""
    job = AvlJob(
        deck_file="rocket.avl", mach=0.3, alphas=(0.0,), alpha_design=0.0,
        surface_names=("fin",) if fin else (), components=("fin",) if fin else (),
        body_names=("tube",),
    )
    (tmp_path / "rocket.avl").write_text(
        f"rocket\n0.3\n0 0 0.0\n0.03 0.2 0.2\n1.0 0 0\n{fin}BODY\ntube\n20 1.0\nBFILE\nmissing.dat\n"
    )
    with pytest.raises(AvlError, match=r"no profile for body 'tube'|File OPEN error:  missing\.dat"):
        run_in_child(solve_avl, job, error=AvlError, tool="AVL", cwd=tmp_path)


def test_avl_console_errors_stop_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_child(*args: object, **kwargs: object) -> ChildOutcome[None]:
        return ChildOutcome(value=None, log="\n File OPEN error:  naca_2412.dat\n")

    monkeypatch.setattr(avl_runner, "avl_problem", lambda: None)
    monkeypatch.setattr(avl_runner, "run_in_child", fake_child)
    analysis = AVLAnalysis()
    analysis.setup(BaseVehicleConfig.from_toml(ALVRJ), enable_logging=False)
    with pytest.raises(AvlError, match="could not read the model:\nFile OPEN error:  naca_2412.dat"):
        analysis.execute()


@needs_optvl
def test_cancelling_stops_avl() -> None:
    token = CancelToken()
    analysis = AVLAnalysis()
    analysis.setup(BaseVehicleConfig.from_toml(HARPOON), enable_logging=False, cancel_token=token)
    threading.Timer(0.3, token.cancel).start()
    with pytest.raises(RunCancelledError):
        analysis.execute()


@pytest.mark.parametrize(
    ("settings", "error", "message"),
    [
        ({"mach": 0.6}, ValueError, "Mach number in"),
        ({"alpha_list_deg": (0.0, 20.0)}, ValueError, "within"),
        ({"alpha_design_deg": -16.0}, ValueError, "within"),
        ({"alpha_list_deg": ()}, ValueError, "at least one"),
        ({"chordwise_vortices": 0}, ValueError, "chordwise_vortices"),
        ({"spanwise_vortices": 2}, ValueError, "spanwise_vortices"),
        ({"surface": "wing"}, TypeError, "Unknown settings"),
    ],
)
def test_settings_out_of_range_are_refused(
    settings: dict, error: type[Exception], message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(avl_runner, "avl_problem", lambda: None)
    with pytest.raises(error, match=message):
        AVLAnalysis().setup(BaseVehicleConfig.from_toml(ALVRJ), enable_logging=False, **settings)


def test_a_missing_optvl_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(avl_runner, "avl_problem", lambda: "The optvl Python package is not installed")
    with pytest.raises(RuntimeError, match="optvl"):
        AVLAnalysis().setup(BaseVehicleConfig.from_toml(ALVRJ), enable_logging=False)


def _point(alpha: float, cm: float) -> AvlSweepPoint:
    return AvlSweepPoint(alpha=alpha, cl=0.0, cd_induced=0.0, cm=cm)


def test_the_trim_angle_is_where_the_moment_changes_sign() -> None:
    assert trim_angle((_point(0.0, 0.2), _point(2.0, 0.1), _point(4.0, -0.1))) == pytest.approx(3.0)
    assert trim_angle((_point(-2.0, 0.1), _point(0.0, 0.0), _point(2.0, -0.1))) == 0.0
    assert trim_angle((_point(0.0, 0.1), _point(2.0, 0.2))) is None
    assert trim_angle(()) is None


@pytest.fixture
def figures(harpoon: AvlResults) -> Iterator[list]:
    import matplotlib.pyplot as plt

    made = [plot_model(harpoon), plot_loading(harpoon), plot_coefficients(harpoon)]
    yield made
    for figure in made:
        plt.close(figure)


@needs_optvl
def test_the_pictures_and_tables(harpoon: AvlResults, figures: list) -> None:
    model, loading, coefficients = figures
    assert len(model.axes) == 4  # top, side, rear and 3-D
    assert len(loading.axes) == 3  # lattice, colorbar and spanwise loading
    assert len(coefficients.axes) == 3

    rows = list(csv.DictReader(io.StringIO(format_sweep_csv(harpoon))))
    assert [float(row["alpha_deg"]) for row in rows] == [p.alpha for p in harpoon.sweep]
    controls = list(csv.DictReader(io.StringIO(format_controls_csv(harpoon))))
    assert controls[0]["control"] == "aft_fin_actuator_tab"
    assert float(controls[0]["cm_per_rad"]) < 0.0


@needs_optvl
def test_trim_reaches_the_lift_with_no_pitching_moment(harpoon: AvlResults) -> None:
    """The trim agrees with the linear solution from the derivatives of the same vehicle."""
    target = 0.5
    results = _run(BaseVehicleConfig.from_toml(HARPOON), trim_cl=target, alpha_design_deg=0.0)
    (elevator,) = harpoon.controls
    # [CLa CLd; Cma Cmd] [alpha; delta] = [CL; 0], about the symmetric zero-lift state.
    slopes = np.array([[harpoon.cl_alpha, elevator.lift], [harpoon.cm_alpha, elevator.pitch_moment]])
    alpha, deflection = np.degrees(np.linalg.solve(slopes, [target, 0.0]))
    assert results.trim_control == elevator.name
    assert results.trim_cl == pytest.approx(target, abs=1e-4)
    assert results.trim_alpha == pytest.approx(alpha, rel=0.05)
    assert results.trim_deflection == pytest.approx(deflection, rel=0.05)


@needs_optvl
def test_a_symmetric_vehicle_trims_at_zero_lift_with_nothing_deflected() -> None:
    results = _run(BaseVehicleConfig.from_toml(HARPOON), trim_cl=0.0)
    assert results.trim_alpha == pytest.approx(0.0, abs=1e-4)
    assert results.trim_deflection == pytest.approx(0.0, abs=1e-4)


@needs_optvl
def test_trim_without_a_control_surface_is_refused() -> None:
    with pytest.raises(ValueError, match="control surface"):
        _run(_plank(), trim_cl=0.3)


@needs_optvl
def test_refining_the_lattice_converges() -> None:
    """Doubling the vortices changes the results less each time, and little at the end."""
    coarse, medium, fine = (
        _run(
            _plank(),
            include_body=False,
            mach=0.0,
            ref_area=SPAN * CHORD,
            ref_length=CHORD,
            cg_from_nose=WING_LE,
            alpha_list_deg=(4.0,),
            chordwise_vortices=chordwise,
            spanwise_vortices=spanwise,
        )
        for chordwise, spanwise in ((4, 8), (8, 16), (16, 32))
    )
    for name in ("cl_alpha", "neutral_point", "cd_induced_design"):
        first = abs(getattr(medium, name) - getattr(coarse, name))
        second = abs(getattr(fine, name) - getattr(medium, name))
        assert second < first, name
        assert second < 0.01 * abs(getattr(fine, name)), name
