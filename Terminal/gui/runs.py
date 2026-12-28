"""Background solver runs: one at a time, in a worker thread, with progress and cancel."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Sequence
from pathlib import Path

from Terminal.gui.errors import ConflictError
from Terminal.gui.flightlogs import FlightLogLibrary
from Terminal.gui.models import RunState, RunStatus, StageStatus
from Terminal.solvers import PipelineStage, StageOutcome, run_stage
from YAADO_Core.Foundation.cancellation import CancelToken
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

LOG_LINES = 200

_log = logging.getLogger(__name__)


class RunManager:
    """Runs solver stages in a worker thread and reports their progress.

    :meth:`status` may be called from any thread, as often as needed.

    Args:
        logs: Library of the FlightLogs folder that solvers write to.
    """

    def __init__(self, logs: FlightLogLibrary) -> None:
        self._logs = logs
        self._lock = threading.Lock()
        self._status: RunStatus | None = None
        self._token = CancelToken()
        self._thread: threading.Thread | None = None
        self._folders_before: frozenset[Path] = frozenset()

    def start(
        self, vehicle_id: str, vehicle: BaseVehicleConfig, stages: Sequence[PipelineStage]
    ) -> RunStatus:
        """Start a run in the background.

        Args:
            vehicle_id: Id of the vehicle, passed through to the status.
            vehicle: Vehicle to analyze.
            stages: Solvers with parsed parameters, in the order to run them.

        Returns:
            Status of the new run.

        Raises:
            ConflictError: If a run is in progress.
        """
        with self._lock:
            if self._status is not None and self._status.state == "running":
                raise ConflictError("A run is in progress. Wait for it, or cancel it.")
            self._status = RunStatus(
                id=self._status.id + 1 if self._status else 1,
                vehicle_id=vehicle_id,
                vehicle=vehicle.name,
                state="running",
                stages=[
                    StageStatus(solver_id=s.descriptor.solver_id, name=s.descriptor.name)
                    for s in stages
                ],
            )
            self._token = CancelToken()
            self._thread = threading.Thread(
                target=self._work, args=(vehicle, tuple(stages), self._token), name="yaado-run"
            )
            self._thread.start()
            return self._status

    def cancel(self) -> RunStatus:
        """Stop the running solver and skip the stages after it.

        Raises:
            ConflictError: If nothing is running.
        """
        with self._lock:
            if self._status is None or self._status.state != "running":
                raise ConflictError("Nothing is running.")
            self._status = self._status.model_copy(update={"cancelling": True})
            status, token = self._status, self._token
        # Outside the lock: the callbacks kill subprocesses.
        token.cancel()
        return status

    def status(self) -> RunStatus | None:
        """The run in progress with its latest log lines, or the last run, or None."""
        with self._lock:
            status, before = self._status, self._folders_before
        if status is None or status.state != "running":
            return status
        stage = next((s for s in status.stages if s.state == "running"), None)
        if stage is None:
            return status
        return status.model_copy(update={"log": self._read_log(status.vehicle, stage, before)})

    def shutdown(self, timeout: float = 10.0) -> None:
        """Cancel the run in progress and wait for its thread, so the process can exit."""
        self._token.cancel()
        if self._thread is not None:
            self._thread.join(timeout)

    def _work(
        self, vehicle: BaseVehicleConfig, stages: Sequence[PipelineStage], token: CancelToken
    ) -> None:
        """Run the stages in order. Runs in the worker thread."""
        for index, stage in enumerate(stages):
            if token.cancelled:
                self._update_stage(index, state="skipped")
                continue
            solver_id = stage.descriptor.solver_id
            with self._lock:
                self._folders_before = frozenset(self._run_folders(vehicle.name, solver_id))
            self._update_stage(index, state="running", started_at=time.time())
            try:
                outcome = run_stage(vehicle, stage, cancel_token=token)
            except Exception as exc:  # noqa: BLE001 - a solver bug must not leave the run stuck
                _log.exception("%s stopped unexpectedly", stage.descriptor.name)
                outcome = StageOutcome(
                    stage.descriptor, vehicle.name, None, f"{type(exc).__name__}: {exc}"
                )
            self._finish_stage(index, outcome)
        self._finish_run()

    def _finish_stage(self, index: int, outcome: StageOutcome) -> None:
        """Record what became of a stage."""
        now = time.time()
        if outcome.run is None:
            state = "cancelled" if outcome.cancelled else "failed"
            self._update_stage(index, state=state, finished_at=now, error=outcome.error)
            return
        folder = outcome.run.output_dir
        self._update_stage(
            index,
            state="finished",
            finished_at=now,
            warnings=list(outcome.run.warnings),
            log_id=self._logs.id_of(folder) if folder is not None else None,
        )

    def _finish_run(self) -> None:
        """Derive the state of the whole run from its stages."""
        with self._lock:
            assert self._status is not None
            states = {stage.state for stage in self._status.stages}
            state: RunState = "finished"
            if states & {"cancelled", "skipped"}:
                state = "cancelled"
            elif "failed" in states:
                state = "failed"
            self._status = self._status.model_copy(update={"state": state, "cancelling": False})

    def _update_stage(self, index: int, **changes: object) -> None:
        with self._lock:
            assert self._status is not None
            stages = list(self._status.stages)
            stages[index] = stages[index].model_copy(update=changes)
            self._status = self._status.model_copy(update={"stages": stages})

    def _run_folders(self, vehicle: str, solver_id: str) -> list[Path]:
        return list((self._logs.root / vehicle).glob(f"{solver_id}_*"))

    def _read_log(self, vehicle: str, stage: StageStatus, before: frozenset[Path]) -> list[str]:
        """Last lines of the log that the running stage writes to its new folder."""
        for folder in self._run_folders(vehicle, stage.solver_id):
            if folder in before:
                continue
            try:
                text = (folder / "execution.log").read_text(encoding="utf-8", errors="replace")
            except OSError:
                return []
            return text.splitlines()[-LOG_LINES:]
        return []
