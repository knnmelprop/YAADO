"""Interactive parameter tuning form for physics solvers in Flight Deck.

Provides dynamic form controls (inputs, toggles, SI unit badges) allowing users to
tune solver operating conditions and see compact aerospace symbols update live in
the execution pipeline list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from rich.markup import escape
from textual import on, work
from textual.containers import Horizontal, VerticalScroll
from textual.css.query import NoMatches
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Input, Select, Static

from Terminal.formatting import link_markup
from Terminal.solvers import Choice, SolverParam

if TYPE_CHECKING:
    from textual.app import ComposeResult

    from Terminal.solvers import SolverDescriptor
    from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig


def _input_text(value: Any) -> str:
    """Render a parameter value as input text, with ``None`` as a blank input."""
    if value is None:
        return ""
    if isinstance(value, tuple):
        return ", ".join(f"{item:g}" for item in value)
    return str(value)


def _choice_options(param: SolverParam, vehicle: BaseVehicleConfig | None) -> tuple[Choice, ...]:
    """Entries a choice parameter offers for the vehicle; none without a vehicle."""
    if param.choices is None or vehicle is None:
        return ()
    return param.choices(vehicle)


def _resolve_choice(value: Any, options: tuple[Choice, ...], preselect: bool) -> str | None:
    """Keep a listed value. A preselected parameter falls back to the first entry; another
    keeps its own value, such as a file path set in bare mode, or stays blank."""
    values = [option.value for option in options]
    if value in values:
        return str(value)
    if preselect:
        return values[0] if values else None
    return None if value is None else str(value)


def _select_options(options: tuple[Choice, ...], choice: str | None) -> list[tuple[str, str]]:
    """(label, value) pairs of a Select, with an unlisted current value appended."""
    pairs = [(option.label, option.value) for option in options]
    if choice is not None and choice not in {option.value for option in options}:
        pairs.append((choice, choice))
    return pairs


@dataclass(frozen=True)
class _FormLoad:
    """A requested form population, see :meth:`SolverParamsForm.load_solver`."""

    descriptor: SolverDescriptor
    params: dict[str, Any]
    stage_index: int | None
    is_ready: bool
    compatibility_msg: str
    vehicle: BaseVehicleConfig | None


class SolverParamsForm(VerticalScroll):
    """Interactive form for tuning solver parameters and operating conditions."""

    class ParamChanged(Message):
        """Dispatched whenever a parameter value is changed and validated."""

        def __init__(
            self,
            form: SolverParamsForm,
            name: str,
            value: Any,
            is_valid: bool,
            stage_index: int | None = None,
        ) -> None:
            super().__init__()
            self.form = form
            # The solver the form showed when the value changed. The form can be
            # remounted for another solver before this message is handled.
            self.descriptor = form.descriptor
            self.name = name
            self.value = value
            self.is_valid = is_valid
            self.stage_index = stage_index

        @property
        def control(self) -> SolverParamsForm:
            return self.form

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.descriptor: SolverDescriptor | None = None
        self.current_params: dict[str, Any] = {}
        self.stage_index: int | None = None
        self._param_defs: dict[str, SolverParam] = {}
        self._is_populating: bool = False
        self._widgets_mounted: bool = False
        self._pending_load: _FormLoad | None = None
        self._is_loading: bool = False

    def compose(self) -> ComposeResult:
        """Compose initial placeholder."""
        yield Static(
            "[dim]Select a solver or pipeline stage to configure parameters.[/dim]",
            id="solver-form-placeholder",
        )

    def _build_header_text(
        self,
        descriptor: SolverDescriptor,
        stage_index: int | None,
        is_ready: bool,
        compatibility_msg: str,
        vehicle_name: str | None,
    ) -> str:
        fid_label = (
            descriptor.fidelity.name.replace("_", " ").title()
            if hasattr(descriptor.fidelity, "name")
            else "Level 0"
        )

        header_lines: list[str] = []
        if stage_index is not None:
            header_lines.append(
                f"[bold #38bdf8]PIPELINE STAGE {stage_index}: {descriptor.name.upper()}[/bold #38bdf8]  "
                f"[bold #0284c7][{fid_label}][/bold #0284c7]"
            )
            header_lines.append(
                "[dim]Tuned parameters update this pipeline stage in real time[/dim]"
            )
        else:
            header_lines.append(
                f"[bold #38bdf8]{descriptor.name.upper()}[/bold #38bdf8]  "
                f"[bold #0284c7][{fid_label}][/bold #0284c7]  "
                f"[dim]{descriptor.discipline}[/dim]"
            )

        if vehicle_name:
            status_tag = (
                f"[bold #10b981][READY][/bold #10b981]  [dim]{link_markup(compatibility_msg)}[/dim]"
                if is_ready
                else f"[bold #f59e0b][INAPPLICABLE][/bold #f59e0b]  [dim]{link_markup(compatibility_msg)}[/dim]"
            )
            header_lines.append(f"[bold]Active Vehicle:[/bold] {escape(vehicle_name)}  {status_tag}")
        else:
            header_lines.append(
                "[bold]Active Vehicle:[/bold] [dim]None loaded[/dim]  "
                "[bold #f59e0b][INAPPLICABLE][/bold #f59e0b]  "
                "[dim]Load a vehicle in Hangar to enable execution[/dim]"
            )

        header_lines.append("")
        header_lines.append("[bold cyan]Solver Parameters (Tune & Run):[/bold cyan]")
        return "\n".join(header_lines)

    def _build_footer_text(
        self,
        descriptor: SolverDescriptor,
        stage_index: int | None,
    ) -> str:
        output_lines: list[str] = [
            "[bold cyan]Description:[/bold cyan]",
            f"  {escape(descriptor.description)}",
            "",
            "[bold cyan]Requirements:[/bold cyan]",
            f"  {escape(descriptor.required_components_desc)}",
            "",
            "[bold cyan]Primary Outputs:[/bold cyan]",
        ]
        for _, f_unit, f_label in descriptor.headline_outputs:
            u_str = f" [{f_unit}]" if f_unit and f_unit != "-" else ""
            output_lines.append(f"  • {f_label}{u_str}")

        output_lines.append("")
        if stage_index is not None:
            output_lines.append(
                "[dim]Parameters update stage in real time • Press [bold]r[/bold] to run stage • Press [bold]b[/bold] to return to solver inspector[/dim]"
            )
        else:
            output_lines.append(
                "[dim]Press [bold]r[/bold] to run with current parameters • Press [bold]a[/bold] or [bold]↵ Enter[/bold] to stage into pipeline[/dim]"
            )
        return "\n".join(output_lines)

    def _update_in_place(
        self,
        descriptor: SolverDescriptor,
        stage_index: int | None,
        is_ready: bool,
        compatibility_msg: str,
        vehicle: BaseVehicleConfig | None,
    ) -> None:
        try:
            header = self.query_one("#solver-form-header", Static)
            header.update(
                self._build_header_text(
                    descriptor,
                    stage_index,
                    is_ready,
                    compatibility_msg,
                    vehicle.name if vehicle is not None else None,
                )
            )

            for param in descriptor.parameters:
                val = self.current_params.get(param.name, param.default)
                if param.choices is not None:
                    options = _choice_options(param, vehicle)
                    choice = self._fill_choice(param, val, options)
                    choice_select = self.query_one(f"#param-inp-{param.name}", Select)
                    choice_select.set_options(_select_options(options, choice))
                    choice_select.value = Select.NULL if choice is None else choice
                elif param.param_type is bool:
                    sel = self.query_one(f"#param-inp-{param.name}", Select)
                    if sel.value != str(val):
                        sel.value = str(val)
                else:
                    inp = self.query_one(f"#param-inp-{param.name}", Input)
                    if inp.value != _input_text(val):
                        inp.value = _input_text(val)
                err = self.query_one(f"#param-err-{param.name}", Static)
                err.update("")
                err.add_class("-hidden")

            footer = self.query_one("#solver-form-footer", Static)
            footer.update(self._build_footer_text(descriptor, stage_index))
        except NoMatches:
            pass

    def load_solver(
        self,
        descriptor: SolverDescriptor,
        params: dict[str, Any],
        stage_index: int | None = None,
        is_ready: bool = True,
        compatibility_msg: str = "",
        vehicle: BaseVehicleConfig | None = None,
    ) -> None:
        """Populate the form controls for a solver descriptor and its active parameters.

        Loads run one at a time and only the latest request is kept. Cancelling a load
        part-way through a remount would leave the form empty.

        Args:
            descriptor: Solver metadata descriptor.
            params: Dictionary of parameter values to prefill.
            stage_index: Optional 1-based index if editing a pipeline stage.
            is_ready: Whether active vehicle satisfies requirements.
            compatibility_msg: Compatibility or failure explanation.
            vehicle: Active vehicle, if loaded; it supplies the options of choice parameters.
        """
        self._pending_load = _FormLoad(
            descriptor, dict(params), stage_index, is_ready, compatibility_msg, vehicle
        )
        if not self._is_loading:
            self._is_loading = True
            self._drain_pending_loads()

    @work(group="solver_form")
    async def _drain_pending_loads(self) -> None:
        """Apply queued load requests until none remain."""
        try:
            while self._pending_load is not None:
                load = self._pending_load
                self._pending_load = None
                await self._apply_load(load)
        finally:
            self._is_loading = False

    async def _apply_load(self, load: _FormLoad) -> None:
        """Update the form in place, or remount it for a different solver."""
        descriptor = load.descriptor
        stage_index = load.stage_index
        is_ready = load.is_ready
        compatibility_msg = load.compatibility_msg
        vehicle = load.vehicle
        vehicle_name = vehicle.name if vehicle is not None else None

        self._is_populating = True
        self.stage_index = stage_index
        self.current_params = load.params

        if self.descriptor == descriptor and self._widgets_mounted:
            self._update_in_place(descriptor, stage_index, is_ready, compatibility_msg, vehicle)
            self._is_populating = False
            return

        self.descriptor = descriptor
        self._param_defs = {p.name: p for p in descriptor.parameters}

        await self.remove_children()

        widgets_to_mount: list[Widget] = [
            Static(
                self._build_header_text(
                    descriptor, stage_index, is_ready, compatibility_msg, vehicle_name
                ),
                id="solver-form-header",
                classes="solver-form-header",
            )
        ]

        # Mount parameter inputs
        for param in descriptor.parameters:
            val = self.current_params.get(param.name, param.default)
            label_text = f"{param.label} [{param.symbol}]:"

            input_widget: Input | Select[str]
            if param.choices is not None:
                options = _choice_options(param, vehicle)
                choice = self._fill_choice(param, val, options)
                input_widget = Select(
                    _select_options(options, choice),
                    prompt=param.placeholder or "none",
                    value=Select.NULL if choice is None else choice,
                    id=f"param-inp-{param.name}",
                    classes="form-select form-choice",
                )
            elif param.param_type is bool:
                input_widget = Select.from_values(
                    ["True", "False"],
                    value=str(val),
                    allow_blank=False,
                    id=f"param-inp-{param.name}",
                    classes="form-select",
                )
            else:
                input_widget = Input(
                    value=_input_text(val),
                    placeholder=param.placeholder,
                    id=f"param-inp-{param.name}",
                    classes="form-input form-input-wide" if param.param_type in (str, tuple) else "form-input",
                )

            unit_str = param.unit if param.unit != "bool" else ""

            row = Horizontal(
                Static(label_text, classes="form-label", markup=False),
                input_widget,
                Static(unit_str, classes="form-unit" if unit_str else "form-unit -empty", markup=False),
                classes="form-row",
            )
            widgets_to_mount.append(row)
            widgets_to_mount.append(
                Static(
                    param.description,
                    id=f"param-hint-{param.name}",
                    classes="form-hint",
                    markup=False,
                )
            )
            widgets_to_mount.append(
                Static("", id=f"param-err-{param.name}", classes="form-error -hidden")
            )

        widgets_to_mount.append(
            Static(
                self._build_footer_text(descriptor, stage_index),
                id="solver-form-footer",
                classes="solver-form-footer",
            )
        )

        await self.mount_all(widgets_to_mount)
        self._widgets_mounted = True
        self._is_populating = False
        self.scroll_home(animate=False)


    def _fill_choice(self, param: SolverParam, value: Any, options: tuple[Choice, ...]) -> str | None:
        """Resolve a choice parameter against the options and report a changed value."""
        choice = _resolve_choice(value, options, param.preselect)
        if choice != value:
            self.current_params[param.name] = choice
            self.post_message(
                self.ParamChanged(self, param.name, choice, is_valid=True, stage_index=self.stage_index)
            )
        return choice

    @on(Input.Changed)
    def _on_input_changed(self, event: Input.Changed) -> None:
        """Handle parameter input field changes with live validation."""
        if self._is_populating or not event.input.id or not event.input.id.startswith("param-inp-"):
            return
        param_name = event.input.id.removeprefix("param-inp-")
        param_def = self._param_defs.get(param_name)
        if param_def is None:
            return

        val_str = event.value.strip()
        error_widget = self.query_one(f"#param-err-{param_name}", Static)

        try:
            parsed_val = param_def.parse(val_str)
            event.input.remove_class("-invalid")
            error_widget.update("")
            error_widget.add_class("-hidden")
            self.current_params[param_name] = parsed_val
            self.post_message(
                self.ParamChanged(self, param_name, parsed_val, is_valid=True, stage_index=self.stage_index)
            )
        except ValueError as exc:
            event.input.add_class("-invalid")
            error_widget.update(f"  [red]• {exc}[/red]")
            error_widget.remove_class("-hidden")
            self.post_message(
                self.ParamChanged(self, param_name, val_str, is_valid=False, stage_index=self.stage_index)
            )

    @on(Select.Changed)
    def _on_select_changed(self, event: Select.Changed) -> None:
        """Handle boolean toggle and choice select changes."""
        if self._is_populating or not event.select.id or not event.select.id.startswith("param-inp-"):
            return
        param_name = event.select.id.removeprefix("param-inp-")
        param_def = self._param_defs.get(param_name)
        if param_def is None:
            return
        value: Any
        if param_def.param_type is bool:
            value = event.value == "True"
        else:
            value = None if event.value is Select.NULL else str(event.value)
        if self.current_params.get(param_name) == value:
            return
        self.current_params[param_name] = value
        self.post_message(
            self.ParamChanged(self, param_name, value, is_valid=True, stage_index=self.stage_index)
        )
