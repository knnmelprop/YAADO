"""FastAPI application of the browser GUI, and the function that serves it."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import socket
import sys
import webbrowser
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from Terminal.Assembly import starting_parts
from Terminal.gui.catalog import (
    SOLVERS_BY_ID,
    component_catalog,
    solver_catalog,
    solver_readiness,
)
from Terminal.gui.errors import FieldError, GuiError, NotFoundError
from Terminal.gui.flightlogs import FlightLogLibrary, read_table
from Terminal.gui.models import (
    ComponentInfo,
    FlightLogDetail,
    FlightLogGroup,
    Message,
    NewVehicle,
    PartPreset,
    RecordTable,
    RunRequest,
    RunStatus,
    SolverInfo,
    Stability,
    SurfaceMesh,
    VehicleDetail,
    VehicleName,
    VehicleSummary,
)
from Terminal.gui.runs import RunManager
from Terminal.gui.security import LocalAccessMiddleware, cookie_name
from Terminal.gui.shapes import vehicle_shape
from Terminal.gui.stability import StabilityDesk, export_avl
from Terminal.gui.surfaces import read_surface
from Terminal.gui.vehicles import VehicleLibrary
from Terminal.solvers import PipelineStage, SolverParam
from Terminal.system_utils import open_folder_in_system, open_path_in_system
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

#: The frontend as ``npm run build`` writes it. It is committed, so users need no Node.js.
BUNDLE = Path(__file__).parent / "static"
#: Media types of the built page. The system's own list can be wrong, above all on Windows.
_ASSET_TYPES = {
    ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".woff2": "font/woff2",
}
DEFAULT_PORT = 8765
#: Seconds between two looks at the run while a page watches it.
POLL_INTERVAL = 0.2

#: File endings shown in the browser. Anything else is offered as a download.
_INLINE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml",
    ".json": "text/plain", ".log": "text/plain", ".txt": "text/plain", ".csv": "text/plain",
    ".cfg": "text/plain", ".vspscript": "text/plain",
}
#: File endings handed to the system's program for them. A run folder may come from someone
#: else, and some systems would start a script or a program instead of showing it.
_OPENABLE = {
    *_INLINE_TYPES, ".avl", ".dat", ".mass", ".pdf", ".step", ".stl", ".stp", ".su2", ".vsp3",
    ".vtu", ".xlsx",
}


@dataclass(frozen=True)
class GuiSettings:
    """Where the server listens and which folders it works on.

    Attributes:
        workspace: Folder that holds ``Hangar/`` and ``FlightLogs/``. Solvers write
            relative to the working directory, so it must be the working directory.
        port: Port on 127.0.0.1.
        token: Secret that every request must carry.
    """

    workspace: Path
    port: int = DEFAULT_PORT
    token: str = field(default_factory=lambda: secrets.token_urlsafe(24))

    @property
    def url(self) -> str:
        """Link that opens the GUI, with the token."""
        return f"http://127.0.0.1:{self.port}/?token={self.token}"


def create_app(settings: GuiSettings) -> FastAPI:
    """Build the GUI application.

    Args:
        settings: Address, token and folders.

    Returns:
        Application with the API below ``/api`` and the frontend at ``/``.
    """
    vehicles = VehicleLibrary(settings.workspace / "Hangar")
    logs = FlightLogLibrary(settings.workspace / "FlightLogs")
    runs = RunManager(logs)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # Solvers draw figures in the worker thread, where a window toolkit would crash.
        import matplotlib

        matplotlib.use("Agg")
        yield
        await asyncio.to_thread(runs.shutdown)

    app = FastAPI(
        title="YAADO",
        lifespan=lifespan,
        separate_input_output_schemas=False,
        docs_url=None,
        redoc_url=None,
    )
    app.add_middleware(LocalAccessMiddleware, token=settings.token, port=settings.port)
    app.add_exception_handler(GuiError, _report_error)

    _add_page(app, settings)
    _add_catalog(app)
    _add_vehicles(app, vehicles)
    _add_runs(app, vehicles, runs)
    _add_flight_logs(app, logs)
    return app


# -------------------------------------------------------------------------------- page


def _add_page(app: FastAPI, settings: GuiSettings) -> None:
    """Serve the frontend. Opening it with the token stores the token in a cookie."""
    policy = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
        f"connect-src 'self' ws://127.0.0.1:{settings.port} ws://localhost:{settings.port}; "
        "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    )
    # Read once: after an update of YAADO, a running server must not serve the newer page,
    # which expects the newer API.
    index = BUNDLE / "index.html"
    html = index.read_text(encoding="utf-8") if index.is_file() else None
    assets = {path.name: path.read_bytes() for path in (BUNDLE / "assets").glob("*.*")}

    @app.middleware("http")
    async def add_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.get("/", include_in_schema=False)
    def page(token: str | None = None) -> HTMLResponse:
        if html is None:
            return HTMLResponse("The frontend is not built: see Terminal/gui/README.md.", 500)
        response = HTMLResponse(
            html,
            headers={"Content-Security-Policy": policy, "Cache-Control": "no-store"},
        )
        if token is not None:
            response.set_cookie(
                cookie_name(settings.port), settings.token, httponly=True, samesite="strict"
            )
        return response

    @app.get("/assets/{name}", include_in_schema=False)
    def asset(name: str) -> Response:
        if name not in assets:
            raise NotFoundError(f"The page has no file {name}.")
        return Response(
            assets[name],
            media_type=_ASSET_TYPES.get(Path(name).suffix, "application/octet-stream"),
            # The build puts a hash of the content into each name.
            headers={"Cache-Control": "max-age=31536000, immutable"},
        )


# ----------------------------------------------------------------------------- catalog


def _add_catalog(app: FastAPI) -> None:
    @app.get("/api/solvers")
    def list_solvers() -> list[SolverInfo]:
        """Every solver with the form that configures it."""
        return solver_catalog()

    @app.get("/api/components")
    def list_components() -> list[ComponentInfo]:
        """Every component type a vehicle can hold."""
        return component_catalog()


# ---------------------------------------------------------------------------- vehicles


def _add_vehicles(app: FastAPI, vehicles: VehicleLibrary) -> None:
    stability = StabilityDesk()

    def detail(vehicle_id: str) -> VehicleDetail:
        config = vehicles.load(vehicle_id)
        return VehicleDetail(
            id=vehicle_id,
            path=str(vehicles.path(vehicle_id)),
            read_only=vehicles.is_read_only(vehicle_id),
            config=config,
            shape=vehicle_shape(config),
            solvers=solver_readiness(config),
            presets=[
                PartPreset(
                    name=part.name,
                    label=part.label,
                    description=part.description,
                    store="aero_surfaces",
                    component=part.component,
                )
                for part in starting_parts(config)
            ],
        )

    @app.get("/api/vehicles")
    def list_vehicles() -> list[VehicleSummary]:
        """Vehicle files in the Hangar."""
        return vehicles.summaries()

    @app.post("/api/vehicles", status_code=201)
    def create_vehicle(request: NewVehicle) -> VehicleDetail:
        """Create a vehicle from a template, or copy one."""
        return detail(vehicles.create(request.name, request.copy_of, request.template))

    @app.get("/api/vehicle")
    def get_vehicle(id: str) -> VehicleDetail:
        """A vehicle, with the solvers that can run on it."""
        return detail(id)

    @app.get("/api/vehicle/stability")
    def get_stability(id: str) -> Stability:
        """Neutral point, static margin and derivatives of a vehicle, from a quick AVL run."""
        return stability.look_at(id, vehicles.load(id))

    @app.get("/api/vehicle/avl", response_class=Response)
    def get_avl_files(id: str) -> Response:
        """The AVL input files of a vehicle as a ZIP archive."""
        archive = export_avl(vehicles.load(id))
        return Response(
            archive.content,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{archive.name}"'},
        )

    @app.put("/api/vehicle")
    def save_vehicle(id: str, config: BaseVehicleConfig) -> VehicleDetail:
        """Overwrite a vehicle file."""
        vehicles.save(id, config)
        return detail(id)

    @app.patch("/api/vehicle")
    def rename_vehicle(id: str, request: VehicleName) -> VehicleDetail:
        """Rename a vehicle. Its id changes with it."""
        return detail(vehicles.rename(id, request.name))

    @app.delete("/api/vehicle")
    def delete_vehicle(id: str) -> Message:
        """Delete a vehicle and its folder."""
        vehicles.delete(id)
        return Message(message=f"Deleted {id}")


# -------------------------------------------------------------------------------- runs


def _add_runs(app: FastAPI, vehicles: VehicleLibrary, runs: RunManager) -> None:
    @app.post("/api/run", status_code=202)
    def start_run(request: RunRequest) -> RunStatus:
        """Run solvers one after another in the background."""
        stages = [_parse_stage(index, request) for index in range(len(request.stages))]
        return runs.start(request.vehicle_id, vehicles.load(request.vehicle_id), stages)

    @app.get("/api/run")
    def get_run() -> RunStatus | None:
        """The run in progress, or the last one."""
        return runs.status()

    @app.post("/api/run/cancel")
    def cancel_run() -> RunStatus:
        """Stop the run in progress."""
        return runs.cancel()

    @app.websocket("/api/run/live")
    async def watch_run(socket: WebSocket) -> None:
        """Send the run status whenever it changes."""
        await socket.accept()
        closed = asyncio.create_task(_until_closed(socket))
        sent: RunStatus | None = None
        try:
            while not closed.done():
                status = await asyncio.to_thread(runs.status)
                if status is not None and status != sent:
                    await socket.send_text(status.model_dump_json())
                    sent = status
                await asyncio.wait({closed}, timeout=POLL_INTERVAL)
        except WebSocketDisconnect:
            pass
        finally:
            closed.cancel()


async def _until_closed(socket: WebSocket) -> None:
    """Return when the page closes the connection."""
    try:
        while True:
            await socket.receive_text()
    except WebSocketDisconnect:
        return


def _parse_stage(index: int, request: RunRequest) -> PipelineStage:
    """Turn the text of a stage's form into typed parameters."""
    stage = request.stages[index]
    descriptor = SOLVERS_BY_ID.get(stage.solver_id)
    if descriptor is None:
        raise NotFoundError(f"There is no solver {stage.solver_id}.")
    known: dict[str, SolverParam] = {param.name: param for param in descriptor.parameters}
    params: dict[str, Any] = {}
    for name, text in stage.params.items():
        where = ("body", "stages", index, "params", name)
        if name not in known:
            raise FieldError(where, f"{descriptor.name} has no parameter {name}")
        try:
            params[name] = known[name].parse(text)
        except ValueError as exc:
            raise FieldError(where, str(exc)) from exc
    return PipelineStage(descriptor, params)


# ------------------------------------------------------------------------- flight logs


def _add_flight_logs(app: FastAPI, logs: FlightLogLibrary) -> None:
    @app.get("/api/flightlogs")
    def list_flight_logs() -> list[FlightLogGroup]:
        """Saved runs, grouped by vehicle."""
        return logs.groups()

    @app.get("/api/flightlog")
    def get_flight_log(id: str) -> FlightLogDetail:
        """Results of a saved run."""
        return logs.detail(id)

    @app.delete("/api/flightlog")
    def delete_flight_log(id: str) -> Message:
        """Delete a saved run."""
        logs.delete(id)
        return Message(message=f"Deleted {id}")

    @app.post("/api/flightlog/open")
    def open_flight_log(id: str, path: str | None = None) -> Message:
        """Open a file of a run with the system's program for it, or show the run's folder."""
        if not _has_display():
            raise GuiError("YAADO runs on a computer without a display, so it cannot open windows.")
        if path is None:
            opened, message = open_folder_in_system(logs.folder(id))
        else:
            file = logs.file(id, path)
            if file.suffix.lower() not in _OPENABLE:
                raise GuiError(f"YAADO does not open {file.suffix or 'such'} files. Open the folder instead.")
            opened, message = open_path_in_system(file)
        if not opened:
            raise GuiError(message)
        return Message(message=message)

    @app.get("/api/flightlog/file", response_class=FileResponse)
    def get_file(id: str, path: str) -> FileResponse:
        """A file of a run, shown in the browser if it is an image or text."""
        file = logs.file(id, path)
        media = _INLINE_TYPES.get(file.suffix.lower())
        return FileResponse(
            file,
            media_type=media or "application/octet-stream",
            filename=file.name,
            content_disposition_type="inline" if media else "attachment",
            # A saved SVG must not run scripts with access to this API.
            headers={"Content-Security-Policy": "sandbox"},
        )

    @app.get("/api/flightlog/table")
    def get_table(id: str, path: str) -> RecordTable:
        """A CSV file of a run as a table."""
        return read_table(logs.file(id, path))

    @app.get("/api/flightlog/surface")
    def get_surface(id: str, path: str, solution: str | None = None) -> SurfaceMesh:
        """The vehicle surface from a mesh of a run, with SU2's surface values if given."""
        return read_surface(
            logs.file(id, path), logs.file(id, solution) if solution is not None else None
        )


async def _report_error(_: Request, exc: Exception) -> JSONResponse:
    """Answer an expected failure, in the shape FastAPI uses for invalid requests."""
    assert isinstance(exc, GuiError)
    detail: str | list[dict[str, object]] = str(exc)
    if isinstance(exc, FieldError):
        detail = [{"loc": list(exc.path), "msg": str(exc), "type": "value_error"}]
    return JSONResponse({"detail": detail}, status_code=exc.status)


# ----------------------------------------------------------------------------- serving


def openapi_json() -> str:
    """The API description that the frontend's TypeScript types are generated from."""
    app = create_app(GuiSettings(workspace=Path.cwd(), token="unused"))
    return json.dumps(app.openapi(), indent=2, sort_keys=True)


def serve(port: int | None = None, open_browser: bool = True) -> int:
    """Serve the GUI on 127.0.0.1 until Ctrl+C, and open it in the browser.

    Args:
        port: Port to listen on. By default the first free one from ``DEFAULT_PORT`` on.
        open_browser: Whether to open the page.

    Returns:
        Process exit status.
    """
    import uvicorn

    workspace = _workspace()
    os.chdir(workspace)
    listener = _listen(port)
    settings = GuiSettings(workspace=workspace, port=listener.getsockname()[1])
    print(f"YAADO is running at {settings.url}\nPress Ctrl+C to stop.", flush=True)
    server = uvicorn.Server(uvicorn.Config(create_app(settings), log_level="warning"))
    if open_browser and _has_display():
        # The socket already listens, so the browser waits until the server answers.
        webbrowser.open(settings.url)
    # uvicorn shuts down in order on Ctrl+C, then raises the interrupt again.
    with contextlib.suppress(KeyboardInterrupt):
        server.run(sockets=[listener])
    # The terminal has just printed ^C, without a new line.
    print("\nYAADO stopped.")
    return 0


def _has_display() -> bool:
    """Whether a browser window can open; without one, a text browser would start here."""
    return not sys.platform.startswith("linux") or any(
        os.environ.get(name) for name in ("DISPLAY", "WAYLAND_DISPLAY")
    )


def _workspace() -> Path:
    """The working directory if it holds a Hangar, else the repository of this file."""
    here = Path.cwd()
    return here if (here / "Hangar").is_dir() else Path(__file__).resolve().parents[2]


def _listen(port: int | None) -> socket.socket:
    """Open a listening socket on 127.0.0.1.

    Raises:
        OSError: If ``port`` is taken, or no port is free.
    """
    candidates = [port] if port is not None else [*range(DEFAULT_PORT, DEFAULT_PORT + 20), 0]
    for number in candidates:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.bind(("127.0.0.1", number))
            listener.listen()
        except OSError:
            listener.close()
            continue
        return listener
    raise OSError(f"Port {port} is not free. Pick another one with --port.")
