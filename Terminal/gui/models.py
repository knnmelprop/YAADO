"""Data exchanged between the GUI server and the browser.

The frontend's TypeScript types are generated from these models, so a change here shows
up as a type error there after ``npm run types``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from YAADO_Core.ComponentStore import AnyComponent
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

FieldValue = bool | int | float | str | list[float] | None
FieldKind = Literal["number", "integer", "boolean", "text", "numbers", "choice", "list"]
ComponentStoreName = Literal[
    "bodies", "aero_surfaces", "propulsion", "equipment", "mass_properties"
]
FileKind = Literal["image", "table", "text", "surface", "other"]
RunState = Literal["running", "finished", "failed", "cancelled"]
StageState = Literal["waiting", "running", "finished", "failed", "cancelled", "skipped"]
VehicleTemplate = Literal["empty", "airplane"]


class ApiModel(BaseModel):
    """Base of every GUI message: immutable, and strict about unknown fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")


# ------------------------------------------------------------------------------- forms


class FieldOption(ApiModel):
    """One entry of a choice list."""

    value: str
    label: str


class FormField(ApiModel):
    """One input of a form, for a solver parameter or a component field.

    ``name`` is a dotted path when the value sits in a nested model (``mass.total_mass``).
    A ``list`` field holds records, whose inputs are ``items``.
    """

    name: str
    label: str
    symbol: str = ""
    unit: str = ""
    kind: FieldKind
    required: bool
    default: FieldValue = None
    description: str = ""
    minimum: float | None = None
    maximum: float | None = None
    exclusive_minimum: bool = False
    placeholder: str = ""
    options: list[FieldOption] | None = None
    preselect: bool = False
    items: list[FormField] | None = None


class HeadlineOutput(ApiModel):
    """A result the solver puts first."""

    name: str
    unit: str
    label: str


class SolverInfo(ApiModel):
    """A solver in the catalog, with the form that configures it."""

    id: str
    name: str
    discipline: str
    fidelity: int
    description: str
    required_components: str
    headline: list[HeadlineOutput]
    parameters: list[FormField]


class ComponentInfo(ApiModel):
    """A component type in the store, with its form and a ready-made example."""

    type: str
    label: str
    group: str
    description: str
    store: ComponentStoreName
    fields: list[FormField]
    example: AnyComponent


# ---------------------------------------------------------------------------- vehicles


class VehicleSummary(ApiModel):
    """A vehicle file in the Hangar. ``id`` is its path relative to the Hangar."""

    id: str
    name: str
    read_only: bool
    error: str | None = None


class SolverReadiness(ApiModel):
    """Whether a solver can run on a vehicle, and the choices its form offers for it."""

    solver_id: str
    ready: bool
    message: str
    options: dict[str, list[FieldOption]]


class ShapePart(ApiModel):
    """Triangles of one component. Vertices are flat x, y, z triples; x runs aft.

    ``position`` is the root leading edge of a wing or fin set, or the nose tip of a body
    beside the main one, measured from the nose [m].
    """

    name: str
    position: float | None = None
    vertices: list[float]
    triangles: list[int]


class VehicleShape(ApiModel):
    """Geometry of a vehicle in meters. ``problem`` says why there are no parts."""

    parts: list[ShapePart]
    length: float = 0.0
    radius: float = 0.0
    cg: float | None = None
    assumptions: list[str] = Field(default_factory=list)
    problem: str | None = None


class PartPreset(ApiModel):
    """A component sized to the vehicle at hand, to add under ``name``."""

    name: str
    label: str
    description: str
    store: ComponentStoreName
    component: AnyComponent


class VehicleDetail(ApiModel):
    """A loaded vehicle, its geometry, and what each solver makes of it.

    ``path`` is the full path of its file on this computer. ``presets`` are wings and tails
    sized to its body; there are none without a body.
    """

    id: str
    path: str
    read_only: bool
    config: BaseVehicleConfig
    shape: VehicleShape
    solvers: list[SolverReadiness]
    presets: list[PartPreset] = Field(default_factory=list)


class NewVehicle(ApiModel):
    """Request for a new vehicle: from a template, or a copy of an existing one."""

    name: str = Field(min_length=1)
    template: VehicleTemplate = "empty"
    copy_of: str | None = None


class VehicleName(ApiModel):
    """Request to rename a vehicle."""

    name: str = Field(min_length=1)


class ControlEffect(ApiModel):
    """Moments of a control variable per radian of its deflection, in stability axes."""

    name: str
    roll_moment: float
    pitch_moment: float
    yaw_moment: float


class Stability(ApiModel):
    """What AVL says about a vehicle while it is being built.

    Lengths are in meters, angles in degrees and derivatives per radian. ``static_margin`` is a
    share of the mean chord with a reference wing, and calibers without one. The chord places
    say how far a point is along the mean chord of the reference wing.
    """

    mach: float
    alpha: float
    reference_wing: str | None
    ref_area: float
    ref_length: float
    ref_span: float
    cg: float | None
    neutral_point: float
    static_margin: float | None
    cg_on_chord: float | None
    neutral_point_on_chord: float | None
    cl_alpha: float
    cm_alpha: float | None
    yaw_beta: float | None
    roll_beta: float
    alpha_trim: float | None
    cl: float
    cd_induced: float
    span_efficiency: float | None
    controls: list[ControlEffect]
    assumptions: list[str]


# -------------------------------------------------------------------------------- runs


class StageRequest(ApiModel):
    """One solver to run. Parameter values are the text of the form's inputs."""

    solver_id: str
    params: dict[str, str] = Field(default_factory=dict)


class RunRequest(ApiModel):
    """Solvers to run one after another on a vehicle."""

    vehicle_id: str
    stages: list[StageRequest] = Field(min_length=1)


class StageStatus(ApiModel):
    """Progress of one stage. Times are seconds since the epoch."""

    solver_id: str
    name: str
    state: StageState = "waiting"
    started_at: float | None = None
    finished_at: float | None = None
    error: str | None = None
    warnings: list[str] = Field(default_factory=list)
    log_id: str | None = None


class RunStatus(ApiModel):
    """The run in progress, or the last one. The WebSocket sends this on every change."""

    id: int
    vehicle_id: str
    vehicle: str
    state: RunState
    cancelling: bool = False
    stages: list[StageStatus]
    log: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------------- flight logs


class LogFile(ApiModel):
    """A file of a saved run. ``path`` is relative to the run folder."""

    path: str
    size: int
    kind: FileKind


class FlightLogSummary(ApiModel):
    """A saved run. ``id`` is its folder relative to FlightLogs, ``folder`` the full path."""

    id: str
    folder: str
    vehicle: str
    solver_id: str
    label: str
    time: str | None
    files: list[LogFile]


class FlightLogGroup(ApiModel):
    """The saved runs of one vehicle, newest first."""

    vehicle: str
    runs: list[FlightLogSummary]


class Metric(ApiModel):
    """A scalar result in SI units."""

    name: str
    label: str
    value: float | None
    unit: str
    headline: bool


class SeriesColumn(ApiModel):
    """One plotted quantity in SI units. Missing values are null."""

    name: str
    label: str
    unit: str
    values: list[float | None]


class SeriesMarker(ApiModel):
    """A named position along the swept variable, such as burnout or apogee."""

    label: str
    x: float


class Series(ApiModel):
    """Quantities that share rows.

    ``x`` names the column that was swept (time, Mach number, angle of attack). It is
    null for an outline such as an airfoil section, where no column only increases.
    ``flight`` tells that ``x`` is the mission time of a flight, which can be replayed.
    """

    name: str
    label: str
    source: str
    x: str | None
    columns: list[SeriesColumn]
    markers: list[SeriesMarker] = Field(default_factory=list)
    flight: bool = False


class RecordTable(ApiModel):
    """Rows that are read rather than plotted, such as one row per component.

    ``hidden_rows`` counts the rows of a long table that were left out.
    """

    name: str
    label: str
    columns: list[HeadlineOutput]
    rows: list[list[bool | float | str | None]]
    hidden_rows: int = 0


class NoteGroup(ApiModel):
    """Assumptions, notes and similar remarks a solver attached to its results."""

    label: str
    items: list[str]


class FlightLogDetail(ApiModel):
    """Everything the results view shows about a saved run."""

    summary: FlightLogSummary
    fidelity: int | None = None
    metrics: list[Metric] = Field(default_factory=list)
    series: list[Series] = Field(default_factory=list)
    records: list[RecordTable] = Field(default_factory=list)
    notes: list[NoteGroup] = Field(default_factory=list)
    problem: str | None = None


# ----------------------------------------------------------------------------- surfaces


class SurfaceField(ApiModel):
    """One value per vertex, such as the pressure coefficient."""

    name: str
    label: str
    values: list[float]


class SurfaceMesh(ApiModel):
    """A triangle mesh. Vertices are flat x, y, z triples; x runs aft from the nose.

    ``mirror_axis`` names the axis to reflect a half model about.
    """

    vertices: list[float]
    triangles: list[int]
    mirror_axis: Literal["x", "y", "z"] | None = None
    fields: list[SurfaceField] = Field(default_factory=list)


class Message(ApiModel):
    """Plain outcome of an action."""

    message: str
