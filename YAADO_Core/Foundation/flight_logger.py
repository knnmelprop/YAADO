"""FlightLogger subsystem for run telemetry, artifact management, and checkpointing.

This module manages execution logs, matplotlib visual figures, auxiliary artifacts,
and simulation checkpoints organized under the ``FlightLogs/{vehicle_name}/{analysis_name}_{datetime}/``
hierarchy.
"""

from __future__ import annotations

import contextlib
import csv
import itertools
import json
import logging
import shutil
from dataclasses import asdict, dataclass, fields, is_dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, Self, TypeVar

from pydantic import BaseModel

if TYPE_CHECKING:
    import matplotlib.figure

    from YAADO_Core.Foundation.analysis_base import BaseAnalysisResults, FidelityLevel

T = TypeVar("T", bound="BaseAnalysisResults")


@dataclass(frozen=True)
class CheckpointPayload:
    """Strongly typed container for serialized checkpoint data.

    Attributes:
        vehicle_name: Name of the analyzed vehicle configuration.
        analysis_name: Name of the analysis method.
        timestamp: Timestamp of the run directory.
        fidelity: Fidelity level of the analysis.
        data: Mapping of metric scalar names to floats in SI units.
        units: Mapping of metric scalar names to their SI unit symbol strings.
        details: Complete dictionary of serialized dataclass fields.
    """

    vehicle_name: str
    analysis_name: str
    timestamp: str
    fidelity: FidelityLevel
    data: dict[str, float]
    units: dict[str, str]
    details: dict[str, Any]


class YaadoJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder supporting NumPy, Pydantic, Enums, and Path objects.

    Extends standard library ``json.JSONEncoder`` to ensure physics solver outputs,
    numerical arrays, and metadata serialize cleanly without manual conversion.
    """

    def default(self, o: Any) -> Any:
        """Serialize custom objects to JSON-compatible primitives.

        Handles:
            - NumPy floats and ints -> Python float / int.
            - NumPy ndarrays -> list via ``.tolist()``.
            - Pydantic models -> dict via ``.model_dump(mode="json")``.
            - Path objects -> str.
            - Enums -> enum name string.
            - datetime/date objects -> ISO 8601 string.
            - Dataclasses -> dict via ``asdict()``.
        """
        # NumPy arrays
        if hasattr(o, "tolist") and callable(o.tolist):
            return o.tolist()
        # NumPy scalars (float64, int32, bool_)
        if hasattr(o, "item") and callable(o.item):
            return o.item()
        # Enums (e.g. FidelityLevel)
        if isinstance(o, Enum):
            return o.name
        # Pydantic v2 models
        if isinstance(o, BaseModel):
            return o.model_dump(mode="json")
        # Pathlib paths
        if isinstance(o, Path):
            return str(o)
        # datetime / date objects
        if isinstance(o, (datetime, date)):
            return o.isoformat()
        # Dataclasses
        if is_dataclass(o) and not isinstance(o, type):
            return asdict(o)
        return super().default(o)

    def iterencode(self, o: Any, _one_shot: bool = False) -> Any:
        """Encode object, ensuring Enums (including IntEnum) serialize as name strings."""
        def _sanitize(val: Any) -> Any:
            if isinstance(val, Enum):
                return val.name
            if isinstance(val, dict):
                return {k: _sanitize(v) for k, v in val.items()}
            if isinstance(val, (list, tuple)):
                return [_sanitize(v) for v in val]
            return val

        return super().iterencode(_sanitize(o), _one_shot=_one_shot)


class FlightLogger:
    """Centralized manager for run logs, figures, artifacts, and checkpoints.

    Organizes all simulation outputs into a standardized directory structure:
    ``FlightLogs/{vehicle_name}/{analysis_name}_{datetime}/`` containing:
    - ``execution.log``: Timestamped text logs (INFO, WARNING, ERROR, DEBUG).
    - ``results.json``: Checkpoint containing scalar data and metadata.
    - ``figures/``: Generated visual artifacts (plots, polars, charts).
    - ``artifacts/``: Tabular sweeps, CSVs, or solver export scripts.

    Args:
        vehicle_name: Name of the vehicle configuration being analyzed.
        analysis_name: Name of the analysis method or solver.
        enabled: If False, disables all disk I/O, figure rendering, and file
            logging for high-speed optimization loops (OpenMDAO/sweeps).
        log_to_console: Whether to attach a console StreamHandler. Defaults to False.
        show_figures: Whether save_figure automatically shows pop-up windows. Defaults to False.
        log_level: Minimum severity level to capture. Defaults to logging.INFO.
    """

    def __init__(
        self,
        vehicle_name: str,
        analysis_name: str,
        enabled: bool = True,
        log_to_console: bool = False,
        show_figures: bool = False,
        log_level: int = logging.INFO,
    ) -> None:
        """Initialize the FlightLogger with vehicle, analysis, and datetime directory paths."""
        self.vehicle_name = vehicle_name
        self.analysis_name = analysis_name
        self.enabled = enabled
        self.log_to_console = log_to_console
        self.show_figures = show_figures
        self.log_level = log_level

        # Format datetime string for folder naming: e.g. "2026-09-09_215332"
        self.timestamp_str = datetime.now().strftime("%Y-%m-%d_%H%M%S")  # noqa: DTZ005

        # Folder layout: FlightLogs/{vehicle_name}/{analysis_name}_{datetime}/
        self.run_folder_name = f"{analysis_name}_{self.timestamp_str}"
        self.output_dir = Path("FlightLogs") / vehicle_name / self.run_folder_name
        if self.enabled:
            self._claim_run_folder()
        self.figures_dir = self.output_dir / "figures"
        self.artifacts_dir = self.output_dir / "artifacts"
        self.log_file_path = self.output_dir / "execution.log"

        self.logger = logging.getLogger(f"YAADO.{vehicle_name}.{analysis_name}")
        self._setup_directories()
        self._setup_logging()

    def _claim_run_folder(self) -> None:
        """Create a run folder no other run owns.

        Two runs that start in the same second would otherwise share a folder, and
        :meth:`discard` of one would delete the other's results. A clash gets ``-2``,
        ``-3``, ... after the time, which keeps the name readable as a timestamp.
        """
        base = self.output_dir
        base.parent.mkdir(parents=True, exist_ok=True)
        for number in itertools.count(1):
            candidate = base if number == 1 else base.with_name(f"{base.name}-{number}")
            try:
                candidate.mkdir()
            except FileExistsError:
                continue
            self.output_dir = candidate
            self.run_folder_name = candidate.name
            return

    def _setup_directories(self) -> None:
        """Create the figures and artifacts folders of the run folder if logging is enabled."""
        if not self.enabled:
            return

        self.figures_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)

    def _setup_logging(self) -> None:
        """Configure file and console logging handlers on the underlying logger."""
        self.logger.setLevel(self.log_level)

        if not self.enabled:
            return

        self.logger.propagate = False

        # Clean up any previous FileHandlers from earlier runs on this logger
        for h in list(self.logger.handlers):
            if isinstance(h, logging.FileHandler):
                h.flush()
                h.close()
                self.logger.removeHandler(h)

        # Attach clean FileHandler for this specific run
        file_handler = logging.FileHandler(self.log_file_path, encoding="utf-8")
        file_handler.setLevel(self.log_level)
        file_formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] [%(name)s]: %(message)s"
        )
        file_handler.setFormatter(file_formatter)
        self.logger.addHandler(file_handler)
        self._file_handler = file_handler

        # Configure console StreamHandler
        if self.log_to_console:
            has_console = any(
                isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
                for h in self.logger.handlers
            )
            if not has_console:
                console_handler = logging.StreamHandler()
                console_handler.setLevel(self.log_level)
                console_formatter = logging.Formatter(
                    "%(asctime)s [%(levelname)s] [%(name)s]: %(message)s"
                )
                console_handler.setFormatter(console_formatter)
                self.logger.addHandler(console_handler)
                self._console_handler = console_handler
        else:
            # If console is disabled, ensure any old console handler is removed
            for h in list(self.logger.handlers):
                if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler):
                    self.logger.removeHandler(h)

    # -------------------------------------------------------------------------
    # Diagnostic / Text Logging Methods
    # -------------------------------------------------------------------------

    def info(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Log an informational message to execution.log and console (if active).

        Args:
            msg: Log message string (supports %-style format specifiers).
            *args: Formatting arguments for ``msg``.
            **kwargs: Extra arguments forwarded to ``logging.Logger.info``.
        """
        if self.enabled:
            self.logger.info(msg, *args, **kwargs)

    def warning(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Log a warning message (e.g. low stability margin, solver fallback).

        Args:
            msg: Warning message string.
            *args: Formatting arguments for ``msg``.
            **kwargs: Extra arguments forwarded to ``logging.Logger.warning``.
        """
        if self.enabled:
            self.logger.warning(msg, *args, **kwargs)

    def error(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Log an error message indicating an analysis failure or invalid input.

        Args:
            msg: Error message string.
            *args: Formatting arguments for ``msg``.
            **kwargs: Extra arguments forwarded to ``logging.Logger.error``.
        """
        if self.enabled:
            self.logger.error(msg, *args, **kwargs)

    def debug(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Log a detailed diagnostic message for debugging solver internals.

        Args:
            msg: Debug message string.
            *args: Formatting arguments for ``msg``.
            **kwargs: Extra arguments forwarded to ``logging.Logger.debug``.
        """
        if self.enabled:
            self.logger.debug(msg, *args, **kwargs)

    def exception(self, msg: str, *args: Any, **kwargs: Any) -> None:
        """Log an error message accompanied by the current exception traceback.

        Args:
            msg: Error description to accompany the traceback.
            *args: Formatting arguments for ``msg``.
            **kwargs: Extra arguments forwarded to ``logging.Logger.exception``.
        """
        if self.enabled:
            self.logger.exception(msg, *args, **kwargs)

    # -------------------------------------------------------------------------
    # Visual Artifact Management
    # -------------------------------------------------------------------------

    def save_figure(
        self,
        fig: matplotlib.figure.Figure,
        filename: str,
        dpi: int = 150,
        transparent: bool = False,
        show: bool = False,
        close: bool = True,
    ) -> Path | None:
        """Save a matplotlib figure to the run's figures directory and optionally display/close it.

        Args:
            fig: Matplotlib Figure instance to save.
            filename: Target filename (e.g., 'polar_grid.png'). Defaults to '.png'
                extension if none is provided.
            dpi: Image resolution in dots per inch. Defaults to 150.
            transparent: Whether background should be transparent. Defaults to False.
            show: Whether to display the figure in an interactive pop-up window
                before closing.
            close: Whether to close the figure after saving/displaying. Defaults to True.

        Returns:
            Resolved Path to the saved figure, or None if logging is disabled.
        """
        import matplotlib.pyplot as plt

        saved_path = None

        if self.enabled:
            target_path = self.figures_dir / filename

            target_path.parent.mkdir(parents=True, exist_ok=True)
            fig.savefig(target_path, dpi=dpi, transparent=transparent, bbox_inches="tight")
            self.debug("Saved figure %s to %s", filename, target_path)
            saved_path = target_path

        should_show = self.show_figures and show
        if should_show:
            try:
                plt.show()
            except (RuntimeError, ImportError, AttributeError, OSError) as e:
                self.warning("Unable to display interactive figure pop-up: %s", e)

        if close:
            plt.close(fig)

        return saved_path

    # -------------------------------------------------------------------------
    # Checkpointing & Result Serialization
    # -------------------------------------------------------------------------
    def _write_summary_csv(
        self,
        data: dict[str, Any],
        units: dict[str, str],
        filepath: Path,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Write a human-readable CSV summary table with metrics and bottom metadata table.

        Args:
            data: Dictionary of scalar outputs in SI units.
            units: Dictionary of units mapping metric names to their SI unit symbol.
            filepath: Destination file path for the CSV.
            metadata: Optional dictionary of metadata to append in a secondary table.
        """
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            # Table 1: Primary Metrics
            writer.writerow(["metric", "value", "unit"])
            for key, val in data.items():
                unit = units.get(key, "-")
                try:
                    num_val = float(val)
                    val_str = (
                        f"{int(num_val)}"
                        if num_val.is_integer()
                        else f"{num_val:.6g}"
                    )
                except (ValueError, TypeError):
                    val_str = str(val)
                writer.writerow([key, val_str, unit])

            # Table 2: Execution & Checkpoint Metadata (placed at bottom for Excel sorting)
            writer.writerow([])
            writer.writerow(["metadata", "value", "unit"])
            writer.writerow(["vehicle", self.vehicle_name, "-"])
            writer.writerow(["analysis", self.analysis_name, "-"])
            writer.writerow(["timestamp", self.timestamp_str, "-"])

            if metadata:
                for m_key, m_val in metadata.items():
                    # Only serialize primitive scalar metadata to avoid polluting CSV
                    if isinstance(m_val, (int, float, bool, str)):
                        writer.writerow([m_key, str(m_val), "-"])

    def save_results(
        self,
        results: BaseAnalysisResults,
        filename: str = "results.json",
        indent: int = 2,
    ) -> Path | None:
        """Save analysis outputs as a structured JSON checkpoint and summary CSV.

        Writes scalar SI outputs, explicit units metadata, full dataclass details,
        vehicle name, and timestamp into ``self.output_dir / filename`` using
        ``YaadoJSONEncoder``, and writes ``summary.csv`` alongside it.

        Args:
            results: BaseAnalysisResults instance.
            filename: Checkpoint filename. Defaults to "results.json".
            indent: JSON indentation level. Defaults to 2.

        Returns:
            Resolved Path to the written JSON checkpoint, or None if disabled.
        """
        if not self.enabled:
            return None

        from YAADO_Core.Foundation.analysis_base import BaseAnalysisResults

        if not isinstance(results, BaseAnalysisResults):
            raise TypeError(
                f"Unsupported results type: {type(results).__name__}; "
                "save_results strictly requires a BaseAnalysisResults instance."
            )

        target_path = self.output_dir / filename
        target_path.parent.mkdir(parents=True, exist_ok=True)

        scalars_dict = results.scalars()
        units_dict = results.units()
        analysis_name = results.name or self.analysis_name

        payload = {
            "vehicle_name": self.vehicle_name,
            "analysis_name": analysis_name,
            "timestamp": self.timestamp_str,
            "fidelity": results.fidelity.name,
            "headline_metrics": list(results.headline_metrics()),
            "data": scalars_dict,
            "units": units_dict,
            "details": asdict(results),
        }

        with open(target_path, "w", encoding="utf-8") as f_out:
            json.dump(payload, f_out, cls=YaadoJSONEncoder, indent=indent)

        # Automatically write summary.csv alongside results.json
        if scalars_dict:
            metadata: dict[str, Any] = {"fidelity": results.fidelity.name}
            for field_obj in fields(results):
                if field_obj.name in ("fidelity", "name"):
                    continue
                val = getattr(results, field_obj.name)
                if isinstance(val, (bool, str, Enum)):
                    metadata[field_obj.name] = val.name if isinstance(val, Enum) else val

            summary_csv_path = self.output_dir / "summary.csv"
            self._write_summary_csv(
                data=scalars_dict,
                units=units_dict,
                filepath=summary_csv_path,
                metadata=metadata,
            )

        self.info("Saved results checkpoint to %s", target_path)
        return target_path

    def discard(self) -> None:
        """Delete this run's directory, e.g. after the run was cancelled.

        Closes the run's log file first. The vehicle folder is removed too if the run
        left it empty.
        """
        if not self.enabled:
            return
        self._file_handler.close()
        self.logger.removeHandler(self._file_handler)
        shutil.rmtree(self.output_dir, ignore_errors=True)
        with contextlib.suppress(OSError):
            self.output_dir.parent.rmdir()

    def load_checkpoint(
        self,
        filename: str = "results.json",
    ) -> CheckpointPayload:
        """Load the simulation checkpoint metadata and details from this run directory.

        Args:
            filename: Checkpoint filename in ``self.output_dir``. Defaults to "results.json".

        Returns:
            Strongly typed CheckpointPayload containing verified checkpoint contents.

        Raises:
            FileNotFoundError: If the specified checkpoint file does not exist.
            ValueError: If the checkpoint JSON is missing required keys, contains an invalid fidelity
                level, or 'fidelity' is not an enum string.
        """
        from YAADO_Core.Foundation.analysis_base import FidelityLevel

        target_path = self.output_dir / filename

        if not target_path.is_file():
            raise FileNotFoundError(f"Results checkpoint not found at: {target_path}")

        with open(target_path, "r", encoding="utf-8") as f_in:
            payload = json.load(f_in)

        required_keys = {
            "vehicle_name",
            "analysis_name",
            "timestamp",
            "fidelity",
            "data",
            "units",
            "details",
        }
        missing_keys = sorted(required_keys - payload.keys())
        if missing_keys:
            raise ValueError(
                f"Corrupted checkpoint in {target_path}: missing required key(s): {', '.join(missing_keys)}"
            )

        raw_fidelity = payload["fidelity"]
        if not isinstance(raw_fidelity, str):
            raise TypeError(
                f"Corrupted checkpoint in {target_path}: 'fidelity' must be an enum string, got {type(raw_fidelity).__name__}"
            )

        try:
            fidelity = FidelityLevel[raw_fidelity]
        except KeyError as err:
            valid_levels = [lvl.name for lvl in FidelityLevel]
            raise ValueError(
                f"Corrupted checkpoint in {target_path}: invalid fidelity level {raw_fidelity!r}. "
                f"Must be one of {valid_levels}."
            ) from err

        return CheckpointPayload(
            vehicle_name=payload["vehicle_name"],
            analysis_name=payload["analysis_name"],
            timestamp=payload["timestamp"],
            fidelity=fidelity,
            data=payload["data"],
            units=payload["units"],
            details=payload["details"],
        )

    def load_results(
        self,
        result_cls: type[T],
        filename: str = "results.json",
    ) -> T:
        """Deserialize a simulation checkpoint into a strongly typed BaseAnalysisResults container.

        Args:
            result_cls: Strongly typed result class inheriting from :class:`BaseAnalysisResults`.
            filename: Checkpoint filename in ``self.output_dir``. Defaults to "results.json".

        Returns:
            Reconstructed typed result instance of type ``T``.

        Raises:
            FileNotFoundError: If the specified checkpoint file does not exist.
            ValueError: If the checkpoint JSON is invalid or contains an invalid fidelity level.
        """
        from YAADO_Core.Foundation.analysis_base import FidelityLevel

        checkpoint = self.load_checkpoint(filename=filename)
        details = dict(checkpoint.details)
        if "fidelity" in details:
            fid_val = details["fidelity"]
            if not isinstance(fid_val, str):
                raise ValueError(
                    f"Field 'fidelity' in details must be an enum string, got {type(fid_val).__name__}"
                )
            try:
                details["fidelity"] = FidelityLevel[fid_val]
            except KeyError as err:
                valid_levels = [lvl.name for lvl in FidelityLevel]
                raise ValueError(
                    f"Invalid fidelity name in details: {fid_val!r}. Must be one of {valid_levels}."
                ) from err

        return result_cls(**details)

    # -------------------------------------------------------------------------
    # Auxiliary Artifact Management
    # -------------------------------------------------------------------------

    def save_artifact(
        self,
        filename: str,
        content: str | bytes,
    ) -> Path | None:
        """Save an auxiliary file (CSV sweeps, tables, meshes) to artifacts/.

        Args:
            filename: Destination filename within ``self.artifacts_dir``.
            content: String (text/CSV) or bytes (binary data) to write.

        Returns:
            Resolved Path to the saved artifact, or None if logging is disabled.
        """
        if not self.enabled:
            return None

        target_path = self.artifacts_dir / filename
        target_path.parent.mkdir(parents=True, exist_ok=True)

        if isinstance(content, bytes):
            target_path.write_bytes(content)
        elif isinstance(content, str):
            target_path.write_text(content, encoding="utf-8")
        else:
            raise TypeError(f"content must be str or bytes, got {type(content)}")

        self.debug("Saved artifact %s to %s", filename, target_path)
        return target_path

    def save_json(
        self,
        data: Any,
        filename: str,
        indent: int = 2,
    ) -> Path | None:
        """Save JSON-serializable data to the artifacts/ directory.

        Args:
            data: Data to serialize.
            filename: Destination filename within artifacts/.
            indent: JSON indentation. Defaults to 2.

        Returns:
            Resolved Path to saved file, or None if logging is disabled.
        """
        if not self.enabled:
            return None

        target_path = self.artifacts_dir / filename
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with open(target_path, "w", encoding="utf-8") as f:
            json.dump(data, f, cls=YaadoJSONEncoder, indent=indent)

        self.debug("Saved JSON artifact %s to %s", filename, target_path)
        return target_path

    def save_text(
        self,
        content: str,
        filename: str,
    ) -> Path | None:
        """Save text content to the artifacts/ directory.

        Args:
            content: Text string to write.
            filename: Destination filename within artifacts/.

        Returns:
            Resolved Path to saved file, or None if logging is disabled.
        """
        return self.save_artifact(filename=filename, content=content)

    # -------------------------------------------------------------------------
    # Lifecycle & Cleanup
    # -------------------------------------------------------------------------

    def __enter__(self) -> Self:
        """Enter runtime context manager."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Exit runtime context manager and close all handlers."""
        self.close()

    def close(self) -> None:
        """Flush and close all logging handlers cleanly."""
        for h in list(self.logger.handlers):
            h.flush()
            if isinstance(h, logging.FileHandler):
                h.close()
            self.logger.removeHandler(h)

