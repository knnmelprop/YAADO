"""Tests for Flight Deck view, Available Solvers catalog, and execution pipeline.

Verifies that only repaired and verified physics solvers are exposed, ensures
strict vehicle compatibility checking, confirms pipeline staging, and verifies
that zero emojis are used anywhere in the Flight Deck UI.
"""

from __future__ import annotations

import re
import textwrap
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from textual import events
from textual.pilot import Pilot
from textual.widgets import (
    Button,
    Input,
    LoadingIndicator,
    OptionList,
    Select,
    Static,
    TabbedContent,
)

from Terminal.app import YaadoApp
from Terminal.screens.flight_deck import (
    FlightDeckView,
    SolversStoreView,
    SolverTile,
)
from Terminal.solvers import (
    REPAIRED_SOLVERS,
    PipelineStage,
    SolverDescriptor,
    SolverRun,
    check_solver_compatibility,
    execute_solver,
    resolve_fins_name,
)
from Terminal.widgets import SolverParamsForm, format_stage_param_specs
from YAADO_Core.ComponentStore import RamjetEngine
from YAADO_Core.Foundation.analysis_base import FidelityLevel
from YAADO_Core.Foundation.cancellation import CancelToken
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.containers import PointMassBoostResults
from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import (
    PointMass3DOFBoostAnalysis,
)
from YAADO_Core.modules.powerplant.containers import HeiserPrattResults
from YAADO_Core.modules.powerplant.cycle_methods.heiser_pratt import (
    HeiserPrattCycleAnalysis,
)
from YAADO_Core.modules.stability_control.methods.barrowman.barrowman_stability import (
    BarrowmanStabilityAnalysis,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
ALVRJ_TOML = REPO_ROOT / "Hangar" / "examples" / "ALVRJ" / "ALVRJ.toml"
HARPOON_TOML = REPO_ROOT / "Hangar" / "examples" / "AGM-84_HARPOON" / "AGM-84_HARPOON.toml"

# Regex matching common emoji unicode ranges
EMOJI_PATTERN = re.compile(
    "["
    "\U0001F600-\U0001F64F"  # Emoticons
    "\U0001F300-\U0001F5FF"  # Misc Symbols and Pictographs
    "\U0001F680-\U0001F6FF"  # Transport and Map Symbols
    "\U0001F700-\U0001F77F"  # Alchemical Symbols
    "\U0001F780-\U0001F7FF"  # Geometric Shapes Extended
    "\U0001F800-\U0001F8FF"  # Supplemental Arrows-C
    "\U0001F900-\U0001F9FF"  # Supplemental Symbols and Pictographs
    "\U0001FA00-\U0001FA6F"  # Chess Symbols
    "\U0001FA70-\U0001FAFF"  # Symbols and Pictographs Extended-A
    "\U00002702-\U000027B0"  # Dingbats
    "\U000024C2-\U0001F251"
    "]+",
    flags=re.UNICODE,
)


def _ramjet_descriptor() -> SolverDescriptor:
    """Return the Heiser & Pratt ramjet cycle catalog entry."""
    return next(s for s in REPAIRED_SOLVERS if s.solver_id == "heiser_pratt_cycle")


def _assert_no_emojis(text: str) -> None:
    """Assert that a string contains no emoji characters."""
    matches = EMOJI_PATTERN.findall(text)
    assert not matches, f"Forbidden emoji(s) found in text: {matches} in '{text}'"


async def _wait_for_run(pilot: Pilot[None], fd: FlightDeckView, timeout: float = 120.0) -> None:
    """Wait until the Flight Deck's background run has finished and its results are shown."""
    await pilot.pause()
    deadline = time.monotonic() + timeout
    while fd.is_running:
        assert time.monotonic() < deadline, "the solver run did not finish"
        await pilot.pause(0.05)
    await pilot.pause()


async def _wait_until(
    pilot: Pilot[None], condition: Callable[[], bool], timeout: float = 30.0
) -> None:
    """Wait for a UI state that takes longer on a slow machine than a fixed pause allows."""
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "the expected UI state was not reached"
        await pilot.pause(0.05)


def _blocking_execute(
    release: threading.Event, calls: list[tuple[str, bool]]
) -> Callable[..., SolverRun]:
    """Wrap execute_solver so that it waits for ``release`` and records its calls.

    Each call records the solver ID and whether it ran on the main thread. The run
    itself writes nothing to disk.
    """

    def execute(
        descriptor: SolverDescriptor,
        vehicle: BaseVehicleConfig,
        params: dict[str, Any] | None = None,
        **_: Any,
    ) -> SolverRun:
        calls.append((descriptor.solver_id, threading.current_thread() is threading.main_thread()))
        assert release.wait(30.0), "the test never released the solver"
        return execute_solver(descriptor, vehicle, params, enable_logging=False)

    return execute


def _cancellable_execute(
    calls: list[str], stopped: threading.Event
) -> Callable[..., SolverRun]:
    """Wrap execute_solver so that it blocks until its run is cancelled, as XFOIL does.

    Each call records the solver ID. ``stopped`` is set once the solver sees the cancel.
    """

    def execute(
        descriptor: SolverDescriptor,
        vehicle: BaseVehicleConfig,
        params: dict[str, Any] | None = None,
        *,
        cancel_token: CancelToken | None = None,
        **_: Any,
    ) -> SolverRun:
        assert cancel_token is not None, "the Flight Deck must pass a cancel token"
        calls.append(descriptor.solver_id)
        killed = threading.Event()
        with cancel_token.on_cancel(killed.set):
            assert killed.wait(30.0), "the test never cancelled the solver"
        stopped.set()
        cancel_token.raise_if_cancelled()
        return execute_solver(descriptor, vehicle, params, enable_logging=False)

    return execute


def test_repaired_solvers_catalog_contains_only_repaired() -> None:
    """Verify that REPAIRED_SOLVERS strictly exposes only verified solvers."""
    ids = [s.solver_id for s in REPAIRED_SOLVERS]
    assert ids == [
        "point_mass_3dof_boost",
        "parachute_descent",
        "heiser_pratt_cycle",
        "mattingly_cycle",
        "grzywka_nozzle",
        "conical_inlet",
        "multi_shock_inlet",
        "trefftz_induced_drag",
        "xfoil_polar",
        "wing_twist",
        "avl_vortex_lattice",
        "su2_euler_decks",
        "su2_euler",
        "gmsh_euler_mesh",
        "gmsh_step_slicer",
        "openvsp_model",
        "barrowman_stability",
        "barrowman_extended",
        "datcom_class_stability",
        "ackeret_fin_check",
        "launch_angle_optimizer",
        "bates_grain",
        "constraint_analysis",
        "wing_design_loop",
    ], "Only repaired solvers must be in catalog"

    trajectory = REPAIRED_SOLVERS[0]
    assert trajectory.solver_cls is PointMass3DOFBoostAnalysis
    assert trajectory.fidelity == FidelityLevel.LEVEL_0
    assert trajectory.discipline == "FLIGHT DYNAMICS"

    ramjet = _ramjet_descriptor()
    assert ramjet.solver_cls is HeiserPrattCycleAnalysis
    assert ramjet.fidelity == FidelityLevel.LEVEL_2
    assert ramjet.discipline == "PROPULSION"

    stability = next(s for s in REPAIRED_SOLVERS if s.solver_id == "barrowman_stability")
    assert stability.solver_cls is BarrowmanStabilityAnalysis
    assert stability.discipline in SolversStoreView.DISCIPLINES

    # Verify no unverified methods exist
    for unverified in ("avl", "xfoil", "su2", "ramjet", "openvsp", "datcom"):
        assert unverified not in ids, f"Unverified solver '{unverified}' must not be listed"


def test_no_emojis_in_repaired_solver_descriptors() -> None:
    """Verify that all strings in REPAIRED_SOLVERS descriptors are free of emojis."""
    for desc in REPAIRED_SOLVERS:
        _assert_no_emojis(desc.name)
        _assert_no_emojis(desc.discipline)
        _assert_no_emojis(desc.description)
        _assert_no_emojis(desc.required_components_desc)
        for _, unit, title in desc.headline_outputs:
            _assert_no_emojis(unit)
            _assert_no_emojis(title)


def test_check_solver_compatibility_none_vehicle() -> None:
    """Verify compatibility evaluation when no vehicle is loaded."""
    desc = REPAIRED_SOLVERS[0]
    is_ready, msg = check_solver_compatibility(desc, None)
    assert not is_ready
    assert "No active vehicle loaded" in msg
    _assert_no_emojis(msg)


def test_check_solver_compatibility_empty_vehicle() -> None:
    """Verify compatibility evaluation when vehicle is missing required components."""
    desc = REPAIRED_SOLVERS[0]
    harpoon_path = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
    vehicle = BaseVehicleConfig.from_toml(harpoon_path)

    # Empty vehicle
    empty_vehicle = BaseVehicleConfig(name="EmptyRocket")
    is_ready, msg = check_solver_compatibility(desc, empty_vehicle)
    assert not is_ready
    assert "booster propulsion" in msg

    # Missing booster propulsion
    no_prop = BaseVehicleConfig.from_toml(harpoon_path)
    no_prop.propulsion.clear()
    is_ready, msg = check_solver_compatibility(desc, no_prop)
    assert not is_ready
    assert "booster propulsion" in msg

    # Missing body
    no_body = BaseVehicleConfig.from_toml(harpoon_path)
    no_body.bodies.clear()
    is_ready, msg = check_solver_compatibility(desc, no_body)
    assert not is_ready
    assert "fuselage/body" in msg

    # Missing total_mass
    no_mass = BaseVehicleConfig.from_toml(harpoon_path)
    no_mass.mass_properties = None
    is_ready, msg = check_solver_compatibility(desc, no_mass)
    assert not is_ready
    assert "positive total_mass" in msg

    # Original vehicle is ready
    is_ready, msg = check_solver_compatibility(desc, vehicle)
    assert is_ready
    assert "Ready" in msg
    _assert_no_emojis(msg)


def test_check_solver_compatibility_harpoon_example() -> None:
    """Verify compatibility with AGM-84 Harpoon reference configuration."""
    harpoon_path = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
    vehicle = BaseVehicleConfig.from_toml(harpoon_path)

    desc = REPAIRED_SOLVERS[0]
    is_ready, msg = check_solver_compatibility(desc, vehicle)
    assert is_ready
    assert "Ready" in msg
    _assert_no_emojis(msg)


def test_check_solver_compatibility_alvrj_example() -> None:
    """Verify compatibility with ALVRJ reference configuration."""
    alvrj_path = Path("Hangar/examples/ALVRJ/ALVRJ.toml")
    vehicle = BaseVehicleConfig.from_toml(alvrj_path)

    desc = REPAIRED_SOLVERS[0]
    is_ready, msg = check_solver_compatibility(desc, vehicle)
    assert is_ready
    assert "Ready" in msg
    _assert_no_emojis(msg)


def test_resolve_fins_name_candidates() -> None:
    """Verify resolve_fins_name accurately selects aerodynamic fin components."""
    harpoon_path = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
    vehicle = BaseVehicleConfig.from_toml(harpoon_path)

    # In Harpoon, candidate fins are ['mid_body_wings', 'aft_control_fins', 'planar_equivalent']
    # 'aft_control_fins' contains 'fin'
    assert resolve_fins_name(vehicle) == "aft_control_fins"

    # Vehicle with no aero surfaces
    vehicle.aero_surfaces.clear()
    assert resolve_fins_name(vehicle) is None


def test_available_solvers_list_population_and_labels() -> None:
    """Verify SolverTile and SolversStoreView render without emojis and reflect state."""
    harpoon_path = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
    vehicle = BaseVehicleConfig.from_toml(harpoon_path)
    desc = REPAIRED_SOLVERS[0]

    # Test SolverTile directly
    tile = SolverTile(descriptor=desc)
    tile.update_status(vehicle)
    assert tile.is_ready is True
    assert tile.is_staged is False
    prompt_str = str(tile.render())
    assert "[L0]" in prompt_str
    assert "Point-Mass 3-DOF Boost" in prompt_str
    assert "[READY]" in prompt_str
    assert "[STAGED]" not in prompt_str
    _assert_no_emojis(prompt_str)

    # Test with incompatible vehicle
    tile.update_status(None)
    assert tile.is_ready is False
    prompt_inapplicable_str = str(tile.render())
    assert "[INAPPLICABLE]" in prompt_inapplicable_str
    _assert_no_emojis(prompt_inapplicable_str)

    # Test with staged solver
    tile.update_status(vehicle, staged_ids=["point_mass_3dof_boost"])
    assert tile.is_staged is True
    assert tile.has_class("-staged")
    prompt_staged_str = str(tile.render())
    assert "[STAGED]" in prompt_staged_str
    _assert_no_emojis(prompt_staged_str)

    # Test SolversStoreView and disciplines
    store = SolversStoreView(REPAIRED_SOLVERS, vehicle)
    assert len(store.DISCIPLINES) > 0
    assert "FLIGHT DYNAMICS" in store.DISCIPLINES


def test_flight_deck_pipeline_staging_and_clear() -> None:
    """Verify pipeline staging, stage count, and clearing."""
    fd = FlightDeckView()
    desc = REPAIRED_SOLVERS[0]

    assert len(fd.pipeline) == 0
    fd.stage_solver(desc)
    assert len(fd.pipeline) == 1
    assert fd.pipeline[0].descriptor is desc

    fd.stage_solver(desc)
    assert len(fd.pipeline) == 2

    fd.action_clear_pipeline()
    assert len(fd.pipeline) == 0


def test_flight_deck_run_solver_execution() -> None:
    """Verify solver execution via run_solver with enable_logging=False."""
    harpoon_path = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
    vehicle = BaseVehicleConfig.from_toml(harpoon_path)

    fd = FlightDeckView(active_vehicle=vehicle, active_vehicle_path=harpoon_path)
    desc = REPAIRED_SOLVERS[0]

    # Explicitly run with enable_logging=False so no FlightLogs/ files are created
    results = fd.run_solver(desc, enable_logging=False)
    assert results is not None
    assert isinstance(results, PointMassBoostResults)
    assert results.burnout_mach > 0.8
    assert results.burnout_velocity > 200.0
    assert results.nominal_burn_time > 0.0


def test_number_formatting() -> None:
    """Verify formatting of numerical output telemetry."""
    assert FlightDeckView._format_number(0.0) == "0"
    assert FlightDeckView._format_number(125000.0, "Pa") == "125,000"
    assert FlightDeckView._format_number(2.5e7, "Pa") == "2.500e+07"
    assert FlightDeckView._format_number(285.456, "m/s") == "285.5"
    assert FlightDeckView._format_number(0.8734, "-") == "0.873"
    assert FlightDeckView._format_number("text") == "text"


def test_flight_deck_interactive_navigation_and_staging() -> None:
    """Verify interactive focus, 'a' key, Enter key, double-click, and styling via pilot."""
    import asyncio

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(120, 36)) as pilot:
            # Confirm startup tab is main
            tabs = app.query_one(TabbedContent)
            assert tabs.active == "main"

            # Switch to Flight Deck tab via 'f' key
            await pilot.press("f")
            await pilot.pause(0.2)
            assert tabs.active == "flight-deck"

            fd = app.query_one(FlightDeckView)
            tile = app.query_one(SolverTile)
            assert tile is not None

            # Initially, tile is not focused and Enter does NOT stage
            assert tile.has_focus is False
            await pilot.press("enter")
            await pilot.pause(0.1)
            assert len(fd.pipeline) == 0

            # Clicking the tile directly focuses it
            await pilot.click(tile)
            await pilot.pause(0.1)
            assert tile.has_focus is True
            assert "[L0]" in str(tile.render())
            assert "Point-Mass 3-DOF Boost" in str(tile.render())
            _assert_no_emojis(str(tile.render()))

            # Key 'a' adds to pipeline
            await pilot.press("a")
            await pilot.pause(0.1)
            assert len(fd.pipeline) == 1
            assert tile.is_staged is True
            assert tile.has_class("-staged")
            assert "[STAGED]" in str(tile.render())
            _assert_no_emojis(str(tile.render()))

            # Key 'enter' adds to pipeline again
            await pilot.press("enter")
            await pilot.pause(0.1)
            assert len(fd.pipeline) == 2

            # Key 'c' clears pipeline
            await pilot.press("c")
            await pilot.pause(0.1)
            assert len(fd.pipeline) == 0
            assert tile.is_staged is False
            assert not tile.has_class("-staged")
            assert "[STAGED]" not in str(tile.render())

            # Double-click event adds to pipeline
            click_evt = events.Click(
                tile, 0, 0, 0, 0, button=1, shift=False, meta=False, ctrl=False, chain=2
            )
            tile.on_click(click_evt)
            await pilot.pause(0.1)
            assert len(fd.pipeline) == 1
            assert tile.is_staged is True
            assert tile.has_class("-staged")

    asyncio.run(_test())


def test_flight_deck_results_vertical_scroll_and_persistence() -> None:
    """Verify that results card contains VerticalScroll and selection persists across hover."""
    import asyncio

    from textual.app import App, ComposeResult
    from textual.containers import ScrollableContainer

    from Terminal.widgets import FlightLogsTree

    class TestApp(App[None]):
        def compose(self) -> ComposeResult:
            yield FlightDeckView(id="flightdeck")

    async def _test() -> None:
        app = TestApp()
        async with app.run_test() as pilot:
            await pilot.pause(0.1)
            fd = app.query_one("#flightdeck", FlightDeckView)
            tree = app.query_one("#flightdeck-runs-tree", FlightLogsTree)

            # 1. Verify results scroll container exists
            scroll = fd.query_one("#flightdeck-results-scroll", ScrollableContainer)
            assert scroll is not None

            # 2. Test selection persistence across hover
            sample_run = Path("FlightLogs/ALVRJ/point_mass_3dof_boost_2026-09-20_195902")
            if not sample_run.is_dir():
                pytest.skip("Historical run directory not found")

            log_file = sample_run / "execution.log"
            csv_file = sample_run / "summary.csv"

            # User selects log_file
            fd._on_flightlog_selected(FlightLogsTree.FlightLogSelected(tree, log_file))
            assert fd._selected_flightlog_path == log_file
            results_card = fd.query_one("#flightdeck-results-card")
            assert results_card.border_title == f"File: {log_file.name}"

            # User hovers over csv_file
            fd._on_flightlog_highlighted(FlightLogsTree.FlightLogHighlighted(tree, csv_file))
            assert results_card.border_title == f"File: {csv_file.name}"
            # Selected path remains log_file
            assert fd._selected_flightlog_path == log_file

            # Mouse leaves hover (posts None) -> restores selected log_file
            fd._on_flightlog_highlighted(FlightLogsTree.FlightLogHighlighted(tree, None))
            assert results_card.border_title == f"File: {log_file.name}"

            # Mouse leaves runs card completely -> restores selected log_file
            fd._on_runs_card_leave()
            assert results_card.border_title == f"File: {log_file.name}"

            # Switching back to inspector clears selected flightlog
            fd.action_show_inspector()
            assert fd._selected_flightlog_path is None
            assert results_card.border_title == "Solver Inspector"

    asyncio.run(_test())


def test_flight_deck_run_solver_generates_all_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that run_solver generates figures, artifacts, results.json, and summary.csv."""
    from YAADO_Core.Foundation.flight_logger import FlightLogger

    harpoon_path = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
    vehicle = BaseVehicleConfig.from_toml(harpoon_path)

    # Monkeypatch FlightLogger so all disk writes go to tmp_path (FlightLogs/ is not touched)
    orig_init = FlightLogger.__init__

    def patched_init(
        self: FlightLogger,
        vehicle_name: str,
        analysis_name: str,
        enabled: bool = True,
        log_to_console: bool = False,
        show_figures: bool = False,
        log_level: int = 20,
    ) -> None:
        # Initialize with enabled=False so no directories are created in FlightLogs/
        orig_init(
            self,
            vehicle_name,
            analysis_name,
            enabled=False,
            log_to_console=log_to_console,
            show_figures=show_figures,
            log_level=log_level,
        )
        self.enabled = enabled
        self.output_dir = tmp_path / vehicle_name / self.run_folder_name
        self.figures_dir = self.output_dir / "figures"
        self.artifacts_dir = self.output_dir / "artifacts"
        self.log_file_path = self.output_dir / "execution.log"
        self._setup_directories()
        self._setup_logging()

    monkeypatch.setattr(FlightLogger, "__init__", patched_init)

    fd = FlightDeckView(active_vehicle=vehicle, active_vehicle_path=harpoon_path)
    desc = REPAIRED_SOLVERS[0]

    results = fd.run_solver(desc, enable_logging=True)
    assert results is not None
    assert isinstance(results, PointMassBoostResults)

    # Find the output directory created in tmp_path
    vehicle_output_dirs = list((tmp_path / vehicle.name).iterdir())
    assert len(vehicle_output_dirs) == 1
    run_dir = vehicle_output_dirs[0]

    # Verify all 6 artifacts were generated
    assert (run_dir / "results.json").is_file(), "results.json must be generated"
    assert (run_dir / "summary.csv").is_file(), "summary.csv must be generated"
    assert (run_dir / "execution.log").is_file(), "execution.log must be generated"
    assert (run_dir / "figures" / "boost_phase.png").is_file(), "boost_phase.png must be generated"
    assert (
        run_dir / "figures" / "launch_angle_sweep.png"
    ).is_file(), "launch_angle_sweep.png must be generated"
    assert (
        run_dir / "artifacts" / "launch_angle_sweep.csv"
    ).is_file(), "launch_angle_sweep.csv must be generated"


def test_aerospace_symbol_formatting() -> None:
    """Verify that stage parameters format using compact aerospace symbols and no emojis."""
    desc = REPAIRED_SOLVERS[0]
    stage = PipelineStage(descriptor=desc, params=dict(desc.default_params))
    badge = format_stage_param_specs(stage)

    # Check key symbols
    assert "γ₀=83°" in badge
    assert "h₀=100m" in badge
    assert "h_g=0m" in badge
    assert "t_max=300s" in badge
    assert "stop_burnout=True" in badge
    _assert_no_emojis(badge)

    # Change params and verify symbol formatting updates
    stage.params["launch_angle_deg"] = 75.0
    stage.params["altitude_m"] = 250.0
    stage.params["stop_at_burnout"] = False
    badge_updated = format_stage_param_specs(stage)
    assert "γ₀=75°" in badge_updated
    assert "h₀=250m" in badge_updated
    assert "stop_burnout=False" in badge_updated
    _assert_no_emojis(badge_updated)


def test_flight_deck_pipeline_stage_symbols_display() -> None:
    """Verify that staged pipeline options display compact aerospace symbols instead of words."""
    import asyncio

    from textual.app import App, ComposeResult

    harpoon_path = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
    vehicle = BaseVehicleConfig.from_toml(harpoon_path)

    class TestApp(App[None]):
        def compose(self) -> ComposeResult:
            yield FlightDeckView(active_vehicle=vehicle, id="flightdeck")

    async def _test() -> None:
        app = TestApp()
        async with app.run_test() as pilot:
            await pilot.pause(0.1)
            fd = app.query_one("#flightdeck", FlightDeckView)
            desc = REPAIRED_SOLVERS[0]

            # Stage solver
            fd.stage_solver(desc)
            await pilot.pause(0.1)

            pipeline_list = fd.query_one("#flightdeck-pipeline-list", OptionList)
            assert pipeline_list.option_count == 1
            option = pipeline_list.get_option_at_index(0)
            prompt_str = str(option.prompt)

            # Assert aerospace symbols are present in prompt
            assert "γ₀=83°" in prompt_str
            assert "h₀=100m" in prompt_str
            assert "stop_burnout=True" in prompt_str
            assert "[READY]" in prompt_str
            _assert_no_emojis(prompt_str)

            # Update a parameter on stage 1 via ParamChanged event
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            fd._on_param_changed(
                SolverParamsForm.ParamChanged(
                    form=form,
                    name="launch_angle_deg",
                    value=72.5,
                    is_valid=True,
                    stage_index=1,
                )
            )
            await pilot.pause(0.1)

            # Option prompt in pipeline list should now reflect tuned symbol
            updated_option = pipeline_list.get_option_at_index(0)
            updated_prompt_str = str(updated_option.prompt)
            assert "γ₀=72.5°" in updated_prompt_str
            assert "stop_burnout=True" in updated_prompt_str
            _assert_no_emojis(updated_prompt_str)

    asyncio.run(_test())


def test_flight_deck_run_solver_with_custom_parameters() -> None:
    """Verify run_solver executes with custom parameter overrides."""
    harpoon_path = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
    vehicle = BaseVehicleConfig.from_toml(harpoon_path)

    fd = FlightDeckView(active_vehicle=vehicle, active_vehicle_path=harpoon_path)
    desc = REPAIRED_SOLVERS[0]

    custom_params = {
        "launch_angle_deg": 45.0,
        "altitude_m": 500.0,
        "ground_altitude_m": 0.0,
        "t_max_s": 50.0,
        "stop_at_burnout": True,
    }
    results = fd.run_solver(desc, enable_logging=False, params=custom_params)
    assert results is not None
    assert isinstance(results, PointMassBoostResults)
    assert results.burnout_mach > 0.8


def test_flight_deck_solver_form_scrollable() -> None:
    """Verify that clicking on a solver loads its requirements and the form is vertically scrollable."""
    import asyncio

    from textual.app import App, ComposeResult
    from textual.widgets import Static

    harpoon_path = Path("Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml")
    vehicle = BaseVehicleConfig.from_toml(harpoon_path)

    class TestApp(App[None]):
        def compose(self) -> ComposeResult:
            yield FlightDeckView(active_vehicle=vehicle, id="flightdeck")

    async def _test() -> None:
        app = TestApp()
        async with app.run_test(size=(120, 24)) as pilot:
            await pilot.pause(0.2)
            fd = app.query_one("#flightdeck", FlightDeckView)
            tile = fd.query_one(SolverTile)

            # Click on solver tile
            await pilot.click(tile)
            await pilot.pause(0.2)

            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            assert form is not None
            assert not form.has_class("-hidden")

            # Requirements follow the parameters, in the footer
            footer = form.query_one("#solver-form-footer", Static)
            footer_text = str(footer.render())
            assert "booster motor" in footer_text.lower() and "solidmotor" in footer_text.lower()

            # Verify that form content overflows visible height and is scrollable
            assert form.virtual_size.height > form.size.height
            assert form.scroll_y == 0

            # Scroll down and verify scroll_y increases
            form.scroll_end(animate=False)
            await pilot.pause(0.1)
            assert form.scroll_y > 0

            # Scroll back home
            form.scroll_home(animate=False)
            await pilot.pause(0.1)
            assert form.scroll_y == 0

    asyncio.run(_test())


def test_ramjet_compatibility_follows_the_vehicle_propulsion() -> None:
    """The ramjet cycle is ready only for a vehicle with exactly one ramjet."""
    desc = _ramjet_descriptor()

    is_ready, msg = check_solver_compatibility(desc, BaseVehicleConfig.from_toml(ALVRJ_TOML))
    assert is_ready
    assert "sustainer" in msg
    _assert_no_emojis(msg)

    is_ready, msg = check_solver_compatibility(desc, BaseVehicleConfig.from_toml(HARPOON_TOML))
    assert not is_ready
    assert "Missing ramjet" in msg

    twin = BaseVehicleConfig(
        name="twin",
        propulsion={
            "left": RamjetEngine(design_mach=2.5, combustor_temp=2000.0, nozzle_area_ratio=2.0),
            "right": RamjetEngine(design_mach=2.5, combustor_temp=2000.0, nozzle_area_ratio=2.0),
        },
    )
    is_ready, msg = check_solver_compatibility(desc, twin)
    assert not is_ready
    assert "left" in msg and "right" in msg


def test_ramjet_run_uses_toml_values_when_parameters_are_blank() -> None:
    """Default parameters leave Mach, Tt4 and mass flow to the vehicle."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_TOML)
    fd = FlightDeckView(active_vehicle=vehicle, active_vehicle_path=ALVRJ_TOML)

    results = fd.run_solver(_ramjet_descriptor(), enable_logging=False)

    assert isinstance(results, HeiserPrattResults)
    assert results.inputs.mach == 2.6
    assert results.inputs.tt4 == 2150.0
    assert results.thrust_real > 10000.0


def test_ramjet_run_applies_custom_parameters() -> None:
    """Tuned parameters override the vehicle's design point."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_TOML)
    fd = FlightDeckView(active_vehicle=vehicle, active_vehicle_path=ALVRJ_TOML)
    desc = _ramjet_descriptor()

    params = {**desc.default_params, "mach": 3.0, "altitude_m": 12000.0, "eta_inlet": 0.7}
    results = fd.run_solver(desc, enable_logging=False, params=params)

    assert isinstance(results, HeiserPrattResults)
    assert results.inputs.mach == 3.0
    assert results.inputs.altitude == 12000.0
    assert results.inputs.eta_inlet == 0.7


def test_ramjet_without_throat_needs_a_mass_flow_from_the_form() -> None:
    """A throatless ramjet is runnable, but fails clearly until the flow is set."""
    engine = RamjetEngine(design_mach=2.5, combustor_temp=2000.0, nozzle_area_ratio=2.0)
    vehicle = BaseVehicleConfig(name="no_throat", propulsion={"ramjet": engine})
    fd = FlightDeckView(active_vehicle=vehicle)
    desc = _ramjet_descriptor()

    is_ready, msg = check_solver_compatibility(desc, vehicle)
    assert is_ready
    assert "air mass flow" in msg

    assert fd.run_solver(desc, enable_logging=False) is None

    params = {**desc.default_params, "mdot_air": 12.0}
    results = fd.run_solver(desc, enable_logging=False, params=params)
    assert isinstance(results, HeiserPrattResults)
    assert results.mdot_air == 12.0


def test_ramjet_stage_badge_skips_blank_parameters() -> None:
    """Parameters left to the vehicle must not show as 'None' in the pipeline."""
    desc = _ramjet_descriptor()
    stage = PipelineStage(descriptor=desc, params=dict(desc.default_params))

    badge = format_stage_param_specs(stage)
    assert "None" not in badge
    assert "η_i" not in badge

    stage.params["mach"] = 3.0
    stage.params["eta_inlet"] = 0.8
    assert "M=3" in format_stage_param_specs(stage)
    assert "η_i=0.8" in format_stage_param_specs(stage)
    _assert_no_emojis(format_stage_param_specs(stage))


def test_completion_message_reports_the_solver_headline() -> None:
    """The run notification must not report a trajectory metric for a ramjet."""
    vehicle = BaseVehicleConfig.from_toml(ALVRJ_TOML)
    fd = FlightDeckView(active_vehicle=vehicle)
    desc = _ramjet_descriptor()
    results = fd.run_solver(desc, enable_logging=False)
    assert results is not None

    message = fd._completion_message(desc, results)
    assert message.startswith("Completed Heiser & Pratt Ramjet Cycle (Net Thrust: ")
    assert message.endswith(" N)")
    assert "Mach" not in message


def test_ramjet_full_workflow_through_the_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Select, tune, run and stage the ramjet cycle with the real key bindings."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-heiser_pratt_cycle", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            assert form.query_one("#param-inp-mach", Input).value == ""
            assert form.query_one("#param-inp-mach", Input).placeholder == "TOML"

            # A symbol such as [M] must not be read as Rich markup
            labels = [str(label.render()) for label in form.query(".form-label").results(Static)]
            assert "Flight Mach [M]:" in labels
            assert "Fuel Heating Value [LHV]:" in labels

            # Tune through the form, then run with the 'r' binding
            form.query_one("#param-inp-mach", Input).value = "3.0"
            await pilot.pause(0.1)
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Net Thrust" in content
            assert " kN)" in content
            assert "Fuel-Air Ratio" in content
            assert "Placeholder values used for: inlet_recovery" in content

            # Clearing the input returns the value to the vehicle
            await pilot.press("b")
            await pilot.pause(0.2)
            form.query_one("#param-inp-mach", Input).value = ""
            await pilot.pause(0.1)
            assert fd._active_params["mach"] is None

            # A mixed pipeline runs both solvers with their own parameters
            await pilot.press("a")
            await pilot.pause(0.1)
            await pilot.click(fd.query_one("#tile-solver-point_mass_3dof_boost", SolverTile))
            await pilot.pause(0.3)
            await pilot.press("a")
            await pilot.pause(0.1)
            assert [s.descriptor.solver_id for s in fd.pipeline] == [
                "heiser_pratt_cycle",
                "point_mass_3dof_boost",
            ]
            pipeline_list = fd.query_one("#flightdeck-pipeline-list", OptionList)
            assert "[READY]" in str(pipeline_list.get_option_at_index(0).prompt)
            await pilot.press("x")
            await _wait_for_run(pilot, fd)

    asyncio.run(_test())

    runs = sorted(p.parent.name for p in (tmp_path / "FlightLogs" / "ALVRJ").glob("*/results.json"))
    assert sum(name.startswith("heiser_pratt_cycle_") for name in runs) >= 2
    assert sum(name.startswith("point_mass_3dof_boost_") for name in runs) == 1


def test_param_change_from_previous_solver_is_ignored() -> None:
    """A change queued by the old form must not leak into the next solver's params."""
    import asyncio

    from textual.app import App, ComposeResult

    vehicle = BaseVehicleConfig.from_toml(ALVRJ_TOML)

    class TestApp(App[None]):
        def compose(self) -> ComposeResult:
            yield FlightDeckView(active_vehicle=vehicle, id="flightdeck")

    async def _test() -> None:
        app = TestApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.pause(0.2)
            fd = app.query_one("#flightdeck", FlightDeckView)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            tiles = [fd.query_one(f"#tile-solver-{s.solver_id}", SolverTile) for s in REPAIRED_SOLVERS]
            old, new = tiles[0], tiles[1]
            old.post_message(SolverTile.SolverHighlighted(old.descriptor, old.is_ready, old.status_msg))
            await pilot.pause(0.3)
            assert form.descriptor is old.descriptor
            stale = SolverParamsForm.ParamChanged(form, old.descriptor.parameters[0].name, 1.0, is_valid=True)
            new.post_message(SolverTile.SolverHighlighted(new.descriptor, new.is_ready, new.status_msg))
            await pilot.pause(0.3)
            fd.post_message(stale)
            await pilot.pause(0.1)
            assert set(fd._active_params) == {p.name for p in new.descriptor.parameters}
            assert fd._active_params == new.descriptor.default_params

    asyncio.run(_test())


def test_form_keeps_controls_when_highlight_events_arrive_together() -> None:
    """A click sends focus and click highlights at once; the form must still fill.

    Cancelling a remount for the second event used to leave the form empty.
    """
    import asyncio

    from textual.app import App, ComposeResult

    vehicle = BaseVehicleConfig.from_toml(ALVRJ_TOML)

    class TestApp(App[None]):
        def compose(self) -> ComposeResult:
            yield FlightDeckView(active_vehicle=vehicle, id="flightdeck")

    async def _test() -> None:
        app = TestApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.pause(0.2)
            fd = app.query_one("#flightdeck", FlightDeckView)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            tiles = [fd.query_one(f"#tile-solver-{s.solver_id}", SolverTile) for s in REPAIRED_SOLVERS]

            for tile in (tiles[1], tiles[0], tiles[1]):
                tile.focus()
                tile.post_message(
                    SolverTile.SolverHighlighted(tile.descriptor, tile.is_ready, tile.status_msg)
                )
                await pilot.pause(0.3)
                assert form.descriptor is tile.descriptor
                assert len(form.query("#solver-form-header")) == 1
                numeric = [
                    p for p in tile.descriptor.parameters if p.param_type is not bool and p.choices is None
                ]
                assert len(form.query(Input)) == len(numeric)
                assert set(fd._active_params) == {p.name for p in tile.descriptor.parameters}

            # Rapid switching must settle on the last solver without hanging
            for index in range(30):
                tiles[index % 2].focus()
                await asyncio.sleep(0)
            await pilot.pause(0.5)
            assert form.descriptor is tiles[1].descriptor
            assert len(form.query("#solver-form-header")) == 1

    asyncio.run(_test())


def test_optional_parameter_input_validation() -> None:
    """Blank is valid only for optional parameters; bounds still apply to typed values."""
    import asyncio

    from textual.app import App, ComposeResult

    vehicle = BaseVehicleConfig.from_toml(ALVRJ_TOML)

    class TestApp(App[None]):
        def compose(self) -> ComposeResult:
            yield FlightDeckView(active_vehicle=vehicle, id="flightdeck")

    async def _test() -> None:
        app = TestApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.pause(0.2)
            fd = app.query_one("#flightdeck", FlightDeckView)
            fd.query_one("#tile-solver-heiser_pratt_cycle", SolverTile).focus()
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)

            mach = form.query_one("#param-inp-mach", Input)
            mach.value = "0.5"
            await pilot.pause(0.1)
            assert mach.has_class("-invalid")
            assert fd._active_params["mach"] is None

            mach.value = ""
            await pilot.pause(0.1)
            assert not mach.has_class("-invalid")
            assert fd._active_params["mach"] is None

            altitude = form.query_one("#param-inp-altitude_m", Input)
            altitude.value = ""
            await pilot.pause(0.1)
            assert altitude.has_class("-invalid")
            assert fd._active_params["altitude_m"] == 10000.0

    asyncio.run(_test())


def test_stability_run_through_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Select, tune and run the Barrowman solver with the real key bindings."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(HARPOON_TOML), HARPOON_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-barrowman_stability", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            assert form.query_one("#param-inp-mach", Input).value == "0.3"
            assert form.query_one("#param-inp-cg_from_nose", Input).placeholder == "TOML"

            form.query_one("#param-inp-cg_from_nose", Input).value = "2.2"
            await pilot.pause(0.1)
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Static Margin" in content
            assert " cal" in content
            assert "below the required" in content
            assert fd._active_params["cg_from_nose"] == 2.2

    asyncio.run(_test())


def test_avl_run_through_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run AVL from its tile and find the pictures of the model in the run folder."""
    import asyncio

    from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import avl_problem

    if avl_problem() is not None:
        pytest.skip("OptVL does not load")
    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(HARPOON_TOML), HARPOON_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-avl_vortex_lattice", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            assert form.query_one("#param-inp-mach", Input).value == "0.3"
            form.query_one("#param-inp-alpha_list_deg", Input).value = "0, 4"
            await pilot.pause(0.1)
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Static Margin" in content
            assert "Neutral Point from Nose" in content
            assert "slender-body source line" in content

        runs = list(Path("FlightLogs", "AGM-84_HARPOON").glob("avl_vortex_lattice_*"))
        assert len(runs) == 1
        assert (runs[0] / "figures" / "avl_model.png").is_file()
        assert (runs[0] / "artifacts" / "AGM-84_HARPOON.avl").is_file()

    asyncio.run(_test())


def test_openvsp_run_through_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Build the OpenVSP model from its tile and find the model and its picture."""
    import asyncio

    from YAADO_Core.modules.airframe.generator_methods.openvsp import openvsp_status

    if openvsp_status()[1] is not None:
        pytest.skip("OpenVSP is not available")
    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-openvsp_model", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Volume Difference" in content
            assert "ALVRJ.vsp3" in content

        runs = list(Path("FlightLogs", "ALVRJ").glob("openvsp_model_*"))
        assert len(runs) == 1
        assert (runs[0] / "artifacts" / "ALVRJ.vsp3").is_file()
        assert (runs[0] / "figures" / "openvsp_model.png").is_file()

    asyncio.run(_test())


def test_ackeret_run_through_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the Ackeret check from its tile and see both methods in the results."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-ackeret_fin_check", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            form.query_one("#param-inp-mach", Input).value = "2.5"
            form.query_one("#param-inp-cg_from_nose", Input).value = "4.0"
            await pilot.pause(0.1)
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Static Margin (Ackeret)" in content
            assert "Static Margin (Barrowman)" in content
            assert "Statically unstable" in content

    asyncio.run(_test())


def test_datcom_run_through_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the DATCOM-class solver from its tile with the default supersonic Mach."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-datcom_class_stability", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            assert form.query_one("#param-inp-mach", Input).value == "2.0"
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Static Margin" in content
            assert "Margin Above Required" in content

    asyncio.run(_test())


def test_extended_run_through_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the extended Barrowman solver from its tile and see the fin sizing."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(HARPOON_TOML), HARPOON_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-barrowman_extended", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            form.query_one("#param-inp-alpha_deg", Input).value = "8"
            await pilot.pause(0.1)
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Static Margin (with body lift)" in content
            assert "Tail Fin Span for Required Margin" in content

    asyncio.run(_test())


def test_conical_inlet_run_through_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Set the spike angle in the form, run the inlet and see its recovery."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-conical_inlet", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            assert form.query_one("#param-inp-cone_half_angle_deg", Input).placeholder == "TOML"
            form.query_one("#param-inp-cone_half_angle_deg", Input).value = "21"
            await pilot.pause(0.1)
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Total-Pressure Recovery" in content
            assert "Conical Shock Angle" in content

    asyncio.run(_test())


def test_multi_shock_inlet_run_through_the_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Enter ramp angles as a comma list in the form and run the inlet."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-multi_shock_inlet", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            form.query_one("#param-inp-deflections_deg", Input).value = "8, 9, 10"
            await pilot.pause(0.1)
            assert fd._active_params["deflections_deg"] == (8.0, 9.0, 10.0)
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Total Ramp Turning" in content
            assert "27 deg" in content

    asyncio.run(_test())


def test_mattingly_run_through_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the parametric cycle from its tile with a Mach override."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-mattingly_cycle", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            assert form.query_one("#param-inp-mach", Input).placeholder == "TOML"
            form.query_one("#param-inp-mach", Input).value = "3.0"
            await pilot.pause(0.1)
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Specific Thrust F/m0" in content
            assert "Overall Efficiency" in content
            assert "Placeholder values used for" in content

    asyncio.run(_test())


def test_grzywka_run_through_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run the nozzle sizing from its tile with a capture area."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)

            tile = fd.query_one("#tile-solver-grzywka_nozzle", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            assert form.query_one("#param-inp-capture_area", Input).placeholder == "throat"
            form.query_one("#param-inp-capture_area", Input).value = "0.05"
            await pilot.pause(0.1)
            await pilot.press("r")
            await _wait_for_run(pilot, fd)
            content = str(fd.query_one("#flightdeck-results-content", Static).render())
            assert "Exit Diameter (full expansion)" in content
            assert "Throat Diameter" in content

    asyncio.run(_test())


def test_parameter_hints_wrap_instead_of_being_cut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """At the minimum terminal size, every hint is shown in full on its own wrapping line."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(110, 28)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)
            for desc in REPAIRED_SOLVERS:
                tile = fd.query_one(f"#tile-solver-{desc.solver_id}", SolverTile)
                tile.scroll_visible(animate=False)
                await pilot.pause(0.05)
                await pilot.click(tile)
                await app.workers.wait_for_complete()
                await pilot.pause(0.2)
                for param in desc.parameters:
                    hint = form.query_one(f"#param-hint-{param.name}", Static)
                    width = hint.content_size.width
                    assert width >= 20, (desc.solver_id, param.name, width)
                    needed = len(textwrap.wrap(param.description, width))
                    assert str(hint.render()) == param.description
                    assert hint.content_size.height >= needed, (desc.solver_id, param.name)

    asyncio.run(_test())


def test_xfoil_form_offers_the_vehicle_surfaces() -> None:
    """Surface and airfoil are lists: the surface preset to one with an airfoil, the airfoil blank."""
    import asyncio

    from textual.app import App, ComposeResult

    vehicle = BaseVehicleConfig.from_toml(HARPOON_TOML)
    desc = next(d for d in REPAIRED_SOLVERS if d.solver_id == "xfoil_polar")

    class TestApp(App[None]):
        def compose(self) -> ComposeResult:
            yield FlightDeckView(active_vehicle=vehicle, id="flightdeck")

    async def _test() -> None:
        app = TestApp()
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause(0.1)
            fd = app.query_one("#flightdeck", FlightDeckView)
            fd._current_highlighted_descriptor = desc
            fd._active_params = dict(desc.default_params)
            fd._render_solver_inspector(desc, True, "Ready")
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)

            def shown(name: str) -> object:
                """Value of a choice in the form, or None before the form is mounted."""
                selects = form.query(f"#param-inp-{name}").results(Select)
                return next((s.value for s in selects if form._widgets_mounted), None)

            await _wait_until(
                pilot,
                lambda: shown("surface") == "planar_equivalent"
                and fd._active_params.get("surface") == "planar_equivalent",
            )
            select = form.query_one("#param-inp-surface", Select)
            labels = [str(prompt) for prompt, _ in select._options]
            assert "aft_control_fins: no airfoil" in labels

            # Blank airfoil means the surface's own; it is not preselected
            airfoil = form.query_one("#param-inp-airfoil", Select)
            assert airfoil.value is Select.NULL
            assert fd._active_params.get("airfoil") is None

            select.value = "aft_control_fins"
            airfoil.value = "NACA0010"
            await _wait_until(
                pilot,
                lambda: fd._active_params.get("surface") == "aft_control_fins"
                and fd._active_params.get("airfoil") == "NACA0010",
            )

            fd.stage_solver(desc)
            await pilot.pause(0.1)
            assert fd.pipeline[-1].params["surface"] == "aft_control_fins"
            specs = format_stage_param_specs(fd.pipeline[-1])
            assert "surf=aft_control_fins" in specs and "foil=NACA0010" in specs

            # A stage's custom airfoil file, not in the list, is kept and shown
            fd.pipeline[-1].params["airfoil"] = "my_foils/sd7062.dat"
            fd._render_stage_params(1, fd.pipeline[-1])
            await _wait_until(pilot, lambda: shown("airfoil") == "my_foils/sd7062.dat")

    asyncio.run(_test())


def test_solver_runs_in_the_background_and_keeps_the_ui_responsive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run happens in a worker thread: keys still work and a second 'r' is ignored."""
    import asyncio

    monkeypatch.chdir(tmp_path)
    release = threading.Event()
    calls: list[tuple[str, bool]] = []
    monkeypatch.setattr(
        "Terminal.screens.flight_deck.execute_solver", _blocking_execute(release, calls)
    )

    async def _test() -> None:
        app = YaadoApp()
        notes: list[str] = []
        async with app.run_test(size=(110, 28)) as pilot:
            monkeypatch.setattr(app, "notify", lambda message, **_: notes.append(message))
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)
            tile = fd.query_one("#tile-solver-heiser_pratt_cycle", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)

            results_card = fd.query_one("#flightdeck-results-card")
            content = fd.query_one("#flightdeck-results-content", Static)
            indicator = fd.query_one("#flightdeck-run-indicator", LoadingIndicator)
            run_btn = fd.query_one("#solver-run-btn", Button)
            pipeline_btn = fd.query_one("#pipeline-run-btn", Button)
            try:
                await pilot.press("r")
                await pilot.pause(0.2)
                assert fd.is_running
                assert results_card.border_title == "Running Heiser & Pratt Ramjet Cycle"
                assert "RUNNING" in str(content.render())
                assert indicator.display
                assert run_btn.disabled and str(run_btn.label) == "Running…"
                assert pipeline_btn.disabled

                # The UI thread handles keys while the solver is still blocked
                await pilot.press("b")
                assert results_card.border_title == "Solver Inspector"
                await pilot.press("r")
                await pilot.pause(0.2)
                assert notes[-1] == (
                    "Heiser & Pratt Ramjet Cycle is still running. "
                    "Wait for it, or press k to cancel it."
                )
                await pilot.press("tab")
                assert app.focused is not tile
                assert fd.is_running and len(calls) == 1
            finally:
                release.set()

            await _wait_for_run(pilot, fd)
            assert calls == [("heiser_pratt_cycle", False)]
            assert results_card.border_title == "Simulation Telemetry"
            assert "Net Thrust" in str(content.render())
            assert notes[-1].startswith("Completed Heiser & Pratt Ramjet Cycle")
            assert not indicator.display
            assert not run_btn.disabled and str(run_btn.label) == "Run (r)"
            assert not pipeline_btn.disabled and str(pipeline_btn.label) == "Run Pipeline (x)"

    asyncio.run(_test())


def test_background_pipeline_reports_a_failed_stage_and_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing stage shows its error, and the next stage still runs."""
    import asyncio

    monkeypatch.chdir(tmp_path)

    def execute(
        descriptor: SolverDescriptor,
        vehicle: BaseVehicleConfig,
        params: dict[str, Any] | None = None,
        **_: Any,
    ) -> SolverRun:
        if descriptor.solver_id == "heiser_pratt_cycle":
            raise ValueError("Air mass flow is not set")
        return execute_solver(descriptor, vehicle, params, enable_logging=False)

    monkeypatch.setattr("Terminal.screens.flight_deck.execute_solver", execute)
    trajectory = REPAIRED_SOLVERS[0]

    async def _test() -> None:
        app = YaadoApp()
        notes: list[str] = []
        async with app.run_test(size=(110, 28)) as pilot:
            monkeypatch.setattr(app, "notify", lambda message, **_: notes.append(message))
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)
            content = fd.query_one("#flightdeck-results-content", Static)

            assert fd.start_run([PipelineStage(_ramjet_descriptor(), {})])
            await _wait_for_run(pilot, fd)
            assert fd.query_one("#flightdeck-results-card").border_title == "Run Failed"
            assert "Air mass flow is not set" in str(content.render())
            assert notes[-1] == "Execution error: Air mass flow is not set"

            fd.stage_solver(_ramjet_descriptor())
            fd.stage_solver(trajectory)
            fd.query_one(f"#tile-solver-{trajectory.solver_id}", SolverTile).focus()
            await pilot.pause(0.2)
            await pilot.press("x")
            await _wait_for_run(pilot, fd)
            assert "Execution error: Air mass flow is not set" in notes
            assert notes[-1].startswith(f"Completed {trajectory.name}")
            assert trajectory.name in str(content.render())

    asyncio.run(_test())


def test_cancel_key_stops_a_background_run_and_the_ui_recovers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Esc cancels a single run and k a pipeline; the run buttons come back each time."""
    import asyncio

    monkeypatch.chdir(tmp_path)
    calls: list[str] = []
    stopped = threading.Event()
    monkeypatch.setattr(
        "Terminal.screens.flight_deck.execute_solver", _cancellable_execute(calls, stopped)
    )
    trajectory = REPAIRED_SOLVERS[0]

    async def _test() -> None:
        app = YaadoApp()
        notes: list[str] = []
        async with app.run_test(size=(110, 28)) as pilot:
            monkeypatch.setattr(app, "notify", lambda message, **_: notes.append(message))
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            # On the app, so that switching tabs keeps the vehicle.
            app.set_active_vehicle(ALVRJ_TOML, BaseVehicleConfig.from_toml(ALVRJ_TOML))
            await pilot.pause(0.2)
            tile = fd.query_one("#tile-solver-heiser_pratt_cycle", SolverTile)
            tile.scroll_visible(animate=False)
            await pilot.pause(0.1)
            await pilot.click(tile)
            await pilot.pause(0.3)

            results_card = fd.query_one("#flightdeck-results-card")
            content = fd.query_one("#flightdeck-results-content", Static)
            indicator = fd.query_one("#flightdeck-run-indicator", LoadingIndicator)
            run_btn = fd.query_one("#solver-run-btn", Button)
            pipeline_btn = fd.query_one("#pipeline-run-btn", Button)

            def assert_recovered() -> None:
                assert not fd.is_running
                assert results_card.border_title == "Run Cancelled"
                assert "RUN CANCELLED" in str(content.render())
                assert not indicator.display
                assert not run_btn.disabled and str(run_btn.label) == "Run (r)"
                assert not pipeline_btn.disabled and str(pipeline_btn.label) == "Run Pipeline (x)"
                assert not app.check_action("cancel_run", ())

            try:
                assert not app.check_action("cancel_run", ())
                await pilot.click(run_btn)
                await pilot.pause(0.2)
                assert fd.is_running and calls == ["heiser_pratt_cycle"]
                assert app.check_action("cancel_run", ())
                assert "k Cancel" in str(results_card.border_subtitle)

                # Cancel is a Flight Deck key, and works with nothing focused.
                await pilot.press("h")
                assert not app.check_action("cancel_run", ())
                await pilot.press("escape")
                await pilot.pause(0.2)
                assert fd.is_running and not stopped.is_set()
                await pilot.press("f")
                await pilot.pause(0.2)
                assert app.focused is None
                await pilot.press("escape")
                await _wait_for_run(pilot, fd, timeout=5.0)
                assert stopped.is_set()
                assert_recovered()
                assert "was stopped and saved no FlightLogs run" in str(content.render())
                assert notes[-1] == "Cancelled Heiser & Pratt Ramjet Cycle"

                # Cancel a two-stage pipeline with k: the second stage never runs.
                stopped.clear()
                fd.stage_solver(_ramjet_descriptor())
                fd.stage_solver(trajectory)
                tile.focus()
                await pilot.pause(0.1)
                await pilot.press("x")
                await pilot.pause(0.2)
                assert fd.is_running and pipeline_btn.disabled
                await pilot.press("k")
                await _wait_for_run(pilot, fd, timeout=5.0)
                assert stopped.is_set()
                assert_recovered()
                assert "1 later pipeline stage did not run." in str(content.render())
                assert calls == ["heiser_pratt_cycle", "heiser_pratt_cycle"]
            finally:
                fd.cancel_run()
        assert not (tmp_path / "FlightLogs").exists()

    asyncio.run(_test())


def test_quitting_during_a_run_stops_the_solver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Closing the cockpit cancels the running solver, so the process can exit at once."""
    import asyncio

    monkeypatch.chdir(tmp_path)
    calls: list[str] = []
    stopped = threading.Event()
    monkeypatch.setattr(
        "Terminal.screens.flight_deck.execute_solver", _cancellable_execute(calls, stopped)
    )

    async def _test() -> None:
        app = YaadoApp()
        async with app.run_test(size=(110, 28)) as pilot:
            await pilot.press("f")
            await pilot.pause(0.2)
            fd = app.query_one(FlightDeckView)
            fd.set_active_vehicle(BaseVehicleConfig.from_toml(ALVRJ_TOML), ALVRJ_TOML)
            await pilot.pause(0.2)
            assert fd.start_run([PipelineStage(_ramjet_descriptor(), {})])
            await pilot.pause(0.2)
            assert calls == ["heiser_pratt_cycle"] and not stopped.is_set()
            await pilot.press("q")
        assert stopped.wait(2.0), "the solver was still running after the cockpit closed"

    asyncio.run(_test())


def test_a_missing_executable_links_to_its_installation_instructions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The form header shows a link in place of the installation URL."""
    import asyncio

    from textual.app import App, ComposeResult
    from textual.widgets import Static

    from Terminal.formatting import LINK_LABEL
    from YAADO_Core.modules.wind_tunnel.methods.xfoil import xfoil_runner

    monkeypatch.setattr(xfoil_runner, "xfoil_problem", lambda: xfoil_runner.MISSING_MESSAGE)
    vehicle = BaseVehicleConfig.from_toml(HARPOON_TOML)
    desc = next(d for d in REPAIRED_SOLVERS if d.solver_id == "xfoil_polar")

    class TestApp(App[None]):
        def compose(self) -> ComposeResult:
            yield FlightDeckView(active_vehicle=vehicle, id="flightdeck")

    async def _test() -> None:
        app = TestApp()
        async with app.run_test(size=(120, 36)) as pilot:
            fd = app.query_one("#flightdeck", FlightDeckView)
            is_ready, message = check_solver_compatibility(desc, vehicle)
            assert not is_ready and message.endswith(xfoil_runner.INSTALL_URL)
            fd._render_solver_inspector(desc, is_ready, message)
            form = fd.query_one("#flightdeck-params-form", SolverParamsForm)

            def header() -> str:
                found = form.query("#solver-form-header").results(Static)
                return next((str(widget.render()) for widget in found), "")

            await _wait_until(pilot, lambda: LINK_LABEL in header())
            assert "Installing XFOIL:" in header()
            assert "https://" not in header()

    asyncio.run(_test())
