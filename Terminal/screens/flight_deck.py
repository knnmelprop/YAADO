"""Flight Deck view (Tab 3) for solver execution, pipelines, sweeps, and log inspection.

Provides interfaces to configure verified physics solvers (see ``REPAIRED_SOLVERS``),
construct sequential computational pipelines, execute batch parameter sweeps,
and interactively review historical runs stored in FlightLogs.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from rich.markup import escape
from rich.text import Text
from textual import events, on, work
from textual.binding import Binding, BindingType
from textual.containers import (
    Container,
    Horizontal,
    ScrollableContainer,
    Vertical,
    VerticalScroll,
)
from textual.css.query import NoMatches
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, Collapsible, LoadingIndicator, OptionList, Static
from textual.widgets.option_list import Option

from Terminal.formatting import link_markup
from Terminal.solvers import (
    REPAIRED_SOLVERS,
    PipelineStage,
    SolverDescriptor,
    SolverRun,
    check_solver_compatibility,
    execute_solver,
)
from Terminal.widgets import (
    FlightLogsTree,
    SolverParamsForm,
    format_stage_param_specs,
    render_flightlog_preview,
)
from YAADO_Core.Foundation.analysis_base import BaseAnalysisResults, FidelityLevel
from YAADO_Core.Foundation.cancellation import CancelToken, RunCancelledError
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

if TYPE_CHECKING:
    from rich.console import RenderableType
    from textual.app import ComposeResult


FIDELITY_BADGES: dict[FidelityLevel, str] = {
    FidelityLevel.LEVEL_0: "[L0]",
    FidelityLevel.LEVEL_1: "[L1]",
    FidelityLevel.LEVEL_2: "[L2]",
    FidelityLevel.LEVEL_3: "[L3]",
}

# Solver errors shown to the user as a failed run; other exceptions propagate.
_RUN_ERRORS: tuple[type[Exception], ...] = (RuntimeError, ValueError, KeyError, OSError, TypeError)


@dataclass(frozen=True)
class StageOutcome:
    """Outcome of one solver stage run from the Flight Deck.

    Attributes:
        descriptor: Solver that ran.
        vehicle_name: Name of the vehicle it ran on.
        run: Solver outcome, or None if the solver failed or was cancelled.
        error: Why the solver failed, or None.
        cancelled: Whether the run was cancelled before it finished.
    """

    descriptor: SolverDescriptor
    vehicle_name: str
    run: SolverRun | None
    error: str | None = None
    cancelled: bool = False


def run_stage(
    vehicle: BaseVehicleConfig,
    stage: PipelineStage,
    enable_logging: bool = True,
    cancel_token: CancelToken | None = None,
) -> StageOutcome:
    """Execute one solver stage, turning the expected solver errors into an outcome.

    Args:
        vehicle: Vehicle configuration to analyze.
        stage: Solver and parameter overrides to run.
        enable_logging: Whether FlightLogger writes the run to disk.
        cancel_token: Lets another thread stop the solver.

    Returns:
        The solver outcome, the error message if the solver failed, or a cancelled
        outcome.
    """
    try:
        run = execute_solver(
            stage.descriptor,
            vehicle,
            stage.params,
            enable_logging=enable_logging,
            cancel_token=cancel_token,
        )
    except RunCancelledError:
        return StageOutcome(stage.descriptor, vehicle.name, None, cancelled=True)
    except _RUN_ERRORS as exc:
        return StageOutcome(stage.descriptor, vehicle.name, None, str(exc))
    return StageOutcome(stage.descriptor, vehicle.name, run)


class SolverTile(Widget, can_focus=True):
    """Interactive modular card representing a verified physics solver.

    Attributes:
        descriptor: Metadata descriptor for the solver.
        is_ready: Whether the active vehicle satisfies prerequisites.
        status_msg: Explanation message of vehicle compatibility.
        is_staged: Whether this solver is currently staged in the pipeline.
    """

    ALLOW_SELECT: ClassVar[bool] = False

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("a,enter", "add_to_pipeline", "Add to Pipeline", show=True),
        Binding("r", "run_solver", "Run Solver", show=True),
    ]

    class SolverHighlighted(Message):
        """Dispatched when a solver tile gains focus (updates inspector)."""

        def __init__(
            self, descriptor: SolverDescriptor, is_ready: bool, message: str
        ) -> None:
            super().__init__()
            self.descriptor = descriptor
            self.is_ready = is_ready
            self.message = message

    class SolverSelected(Message):
        """Dispatched when a solver is confirmed for addition via double-click, 'a', or Enter."""

        def __init__(
            self, descriptor: SolverDescriptor, is_ready: bool, message: str
        ) -> None:
            super().__init__()
            self.descriptor = descriptor
            self.is_ready = is_ready
            self.message = message

    class SolverRunRequested(Message):
        """Dispatched when 'r' is pressed to quick-run the solver."""

        def __init__(
            self, descriptor: SolverDescriptor, is_ready: bool, message: str
        ) -> None:
            super().__init__()
            self.descriptor = descriptor
            self.is_ready = is_ready
            self.message = message

    def __init__(
        self,
        descriptor: SolverDescriptor,
        is_ready: bool = False,
        status_msg: str = "",
        is_staged: bool = False,
        **kwargs: Any,
    ) -> None:
        """Initialize the solver tile.

        Args:
            descriptor: Solver metadata descriptor.
            is_ready: Compatibility status flag.
            status_msg: Detailed status or prerequisite message.
            is_staged: Whether solver is currently in pipeline.
            **kwargs: Standard Textual widget keyword arguments.
        """
        super().__init__(**kwargs)
        self.descriptor = descriptor
        self.is_ready = is_ready
        self.status_msg = status_msg
        self.is_staged = is_staged
        if is_staged:
            self.add_class("-staged")

    def update_status(
        self,
        vehicle: BaseVehicleConfig | None,
        staged_ids: Sequence[str] = (),
    ) -> None:
        """Update solver compatibility and staged status against active vehicle.

        Args:
            vehicle: Currently active vehicle configuration.
            staged_ids: Sequence of solver_ids staged in the pipeline.
        """
        self.is_ready, self.status_msg = check_solver_compatibility(
            self.descriptor, vehicle
        )
        self.is_staged = self.descriptor.solver_id in staged_ids
        self.set_class(self.is_staged, "-staged")
        self.refresh()

    def render(self) -> Text:
        """Render two-line aerospace card with fidelity, name, status, and staged badge."""
        fid_badge = FIDELITY_BADGES.get(self.descriptor.fidelity, "[L0]")
        if self.descriptor.fidelity == FidelityLevel.LEVEL_0:
            fid_markup = f"[bold #0284c7]{fid_badge}[/bold #0284c7]"
        elif self.descriptor.fidelity == FidelityLevel.LEVEL_1:
            fid_markup = f"[bold #10b981]{fid_badge}[/bold #10b981]"
        elif self.descriptor.fidelity == FidelityLevel.LEVEL_2:
            fid_markup = f"[bold #f59e0b]{fid_badge}[/bold #f59e0b]"
        else:
            fid_markup = f"[bold #ef4444]{fid_badge}[/bold #ef4444]"

        if self.is_ready:
            status_markup = "[bold #10b981][READY][/bold #10b981]"
            name_markup = f"[bold]{escape(self.descriptor.name)}[/bold]"
        else:
            status_markup = "[bold #f59e0b][INAPPLICABLE][/bold #f59e0b]"
            name_markup = f"[dim]{escape(self.descriptor.name)}[/dim]"

        staged_markup = "  [bold #38bdf8][STAGED][/bold #38bdf8]" if self.is_staged else ""
        return Text.from_markup(f"{fid_markup}  {name_markup}\n{status_markup}{staged_markup}")

    def action_add_to_pipeline(self) -> None:
        """Add this solver to the execution pipeline."""
        self.post_message(
            self.SolverSelected(self.descriptor, self.is_ready, self.status_msg)
        )

    def action_run_solver(self) -> None:
        """Run this solver immediately."""
        self.post_message(
            self.SolverRunRequested(self.descriptor, self.is_ready, self.status_msg)
        )

    def on_focus(self) -> None:
        """Update inspector when tile gains focus."""
        self.post_message(
            self.SolverHighlighted(self.descriptor, self.is_ready, self.status_msg)
        )

    def on_click(self, event: events.Click) -> None:
        """Handle mouse clicks: single click focuses, double click adds to pipeline."""
        event.prevent_default()
        event.stop()
        if event.chain == 2:
            self.action_add_to_pipeline()
        else:
            self.focus()
            self.post_message(
                self.SolverHighlighted(self.descriptor, self.is_ready, self.status_msg)
            )


class SolversStoreView(VerticalScroll):
    """Scrollable container housing collapsible discipline categories and modular solver tiles."""

    ALLOW_SELECT: ClassVar[bool] = False

    DISCIPLINES: ClassVar[tuple[str, ...]] = (
        "FLIGHT DYNAMICS",
        "PROPULSION",
        "AIRFRAME",
        "AERODYNAMICS",
        "STABILITY & CONTROL",
        "STRUCTURES & MASS",
    )

    # Message aliases for backwards compatibility
    SolverHighlighted = SolverTile.SolverHighlighted
    SolverSelected = SolverTile.SolverSelected
    SolverRunRequested = SolverTile.SolverRunRequested

    def __init__(
        self,
        solvers: Sequence[SolverDescriptor] = REPAIRED_SOLVERS,
        vehicle: BaseVehicleConfig | None = None,
        staged_ids: Sequence[str] = (),
        **kwargs: Any,
    ) -> None:
        """Initialize the solvers store container.

        Args:
            solvers: Sequence of available verified solvers.
            vehicle: Currently active vehicle configuration.
            staged_ids: Sequence of solver_ids staged in the pipeline.
            **kwargs: Standard Textual widget keyword arguments.
        """
        super().__init__(**kwargs)
        self._solvers: list[SolverDescriptor] = list(solvers)
        self._vehicle: BaseVehicleConfig | None = vehicle
        self._staged_ids: list[str] = list(staged_ids)

    def compose(self) -> ComposeResult:
        """Render collapsible discipline categories with verified solver tiles."""
        disciplines_to_show: list[str] = []
        for disc in self.DISCIPLINES:
            if any(s.discipline == disc for s in self._solvers):
                disciplines_to_show.append(disc)
        for s in self._solvers:
            if s.discipline not in disciplines_to_show:
                disciplines_to_show.append(s.discipline)

        for disc_title in disciplines_to_show:
            solvers_in_disc = [s for s in self._solvers if s.discipline == disc_title]
            cat_id = f"solvers-cat-{disc_title.lower().replace(' ', '-').replace('&', 'and')}"
            with Collapsible(title=disc_title, collapsed=False, id=cat_id):
                for desc in solvers_in_disc:
                    is_ready, msg = check_solver_compatibility(desc, self._vehicle)
                    is_staged = desc.solver_id in self._staged_ids
                    yield SolverTile(
                        descriptor=desc,
                        is_ready=is_ready,
                        status_msg=msg,
                        is_staged=is_staged,
                        id=f"tile-solver-{desc.solver_id}",
                    )

    def update_all_tiles(
        self,
        vehicle: BaseVehicleConfig | None,
        staged_ids: Sequence[str] = (),
    ) -> None:
        """Update compatibility and staged statuses across all mounted solver tiles.

        Args:
            vehicle: Currently active vehicle configuration.
            staged_ids: Sequence of solver_ids staged in the pipeline.
        """
        self._vehicle = vehicle
        self._staged_ids = list(staged_ids)
        for tile in self.query(SolverTile):
            tile.update_status(vehicle, staged_ids)

    def populate(
        self,
        solvers: Sequence[SolverDescriptor],
        vehicle: BaseVehicleConfig | None,
        staged_solver_ids: Sequence[str] = (),
    ) -> None:
        """Populate or update store with solver descriptors.

        Args:
            solvers: Sequence of solver descriptors.
            vehicle: Vehicle configuration or None.
            staged_solver_ids: Sequence of solver IDs staged in pipeline.
        """
        self._solvers = list(solvers)
        self._vehicle = vehicle
        self._staged_ids = list(staged_solver_ids)
        self.update_all_tiles(vehicle, staged_solver_ids)

    def focus_first_solver(self) -> None:
        """Focus the first available solver tile."""
        tiles = self.query(SolverTile)
        if tiles:
            tiles.first().focus()

    def get_focused_tile(self) -> SolverTile | None:
        """Retrieve the currently focused solver tile, if any."""
        for tile in self.query(SolverTile):
            if tile.has_focus:
                return tile
        return None

    def get_focused_or_first_descriptor(self) -> SolverDescriptor | None:
        """Retrieve descriptor of focused tile, or first tile if none focused."""
        tile = self.get_focused_tile()
        if tile is not None:
            return tile.descriptor
        tiles = list(self.query(SolverTile))
        return tiles[0].descriptor if tiles else None

    def action_stage_selected(self) -> None:
        """Stage currently focused solver to pipeline."""
        tile = self.get_focused_tile()
        if tile is not None:
            tile.action_add_to_pipeline()

    def action_run_selected(self) -> None:
        """Run currently focused solver."""
        tile = self.get_focused_tile()
        if tile is not None:
            tile.action_run_solver()


class PipelineList(OptionList):
    """Interactive execution pipeline stage list."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("delete,backspace,d", "delete_stage", "Delete Stage", show=True),
    ]

    class StageRemoved(Message):
        """Dispatched when a pipeline stage is removed."""

        def __init__(self, index: int) -> None:
            super().__init__()
            self.index = index

    def action_delete_stage(self) -> None:
        """Delete highlighted stage from the pipeline."""
        if self.highlighted is not None:
            self.post_message(self.StageRemoved(self.highlighted))


class FlightDeckView(Container):
    """Execution dashboard and simulation run inspector.

    Attributes:
        logs_root: Path to the root directory storing simulation run artifacts.
        active_vehicle: Currently loaded BaseVehicleConfig instance.
        active_vehicle_path: Source file path for active_vehicle if saved to disk.
        pipeline: List of staged pipeline steps.
    """

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("c", "clear_pipeline", "Clear Pipeline", show=True),
        Binding("x", "run_pipeline", "Run Pipeline", show=True),
        Binding("b", "show_inspector", "Back to Inspector", show=True),
    ]

    class StageStarted(Message, bubble=False):
        """Posted by the run worker when a stage starts."""

        def __init__(
            self, descriptor: SolverDescriptor, vehicle_name: str, index: int, total: int
        ) -> None:
            super().__init__()
            self.descriptor = descriptor
            self.vehicle_name = vehicle_name
            self.index = index
            self.total = total

    class StageFinished(Message, bubble=False):
        """Posted by the run worker when a stage finishes or fails."""

        def __init__(self, outcome: StageOutcome) -> None:
            super().__init__()
            self.outcome = outcome

    class RunFinished(Message, bubble=False):
        """Posted by the run worker after its last stage, or after a cancel."""

        def __init__(
            self, cancelled: SolverDescriptor | None = None, skipped: int = 0
        ) -> None:
            """Report how the run ended.

            Args:
                cancelled: Stage that was stopped or never started because the run was
                    cancelled, or None if the run was not cancelled.
                skipped: Number of later stages that did not run.
            """
            super().__init__()
            self.cancelled = cancelled
            self.skipped = skipped

    def __init__(
        self,
        logs_root: Path = Path("FlightLogs"),
        selected_vehicle_name: str | None = None,
        active_vehicle: BaseVehicleConfig | None = None,
        active_vehicle_path: Path | None = None,
        **kwargs: Any,
    ) -> None:
        """Initialize the Flight Deck view.

        Args:
            logs_root: Path to the FlightLogs directory.
            selected_vehicle_name: Initial vehicle name selected for analysis.
            active_vehicle: Pre-loaded vehicle configuration.
            active_vehicle_path: Path to vehicle configuration file.
            **kwargs: Standard Textual container keyword arguments.
        """
        super().__init__(**kwargs)
        self.logs_root = logs_root
        self.selected_vehicle_name = selected_vehicle_name
        self.active_vehicle = active_vehicle
        self.active_vehicle_path = active_vehicle_path
        self.pipeline: list[PipelineStage] = []
        self._current_highlighted_descriptor: SolverDescriptor | None = (
            REPAIRED_SOLVERS[0] if REPAIRED_SOLVERS else None
        )
        self._active_params: dict[str, Any] = (
            dict(REPAIRED_SOLVERS[0].default_params) if REPAIRED_SOLVERS else {}
        )
        self._editing_stage_index: int | None = None
        self._selected_flightlog_path: Path | None = None
        self._running_name: str | None = None
        self._cancel_token: CancelToken | None = None

    @property
    def is_running(self) -> bool:
        """Whether a background solver or pipeline run is in progress."""
        return self._running_name is not None

    @property
    def can_cancel(self) -> bool:
        """Whether a run is in progress and has not been cancelled yet."""
        return self._cancel_token is not None and not self._cancel_token.cancelled

    def compose(self) -> ComposeResult:
        """Render the run setup pane, execution console drawer, and historical logs browser.

        Yields:
            Child widgets comprising the Flight Deck interface.
        """
        with Horizontal(id="flightdeck-layout"):
            # Left column: Available Solvers catalog
            solvers_card = Container(id="flightdeck-solvers-card", classes="cockpit-card")
            solvers_card.border_title = "Available Solvers"
            solvers_card.border_subtitle = "\\[a]/↵ Add  r Run"
            with solvers_card:
                yield SolversStoreView(id="solvers-store-view")
                with Horizontal(classes="flightdeck-btn-row"):
                    btn_stage = Button(
                        "+ Add (a)", id="solver-stage-btn", classes="flightdeck-action-btn"
                    )
                    btn_stage.can_focus = False
                    yield btn_stage
                    btn_run = Button(
                        "Run (r)", id="solver-run-btn", classes="flightdeck-action-btn -last"
                    )
                    btn_run.can_focus = False
                    yield btn_run

            # Middle column: Solver Inspector / Results & Analysis Pipeline
            with Vertical(id="flightdeck-middle-column", classes="cockpit-col"):
                results_card = Container(
                    id="flightdeck-results-card", classes="cockpit-card"
                )
                results_card.border_title = "Solver Inspector"
                results_card.border_subtitle = "\\[a]/↵ Add  r Run"
                with results_card:
                    yield SolverParamsForm(id="flightdeck-params-form")
                    with ScrollableContainer(id="flightdeck-results-scroll", classes="-hidden"):
                        yield Static("", id="flightdeck-results-content")
                        indicator = LoadingIndicator(id="flightdeck-run-indicator")
                        indicator.display = False
                        yield indicator

                pipeline_card = Container(
                    id="flightdeck-pipeline-card", classes="cockpit-card"
                )
                pipeline_card.border_title = "Analysis Pipeline"
                pipeline_card.border_subtitle = "↵ Add  c Clear  x Run"
                with pipeline_card:
                    yield PipelineList(id="flightdeck-pipeline-list")
                    with Horizontal(classes="flightdeck-btn-row"):
                        btn_clear = Button(
                            "Clear (c)", id="pipeline-clear-btn", classes="flightdeck-action-btn"
                        )
                        btn_clear.can_focus = False
                        yield btn_clear
                        btn_exec = Button(
                            "Run Pipeline (x)",
                            id="pipeline-run-btn",
                            classes="flightdeck-action-btn -last",
                        )
                        btn_exec.can_focus = False
                        yield btn_exec

            # Right column: Previous runs & historical logs
            runs_card = Container(id="flightdeck-runs-card", classes="cockpit-card")
            runs_card.border_title = "FlightLogs History"
            runs_card.border_subtitle = "↵ View  o  f  d"
            with runs_card:
                yield FlightLogsTree(id="flightdeck-runs-tree", logs_root=self.logs_root)

    def on_mount(self) -> None:
        """Initialize active vehicle and solvers list on startup."""
        from Terminal.app import YaadoApp

        if isinstance(self.app, YaadoApp) and self.app.active_vehicle is not None:
            self.set_active_vehicle(self.app.active_vehicle, self.app.active_vehicle_path)
        else:
            self.refresh_solvers_list()
            self._refresh_pipeline_ui()

    def focus_first_solver(self) -> None:
        """Focus the first available solver tile."""
        try:
            solvers_store = self.query_one("#solvers-store-view", SolversStoreView)
            solvers_store.focus_first_solver()
        except NoMatches:
            pass

    def set_active_vehicle(
        self,
        vehicle: BaseVehicleConfig | None,
        path: Path | None = None,
    ) -> None:
        """Update active vehicle reference and re-evaluate solver compatibility.

        Args:
            vehicle: Loaded vehicle configuration, or None.
            path: Source file path on disk, or None.
        """
        self.active_vehicle = vehicle
        self.active_vehicle_path = path
        if vehicle is not None:
            self.selected_vehicle_name = vehicle.name
        self.refresh_solvers_list()
        self._refresh_pipeline_ui()

    def refresh_solvers_list(self) -> None:
        """Re-render the available solvers list and update inspector."""
        try:
            solvers_store = self.query_one("#solvers-store-view", SolversStoreView)
            staged_ids = [s.descriptor.solver_id for s in self.pipeline]
            solvers_store.update_all_tiles(self.active_vehicle, staged_ids=staged_ids)
            if self._current_highlighted_descriptor is not None:
                is_ready, msg = check_solver_compatibility(
                    self._current_highlighted_descriptor, self.active_vehicle
                )
                self._render_solver_inspector(
                    self._current_highlighted_descriptor, is_ready, msg
                )
            elif REPAIRED_SOLVERS:
                first = REPAIRED_SOLVERS[0]
                self._current_highlighted_descriptor = first
                is_ready, msg = check_solver_compatibility(first, self.active_vehicle)
                self._render_solver_inspector(first, is_ready, msg)
        except NoMatches:
            pass

    def _render_solver_inspector(
        self, descriptor: SolverDescriptor, is_ready: bool, message: str
    ) -> None:
        """Render solver specifications and parameter form into the results card.

        Args:
            descriptor: Solver metadata descriptor.
            is_ready: Whether vehicle satisfies prerequisites.
            message: Status explanation message.
        """
        try:
            results_card = self.query_one("#flightdeck-results-card", Container)
            results_card.border_title = "Solver Inspector"
            results_card.border_subtitle = "\\[a]/↵ Add  r Run"

            form = self.query_one("#flightdeck-params-form", SolverParamsForm)
            scroll = self.query_one("#flightdeck-results-scroll", ScrollableContainer)
            form.remove_class("-hidden")
            scroll.add_class("-hidden")

            self._editing_stage_index = None
            params = (
                self._active_params
                if self._current_highlighted_descriptor == descriptor
                else dict(descriptor.default_params)
            )
            form.load_solver(
                descriptor=descriptor,
                params=params,
                stage_index=None,
                is_ready=is_ready,
                compatibility_msg=message,
                vehicle=self.active_vehicle,
            )
        except NoMatches:
            pass

    def _render_stage_params(self, stage_idx: int, stage: PipelineStage) -> None:
        """Render and tune parameters for a staged pipeline solver.

        Args:
            stage_idx: 1-based index of stage in pipeline.
            stage: PipelineStage instance to inspect and tune.
        """
        try:
            results_card = self.query_one("#flightdeck-results-card", Container)
            results_card.border_title = f"Pipeline Stage {stage_idx}"
            results_card.border_subtitle = "r Run Stage  d Delete Stage  b Inspector"

            form = self.query_one("#flightdeck-params-form", SolverParamsForm)
            scroll = self.query_one("#flightdeck-results-scroll", ScrollableContainer)
            form.remove_class("-hidden")
            scroll.add_class("-hidden")

            self._editing_stage_index = stage_idx
            is_ready, msg = check_solver_compatibility(stage.descriptor, self.active_vehicle)

            form.load_solver(
                descriptor=stage.descriptor,
                params=stage.params,
                stage_index=stage_idx,
                is_ready=is_ready,
                compatibility_msg=msg,
                vehicle=self.active_vehicle,
            )
        except NoMatches:
            pass

    def _show_results_page(
        self,
        title: str,
        subtitle: str,
        body: RenderableType,
        *,
        wide_table: bool = False,
        running: bool = False,
    ) -> None:
        """Replace the parameter form in the results card with a page of text.

        Args:
            title: Card border title.
            subtitle: Card border subtitle, usually the key hints.
            body: Content to show.
            wide_table: Whether the content is a table wider than the card.
            running: Whether to show the run-in-progress indicator below the content.
        """
        try:
            results_card = self.query_one("#flightdeck-results-card", Container)
            results_card.border_title = title
            results_card.border_subtitle = subtitle
            self.query_one("#flightdeck-params-form", SolverParamsForm).add_class("-hidden")
            self.query_one("#flightdeck-results-scroll", ScrollableContainer).remove_class("-hidden")
            self.query_one("#flightdeck-run-indicator", LoadingIndicator).display = running
            content = self.query_one("#flightdeck-results-content", Static)
            content.set_class(wide_table, "-wide-table")
            content.update(body)
            self._scroll_results_to_top()
        except NoMatches:
            pass

    def _render_run_progress(
        self, descriptor: SolverDescriptor, vehicle_name: str, index: int, total: int
    ) -> None:
        """Show that a solver is running in the results card.

        Args:
            descriptor: Solver that is running.
            vehicle_name: Vehicle it runs on.
            index: 1-based number of the stage in the run.
            total: Number of stages in the run.
        """
        lines = [
            "[bold #f59e0b]RUNNING[/bold #f59e0b]",
            f"[bold]{escape(descriptor.name)}[/bold]  •  Vehicle: {escape(vehicle_name)}",
        ]
        if total > 1:
            lines.append(f"Pipeline stage {index} of {total}")
        lines += [
            "",
            (
                "[dim]The results show here when the solver finishes. "
                "You can keep using the cockpit meanwhile.[/dim]"
            ),
            "[dim]Press [bold]k[/bold] or [bold]Esc[/bold] to cancel the run.[/dim]",
        ]
        hints = "k Cancel  b Inspector"
        subtitle = f"Stage {index}/{total}  {hints}" if total > 1 else hints
        self._show_results_page(
            f"Running {descriptor.name}", subtitle, "\n".join(lines), running=True
        )

    def _render_run_cancelled(self, descriptor: SolverDescriptor, skipped: int) -> None:
        """Show that the user cancelled a run.

        Args:
            descriptor: Solver that was stopped, or that had not started yet.
            skipped: Number of later pipeline stages that did not run.
        """
        lines = [
            "[bold #f59e0b]RUN CANCELLED[/bold #f59e0b]",
            f"[bold]{escape(descriptor.name)}[/bold] was stopped and saved no FlightLogs run.",
        ]
        if skipped:
            stages = "stage" if skipped == 1 else "stages"
            lines.append(f"{skipped} later pipeline {stages} did not run.")
        lines += ["", "[dim]Press [bold]b[/bold] to return to solver inspector[/dim]"]
        self._show_results_page("Run Cancelled", "b Inspector", "\n".join(lines))

    def _render_run_failure(self, descriptor: SolverDescriptor, error: str) -> None:
        """Show why a solver run failed in the results card.

        Args:
            descriptor: Solver that failed.
            error: Error message raised by the solver.
        """
        lines = [
            "[bold #ef4444]RUN FAILED[/bold #ef4444]",
            f"[bold]{escape(descriptor.name)}[/bold]",
            "",
            link_markup(error),
            "",
            "[dim]Press [bold]b[/bold] to return to solver inspector[/dim]",
        ]
        self._show_results_page("Run Failed", "b Inspector", "\n".join(lines))

    def _render_run_results(
        self,
        descriptor: SolverDescriptor,
        results: Any,
        run_dir: Path | None = None,
        warnings: Sequence[str] = (),
        vehicle_name: str | None = None,
    ) -> None:
        """Render execution telemetry metrics into results card.

        Args:
            descriptor: Executed solver descriptor.
            results: Strongly typed results object returned by the solver.
            run_dir: Directory where run artifacts were saved, if any.
            warnings: Conditions that limit how far the user can trust the results.
            vehicle_name: Vehicle the solver ran on. Defaults to the active vehicle.
        """
        if vehicle_name is None:
            vehicle_name = self.active_vehicle.name if self.active_vehicle else "Unknown"
        lines: list[str] = [
            "[bold #10b981]SIMULATION EXECUTION COMPLETE[/bold #10b981]",
            f"[bold]{escape(descriptor.name)}[/bold]  •  Vehicle: {escape(vehicle_name)}",
            "",
            "[bold cyan]Headline Metrics:[/bold cyan]",
        ]

        for f_name, f_unit, f_label in descriptor.headline_outputs:
            if hasattr(results, f_name):
                val = getattr(results, f_name)
                if isinstance(val, (int, float)):
                    val_str = self._format_number(val, f_unit)
                    extra_str = ""
                    if f_unit == "m" and abs(val) >= 1000:
                        extra_str = f" ({val / 1000:.2f} km)"
                    elif f_unit == "Pa" and abs(val) >= 1000:
                        extra_str = f" ({val / 1000:.2f} kPa)"
                    elif f_unit == "N" and abs(val) >= 1000:
                        extra_str = f" ({val / 1000:.2f} kN)"
                    unit_str = f" {f_unit}" if f_unit and f_unit != "-" else ""
                    lines.append(f"  • [bold]{f_label}:[/bold] {val_str}{unit_str}{extra_str}")
                elif val is None:
                    lines.append(f"  • [bold]{f_label}:[/bold] n/a")
                else:
                    lines.append(f"  • [bold]{f_label}:[/bold] {val}")

        for warning in warnings:
            lines.append("")
            lines.append(f"[bold #f59e0b]WARNING:[/bold #f59e0b] {escape(warning)}")

        if run_dir is not None:
            lines.append("")
            lines.append("[bold cyan]Artifacts Saved:[/bold cyan]")
            lines.append(f"  [dim]{escape(str(run_dir.parent))}/[/dim]")
            lines.append(f"  [dim]{escape(run_dir.name)}[/dim]")

        lines.append("")
        lines.append(
            "[dim]Press [bold]b[/bold] to return to solver inspector • Press [bold]r[/bold] to re-run[/dim]"
        )
        self._show_results_page(
            "Simulation Telemetry", "b Inspector  r Re-run", "\n".join(lines)
        )

    def _render_historical_log(self, path: Path) -> None:
        """Format historical simulation run telemetry or artifact into results card.

        Args:
            path: Path to historical run directory or specific artifact file.
        """
        title = f"File: {path.name}" if path.is_file() else f"Historical: {path.name}"
        is_csv = path.is_file() and path.suffix.lower() == ".csv"
        self._show_results_page(
            title,
            "o Open  f Folder  b Inspector",
            render_flightlog_preview(path),
            wide_table=is_csv,
        )

    def _scroll_results_to_top(self) -> None:
        """Scroll the results container back to the top and left."""
        try:
            scroll = self.query_one("#flightdeck-results-scroll", ScrollableContainer)
            scroll.scroll_to(x=0, y=0, animate=False)
        except NoMatches:
            pass
        try:
            form = self.query_one("#flightdeck-params-form", SolverParamsForm)
            form.scroll_home(animate=False)
        except NoMatches:
            pass

    @staticmethod
    def _format_number(val: Any, unit: str = "") -> str:
        """Format numerical value with appropriate precision and scaling."""
        if not isinstance(val, (int, float)) or isinstance(val, bool):
            return str(val)
        if isinstance(val, int):
            return f"{val:,}"
        num = float(val)
        if num == 0.0:
            return "0"
        if abs(num) < 0.001 or abs(num) >= 1e7:
            return f"{num:.3e}"
        if abs(num) >= 1000:
            return f"{num:,.0f}"
        if abs(num) >= 100:
            return f"{num:.1f}"
        if abs(num) < 0.1:
            return f"{num:.4f}".rstrip("0").rstrip(".")
        return f"{num:.3f}".rstrip("0").rstrip(".")

    def _stage_label(self, stage_idx: int, stage: PipelineStage) -> str:
        """Build a pipeline row, with the status ahead of parameters that may be truncated.

        Args:
            stage_idx: 1-based index of stage in pipeline.
            stage: PipelineStage instance to label.

        Returns:
            Rich markup label for the option list.
        """
        is_ready, _ = check_solver_compatibility(stage.descriptor, self.active_vehicle)
        status_tag = (
            "[bold #10b981][READY][/bold #10b981]"
            if is_ready
            else "[bold #f59e0b][INAPPLICABLE][/bold #f59e0b]"
        )
        param_specs = format_stage_param_specs(stage)
        param_badge = f"  [dim]{param_specs}[/dim]" if param_specs else ""
        return f"Stage {stage_idx}: [bold]{escape(stage.descriptor.name)}[/bold]  {status_tag}{param_badge}"

    def _refresh_pipeline_ui(self) -> None:
        """Update the pipeline option list."""
        try:
            pipeline_list = self.query_one("#flightdeck-pipeline-list", PipelineList)
            pipeline_list.clear_options()
            if not self.pipeline:
                pipeline_list.add_option(
                    Option(
                        "[dim]Empty. Select a solver, press a to stage.[/dim]",
                        id="empty",
                        disabled=True,
                    )
                )
                return

            for idx, stage in enumerate(self.pipeline, start=1):
                pipeline_list.add_option(
                    Option(prompt=self._stage_label(idx, stage), id=f"stage_{idx}")
                )
        except NoMatches:
            pass

    def _notify(self, message: str, severity: str = "information") -> None:
        """Display notification message if active application context is available."""
        try:
            self.notify(message, severity=severity)  # type: ignore[arg-type]
        except (LookupError, RuntimeError, AttributeError):
            pass

    def stage_solver(
        self,
        descriptor: SolverDescriptor,
        params: dict[str, Any] | None = None,
    ) -> None:
        """Stage a solver into the sequential pipeline.

        Args:
            descriptor: Metadata descriptor for the solver to add.
            params: Optional tuned parameters. Defaults to active parameters if matching or default_params.
        """
        if params is None:
            if self._current_highlighted_descriptor == descriptor and self._active_params:
                staged_params = dict(self._active_params)
            else:
                staged_params = dict(descriptor.default_params)
        else:
            staged_params = dict(params)

        stage = PipelineStage(descriptor=descriptor, params=staged_params)
        self.pipeline.append(stage)
        self._refresh_pipeline_ui()
        self.refresh_solvers_list()
        self._notify(
            f"Staged {descriptor.name} (Stage {len(self.pipeline)})",
            severity="information",
        )

    def _can_run(self, descriptor: SolverDescriptor) -> bool:
        """Check that the active vehicle can run a solver, and tell the user if not."""
        if self.active_vehicle is None:
            self._notify(
                "No vehicle loaded. Please load a vehicle in Hangar.", severity="error"
            )
            return False
        is_ready, msg = check_solver_compatibility(descriptor, self.active_vehicle)
        if not is_ready:
            self._notify(f"Cannot run {descriptor.name}: {msg}", severity="error")
        return is_ready

    def _resolve_params(
        self, descriptor: SolverDescriptor, params: dict[str, Any] | None
    ) -> dict[str, Any]:
        """Use the inspector's tuned parameters when none are given for its solver."""
        if params is None and self._current_highlighted_descriptor == descriptor:
            params = self._active_params
        return dict(params or {})

    def run_solver(
        self,
        descriptor: SolverDescriptor,
        enable_logging: bool = True,
        params: dict[str, Any] | None = None,
    ) -> BaseAnalysisResults | None:
        """Run a single solver on the active vehicle and wait for it to finish.

        This blocks the UI for as long as the solver runs. The cockpit's keys and
        buttons use :meth:`start_run` instead.

        Args:
            descriptor: Solver to execute.
            enable_logging: Whether FlightLogger creates disk artifacts. Defaults to True.
            params: Optional solver parameter overrides.

        Returns:
            The analysis results if successful, or None on failure.
        """
        if not self._can_run(descriptor) or self.active_vehicle is None:
            return None
        stage = PipelineStage(descriptor, self._resolve_params(descriptor, params))
        outcome = run_stage(self.active_vehicle, stage, enable_logging)
        self._show_outcome(outcome)
        return outcome.run.results if outcome.run is not None else None

    def start_run(self, stages: Sequence[PipelineStage]) -> bool:
        """Run solver stages one after another in a worker thread.

        The UI stays responsive while the solvers run. Each stage's results are shown
        when it finishes. Stages the active vehicle cannot run are skipped.

        Args:
            stages: Solvers and parameter overrides to run, in order.

        Returns:
            True if the run started, False if another run is in progress or no stage
            can run.
        """
        if self._running_name is not None:
            self._notify(
                f"{self._running_name} is still running. Wait for it, or press k to cancel it.",
                severity="warning",
            )
            return False
        runnable = [
            PipelineStage(stage.descriptor, dict(stage.params))
            for stage in stages
            if self._can_run(stage.descriptor)
        ]
        if not runnable or self.active_vehicle is None:
            return False

        # The worker thread draws the run's figures, where a GUI backend such as
        # TkAgg crashes the process.
        import matplotlib

        matplotlib.use("Agg")

        self._running_name = runnable[0].descriptor.name
        self._cancel_token = CancelToken()
        self._set_run_controls(running=True)
        # A copy, so that edits in the Hangar cannot change the vehicle mid-run.
        self._run_stages(
            self.active_vehicle.model_copy(deep=True), runnable, self._cancel_token
        )
        return True

    @work(thread=True, group="flight_deck_run")
    def _run_stages(
        self,
        vehicle: BaseVehicleConfig,
        stages: Sequence[PipelineStage],
        cancel_token: CancelToken,
    ) -> None:
        """Execute stages in a worker thread and post each outcome to the UI thread."""
        finished = self.RunFinished()
        try:
            for index, stage in enumerate(stages, start=1):
                if cancel_token.cancelled:
                    finished = self.RunFinished(stage.descriptor, len(stages) - index)
                    return
                self.post_message(
                    self.StageStarted(stage.descriptor, vehicle.name, index, len(stages))
                )
                outcome = run_stage(vehicle, stage, cancel_token=cancel_token)
                self.post_message(self.StageFinished(outcome))
                if outcome.cancelled:
                    finished = self.RunFinished(stage.descriptor, len(stages) - index)
                    return
        finally:
            self.post_message(finished)

    def cancel_run(self) -> bool:
        """Stop the run in progress: kill the running solver and skip later stages.

        Returns:
            True if a run was in progress and is now being cancelled.
        """
        if self._cancel_token is None or not self.can_cancel:
            return False
        self._cancel_token.cancel()
        return True

    def action_cancel_run(self) -> None:
        """Cancel the run in progress and say so until the worker stops.

        The app binds k and Esc to this, so that they work wherever the focus is.
        """
        name = self._running_name
        if name is None or not self.cancel_run():
            return
        self._show_results_page(
            f"Cancelling {name}",
            "b Inspector",
            f"[bold #f59e0b]CANCELLING[/bold #f59e0b]\n[bold]{escape(name)}[/bold]",
            running=True,
        )

    def on_unmount(self) -> None:
        """Stop a running solver when the cockpit closes, so the process can exit."""
        self.cancel_run()

    def _set_run_controls(self, running: bool) -> None:
        """Disable the run buttons and mark them busy while a run is in progress."""
        labels = {"#solver-run-btn": "Run (r)", "#pipeline-run-btn": "Run Pipeline (x)"}
        for selector, label in labels.items():
            try:
                button = self.query_one(selector, Button)
            except NoMatches:
                continue
            button.label = "Running…" if running else label
            button.disabled = running
            button.set_class(running, "-running")
        self.refresh_bindings()

    def _show_outcome(self, outcome: StageOutcome) -> None:
        """Show a finished stage's results, or why it failed."""
        run = outcome.run
        if run is None:
            error = outcome.error or "unknown error"
            self._render_run_failure(outcome.descriptor, error)
            self._notify(f"Execution error: {link_markup(error)}", severity="error")
            return

        self._selected_flightlog_path = None
        self._render_run_results(
            outcome.descriptor, run.results, run.output_dir, run.warnings, outcome.vehicle_name
        )
        self._notify(
            self._completion_message(outcome.descriptor, run.results), severity="information"
        )
        try:
            self.query_one("#flightdeck-runs-tree", FlightLogsTree).populate()
        except NoMatches:
            pass

    @on(StageStarted)
    def _on_stage_started(self, event: StageStarted) -> None:
        """Show which solver the worker is running."""
        if self._cancel_token is not None and self._cancel_token.cancelled:
            return
        self._running_name = event.descriptor.name
        self._render_run_progress(event.descriptor, event.vehicle_name, event.index, event.total)

    @on(StageFinished)
    def _on_stage_finished(self, event: StageFinished) -> None:
        """Show a stage's results as soon as it finishes."""
        if not event.outcome.cancelled:
            self._show_outcome(event.outcome)

    @on(RunFinished)
    def _on_run_finished(self, event: RunFinished) -> None:
        """Accept new runs again, and say so if the run was cancelled."""
        self._running_name = None
        self._cancel_token = None
        self._set_run_controls(running=False)
        if event.cancelled is not None:
            self._render_run_cancelled(event.cancelled, event.skipped)
            self._notify(f"Cancelled {event.cancelled.name}", severity="warning")

    def _completion_message(
        self, descriptor: SolverDescriptor, results: BaseAnalysisResults
    ) -> str:
        """Build the run notification from the solver's first headline output.

        Args:
            descriptor: Executed solver descriptor.
            results: Results returned by the solver.

        Returns:
            Notification text naming the solver and its leading metric.
        """
        field_name, unit, label = descriptor.headline_outputs[0]
        value = self._format_number(getattr(results, field_name), unit)
        unit_str = f" {unit}" if unit != "-" else ""
        return f"Completed {descriptor.name} ({label}: {value}{unit_str})"

    def action_quick_run(self) -> None:
        """Run the focused solver or the staged pipeline step being edited in the background."""
        if self._editing_stage_index is not None and 1 <= self._editing_stage_index <= len(self.pipeline):
            self.start_run([self.pipeline[self._editing_stage_index - 1]])
            return

        try:
            store = self.query_one("#solvers-store-view", SolversStoreView)
            tile = store.get_focused_tile()
            if tile is not None:
                self.start_run([PipelineStage(tile.descriptor, self._active_params)])
            elif self._current_highlighted_descriptor is not None:
                self.start_run(
                    [PipelineStage(self._current_highlighted_descriptor, self._active_params)]
                )
            else:
                self._notify(
                    "No solver selected. Click a solver to select it.", severity="warning"
                )
        except NoMatches:
            if self._current_highlighted_descriptor is not None:
                self.start_run(
                    [PipelineStage(self._current_highlighted_descriptor, self._active_params)]
                )

    def action_stage_solver(self) -> None:
        """Stage the currently focused solver to the pipeline."""
        try:
            store = self.query_one("#solvers-store-view", SolversStoreView)
            tile = store.get_focused_tile()
            if tile is not None:
                self.stage_solver(tile.descriptor)
            else:
                self._notify(
                    "No solver selected. Click a solver to select it.", severity="warning"
                )
        except NoMatches:
            pass

    def action_clear_pipeline(self) -> None:
        """Clear all staged steps in the execution pipeline."""
        self.pipeline.clear()
        self._editing_stage_index = None
        self._refresh_pipeline_ui()
        self.refresh_solvers_list()
        self.action_show_inspector()
        self._notify("Pipeline cleared", severity="information")

    def action_run_pipeline(self) -> None:
        """Execute all stages in the pipeline sequentially in the background."""
        if not self.pipeline:
            self._notify("Pipeline is empty", severity="warning")
            return
        if self.active_vehicle is None:
            self._notify(
                "No vehicle loaded. Please load a vehicle in Hangar.", severity="error"
            )
            return
        self.start_run(self.pipeline)

    def action_show_inspector(self) -> None:
        """Switch results card back to inspector view for current highlighted solver."""
        self._selected_flightlog_path = None
        self._editing_stage_index = None
        if self._current_highlighted_descriptor is not None:
            is_ready, msg = check_solver_compatibility(
                self._current_highlighted_descriptor, self.active_vehicle
            )
            self._render_solver_inspector(
                self._current_highlighted_descriptor, is_ready, msg
            )

    @on(SolverTile.SolverHighlighted)
    def _on_solver_highlighted(
        self, event: SolverTile.SolverHighlighted
    ) -> None:
        """Handle solver highlighted in catalog list."""
        self._selected_flightlog_path = None
        if self._current_highlighted_descriptor != event.descriptor:
            self._current_highlighted_descriptor = event.descriptor
            self._active_params = dict(event.descriptor.default_params)
        self._editing_stage_index = None
        self._render_solver_inspector(event.descriptor, event.is_ready, event.message)

    @on(SolverTile.SolverSelected)
    def _on_solver_selected(
        self, event: SolverTile.SolverSelected
    ) -> None:
        """Handle solver confirmation (via double-click, 'a', or Enter) to stage in pipeline."""
        self.stage_solver(event.descriptor)

    @on(SolverTile.SolverRunRequested)
    def _on_solver_run_requested(
        self, event: SolverTile.SolverRunRequested
    ) -> None:
        """Handle 'r' key on solver catalog (runs solver)."""
        descriptor = event.descriptor
        self.start_run([PipelineStage(descriptor, self._resolve_params(descriptor, None))])

    @on(PipelineList.StageRemoved)
    def _on_stage_removed(self, event: PipelineList.StageRemoved) -> None:
        """Handle removal of a stage from the pipeline."""
        if 0 <= event.index < len(self.pipeline):
            removed = self.pipeline.pop(event.index)
            self._refresh_pipeline_ui()
            self.refresh_solvers_list()
            self._notify(f"Removed Stage {event.index + 1}: {removed.descriptor.name}")
            self.action_show_inspector()

    @on(SolverParamsForm.ParamChanged)
    def _on_param_changed(self, event: SolverParamsForm.ParamChanged) -> None:
        """Handle dynamic parameter adjustment from the form."""
        if not event.is_valid:
            return
        if event.stage_index is not None and 1 <= event.stage_index <= len(self.pipeline):
            stage = self.pipeline[event.stage_index - 1]
            stage.params[event.name] = event.value
            try:
                pipeline_list = self.query_one("#flightdeck-pipeline-list", PipelineList)
                pipeline_list.replace_option_prompt_at_index(
                    event.stage_index - 1, self._stage_label(event.stage_index, stage)
                )
            except NoMatches:
                pass
        elif (
            event.descriptor == self._current_highlighted_descriptor
            and event.name in self._active_params
        ):
            # A change queued by the previous solver's form must not leak its
            # parameters into the newly highlighted solver.
            self._active_params[event.name] = event.value

    @on(OptionList.OptionHighlighted, "#flightdeck-pipeline-list")
    def _on_pipeline_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        """Show parameter inspector for highlighted pipeline stage."""
        if event.option_index is not None and 0 <= event.option_index < len(self.pipeline):
            stage_idx = event.option_index + 1
            stage = self.pipeline[event.option_index]
            self._render_stage_params(stage_idx, stage)

    @on(OptionList.OptionSelected, "#flightdeck-pipeline-list")
    def _on_pipeline_option_selected(self, event: OptionList.OptionSelected) -> None:
        """Handle selection of pipeline stage."""
        if event.option_index is not None and 0 <= event.option_index < len(self.pipeline):
            stage_idx = event.option_index + 1
            stage = self.pipeline[event.option_index]
            self._render_stage_params(stage_idx, stage)

    @on(FlightLogsTree.FlightLogHighlighted)
    def _on_flightlog_highlighted(
        self, event: FlightLogsTree.FlightLogHighlighted
    ) -> None:
        """Handle hover/highlight over historical flight log or artifact file."""
        if event.path is not None:
            try:
                tree = self.query_one("#flightdeck-runs-tree", FlightLogsTree)
                if tree.cursor_node and tree.cursor_node.data == event.path:
                    self._selected_flightlog_path = event.path
            except NoMatches:
                pass
            self._render_historical_log(event.path)
        else:
            self._restore_flightdeck_preview()

    @on(FlightLogsTree.FlightLogSelected)
    def _on_flightlog_selected(
        self, event: FlightLogsTree.FlightLogSelected
    ) -> None:
        """Handle selection of historical flight log or artifact file."""
        if event.path is not None:
            self._selected_flightlog_path = event.path
            self._render_historical_log(event.path)

    def _restore_flightdeck_preview(self) -> None:
        """Restore preview of persistently selected flight log, or solver inspector."""
        if self._selected_flightlog_path is not None:
            self._render_historical_log(self._selected_flightlog_path)
        elif self._current_highlighted_descriptor is not None:
            is_ready, msg = check_solver_compatibility(
                self._current_highlighted_descriptor, self.active_vehicle
            )
            self._render_solver_inspector(
                self._current_highlighted_descriptor, is_ready, msg
            )

    @on(FlightLogsTree.FlightLogDeleted)
    def _on_flightlog_deleted(self, event: FlightLogsTree.FlightLogDeleted) -> None:
        """Handle run deletion by resetting inspection if active run was deleted."""
        if self._selected_flightlog_path is not None and (
            self._selected_flightlog_path == event.path
            or str(self._selected_flightlog_path).startswith(str(event.path))
        ):
            self._selected_flightlog_path = None
            self.action_show_inspector()

    @on(events.Leave, "#flightdeck-runs-card")
    def _on_runs_card_leave(self) -> None:
        """Restore persistent flightlog preview or inspector when mouse leaves runs card."""
        self._restore_flightdeck_preview()

    @on(Button.Pressed, "#solver-stage-btn")
    def _on_stage_btn_pressed(self) -> None:
        """Handle click on Stage button."""
        self.action_stage_solver()

    @on(Button.Pressed, "#solver-run-btn")
    def _on_run_btn_pressed(self) -> None:
        """Handle click on Run button."""
        self.action_quick_run()

    @on(Button.Pressed, "#pipeline-clear-btn")
    def _on_clear_btn_pressed(self) -> None:
        """Handle click on Clear button."""
        self.action_clear_pipeline()

    @on(Button.Pressed, "#pipeline-run-btn")
    def _on_pipeline_run_btn_pressed(self) -> None:
        """Handle click on Run Pipeline button."""
        self.action_run_pipeline()
