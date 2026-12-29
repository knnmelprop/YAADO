"""Saved runs: list them, and turn their files into metrics, plots and tables."""

from __future__ import annotations

import csv
import json
import math
import re
import shutil
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import groupby, pairwise
from pathlib import Path
from typing import Any

from Terminal.gui.catalog import SOLVERS_BY_ID
from Terminal.gui.errors import GuiError, NotFoundError
from Terminal.gui.models import (
    FileKind,
    FlightLogDetail,
    FlightLogGroup,
    FlightLogSummary,
    HeadlineOutput,
    LogFile,
    Metric,
    NoteGroup,
    RecordTable,
    Series,
    SeriesColumn,
    SeriesMarker,
)
from Terminal.gui.quantities import Quantity, describe
from YAADO_Core.Foundation.analysis_base import FidelityLevel

#: Fewer rows than this are shown as a table, not plotted.
MIN_PLOT_ROWS = 4
MAX_TABLE_ROWS = 200

_RUN_FOLDER = re.compile(r"^(?P<solver>.+)_(?P<date>\d{4}-\d{2}-\d{2})_(?P<time>\d{6})(?:-\d+)?$")
_KINDS: dict[str, FileKind] = {
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".svg": "image",
    ".csv": "table",
    ".su2": "surface", ".stl": "surface",
    ".json": "text", ".log": "text", ".txt": "text", ".cfg": "text", ".vspscript": "text", ".kml": "text",
    ".eng": "text", ".toml": "text",
}
#: Events that sampled data marks by the index of a row or by a time.
_INDEX_MARKERS = {
    "q_max_idx": "Max q",
    "apogee_idx": "Apogee",
    "main_open_idx": "Main parachute",
}
_TIME_MARKERS = {"burn_time_s": "Burnout"}
#: Samples this close to the ground have landed [m].
_LANDED = 0.01


@dataclass(frozen=True)
class _Block:
    """Columns of equal length found in a result, before they get labels."""

    name: str
    source: str
    columns: dict[str, list[float | None]]
    markers: tuple[tuple[str, float], ...] = ()
    flight: bool = False


class FlightLogLibrary:
    """Run folders below one FlightLogs folder, as ``<vehicle>/<solver>_<date>_<time>``.

    A run's id is its folder relative to FlightLogs.

    Args:
        root: The FlightLogs folder. It may not exist yet.
    """

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def groups(self) -> list[FlightLogGroup]:
        """All saved runs grouped by vehicle, newest first."""
        groups = []
        for vehicle in _folders(self.root):
            runs = [self._summary(folder) for folder in _folders(vehicle)]
            if runs:
                runs.sort(key=lambda run: run.time or "", reverse=True)
                groups.append(FlightLogGroup(vehicle=vehicle.name, runs=runs))
        return groups

    def folder(self, log_id: str) -> Path:
        """Resolve a run id to its folder.

        Raises:
            NotFoundError: If the id is not a run folder.
        """
        path = (self.root / log_id).resolve()
        if not path.is_relative_to(self.root) or not path.is_dir() or path.parent.parent != self.root:
            raise NotFoundError(f"There is no saved run {log_id}.")
        return path

    def file(self, log_id: str, name: str) -> Path:
        """Resolve a file of a run.

        Raises:
            NotFoundError: If the run has no such file.
        """
        folder = self.folder(log_id)
        path = (folder / name).resolve()
        if not path.is_relative_to(folder) or not path.is_file():
            raise NotFoundError(f"The run {log_id} has no file {name}.")
        return path

    def id_of(self, folder: Path) -> str:
        """Id of a run folder."""
        return folder.resolve().relative_to(self.root).as_posix()

    def delete(self, log_id: str) -> None:
        """Delete a run folder, and the vehicle's folder once it is empty."""
        folder = self.folder(log_id)
        shutil.rmtree(folder)
        if not any(folder.parent.iterdir()):
            folder.parent.rmdir()

    def detail(self, log_id: str) -> FlightLogDetail:
        """Read a run's results.

        Args:
            log_id: Run folder relative to FlightLogs.

        Returns:
            Metrics, plottable series, tables and notes. A run without a readable
            ``results.json`` has only its files and a ``problem``.
        """
        folder = self.folder(log_id)
        summary = self._summary(folder)
        try:
            payload = json.loads((folder / "results.json").read_text(encoding="utf-8"))
            details, scalars, units = payload["details"], payload["data"], payload["units"]
            fidelity = FidelityLevel[payload["fidelity"]].value
        except FileNotFoundError:
            return FlightLogDetail(summary=summary, problem="This run saved no results.json.")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return FlightLogDetail(summary=summary, problem=f"results.json is not readable: {exc}")

        blocks = [*_sampled_blocks(details), *_csv_blocks(folder)]
        return FlightLogDetail(
            summary=summary,
            fidelity=fidelity,
            metrics=_metrics(summary.solver_id, scalars, units, payload.get("headline_metrics", ())),
            series=[_series(block, units) for block in _without_duplicates(blocks)],
            records=list(_record_tables(details, units)),
            notes=[
                NoteGroup(label=describe(name, {}).label, items=items)
                for name, items in _text_lists(details)
            ],
        )

    def _summary(self, folder: Path) -> FlightLogSummary:
        """List entry of a run folder."""
        match = _RUN_FOLDER.match(folder.name)
        solver_id = match["solver"] if match else folder.name
        solver = SOLVERS_BY_ID.get(solver_id)
        time = None
        if match:
            stamp = datetime.strptime(f"{match['date']}_{match['time']}", "%Y-%m-%d_%H%M%S")  # noqa: DTZ007
            time = stamp.isoformat()
        files = [
            LogFile(
                path=path.relative_to(folder).as_posix(),
                size=path.stat().st_size,
                kind=_KINDS.get(path.suffix.lower(), "other"),
            )
            for path in sorted(folder.rglob("*"), key=lambda p: (len(p.relative_to(folder).parts), p))
            if path.is_file() and not path.name.startswith(".")
        ]
        return FlightLogSummary(
            id=self.id_of(folder),
            folder=str(folder.resolve()),
            vehicle=folder.parent.name,
            solver_id=solver_id,
            label=solver.name if solver else solver_id.replace("_", " ").capitalize(),
            time=time,
            files=files,
        )


def _csv_rows(path: Path) -> list[list[str]]:
    """Rows of a CSV file. SU2 pads its values, and the quoted names above them, with spaces."""
    with open(path, newline="", encoding="utf-8") as handle:
        return [[cell.strip() for cell in row] for row in csv.reader(handle, skipinitialspace=True)]


def read_table(path: Path) -> RecordTable:
    """Read a CSV file for viewing, with its numbers as numbers.

    Args:
        path: CSV file of a run.

    Returns:
        The first :data:`MAX_TABLE_ROWS` rows, padded to equal length.
    """
    try:
        rows = [row for row in _csv_rows(path) if row]
    except (UnicodeDecodeError, csv.Error) as exc:
        raise GuiError(f"{path.name} is not a readable table: {exc}") from exc
    width = max((len(row) for row in rows), default=0)
    header, *body = [row + [""] * (width - len(row)) for row in rows] or [[]]
    return RecordTable(
        name=path.name,
        label=path.name,
        columns=[HeadlineOutput(name=cell, unit="", label=cell) for cell in header],
        rows=[[_number(text) for text in row] for row in body[:MAX_TABLE_ROWS]],
        hidden_rows=max(0, len(body) - MAX_TABLE_ROWS),
    )


def _number(text: str) -> float | str:
    """A finite number, or the text as it is."""
    try:
        value = float(text)
    except ValueError:
        return text
    return value if math.isfinite(value) else text


# ------------------------------------------------------------------------ results.json


def _metrics(
    solver_id: str, scalars: Mapping[str, Any], units: Mapping[str, str], headline: Sequence[str]
) -> list[Metric]:
    """Scalar results, the solver's headline outputs first."""
    solver = SOLVERS_BY_ID.get(solver_id)
    labels = {name: label for name, _, label in solver.headline_outputs} if solver else {}
    first = [*labels, *(name for name in headline if name not in labels)]
    names = [name for name in first if name in scalars]
    names += [name for name in scalars if name not in names]
    metrics = []
    for name in names:
        quantity = describe(name, units)
        metrics.append(
            Metric(
                name=name,
                label=labels.get(name, quantity.label),
                value=_finite(scalars[name]),
                unit=quantity.unit,
                headline=name in first,
            )
        )
    return metrics


def _walk(node: Any, name: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    """Every JSON object nested in objects, with the key that holds it."""
    if isinstance(node, dict):
        yield name, node
        for key, value in node.items():
            yield from _walk(value, key)


def _sampled_blocks(details: Mapping[str, Any]) -> Iterator[_Block]:
    """Sampled data: lists of numbers side by side, or a list of numeric records."""
    for name, node in _walk(details):
        by_length: dict[int, dict[str, list[float | None]]] = {}
        for key, value in node.items():
            if isinstance(value, list) and len(value) >= MIN_PLOT_ROWS and all(_is_number(v) for v in value):
                by_length.setdefault(len(value), {})[key] = [_finite(v) for v in value]
            elif (sweep := _record_sweep(value)) is not None:
                yield _Block(key, "results.json", sweep)
        for columns in by_length.values():
            if len(columns) > 1:
                yield _Block(
                    name or "results", "results.json", columns, _markers(node, columns), _is_flight(columns)
                )


def _record_sweep(rows: Any) -> dict[str, list[float | None]] | None:
    """Numeric columns of a list of records, if the records step through a variable.

    Records with a text column, such as one per file or component, are read as a table.
    """
    if not _is_record_list(rows) or len(rows) < MIN_PLOT_ROWS:
        return None
    if any(isinstance(cell, str) for cell in rows[0].values()):
        return None
    keys = [
        key
        for key in rows[0]
        if all(row.get(key) is None or _is_number(row[key]) for row in rows)
        and any(row.get(key) is not None for row in rows)
    ]
    columns = {k: [_finite(row.get(k)) for row in rows] for k in keys}
    return columns if len(columns) > 1 and _swept_column(columns) is not None else None


def _is_flight(columns: Mapping[str, list[float | None]]) -> bool:
    """Whether the samples follow the altitude over mission time."""
    return "h_m" in columns and _swept_column(columns) == "t_s"


def _markers(
    node: Mapping[str, Any], columns: Mapping[str, list[float | None]]
) -> tuple[tuple[str, float], ...]:
    """Events recorded next to sampled data."""
    x = _swept_column(columns)
    if x is None:
        return ()
    values = columns[x]
    found: list[tuple[str, float]] = []
    if _is_flight(columns):
        found += [(label, at) for label, row in _flight_ends(node, columns["h_m"]) if (at := values[row]) is not None]
    for key, label in _TIME_MARKERS.items():
        if _is_number(node.get(key)):
            found.append((label, node[key]))
    for key, label in _INDEX_MARKERS.items():
        index = node.get(key)
        if not isinstance(index, int) or not 0 <= index < len(values):
            continue
        if key == "apogee_idx" and index == len(values) - 1:
            continue  # The samples end while the vehicle still climbs.
        if (at := values[index]) is not None:
            found.append((label, at))
    last = values[-1] or 0.0
    return tuple(sorted((item for item in found if item[1] <= last), key=lambda item: item[1]))


def _flight_ends(node: Mapping[str, Any], altitude: Sequence[float | None]) -> Iterator[tuple[str, int]]:
    """Events at the first and the last row of a flight, which its results do not mark."""
    descent = "main_open_idx" in node
    if descent:
        yield from (("Apogee", 0), ("Drogue parachute", 0))
    elif "burn_time_s" in node:
        yield "Ignition", 0
    ground, last = _finite(node.get("ground_altitude_m")), altitude[-1]
    # A descent is always followed to the ground, so it records no altitude for it.
    if descent or (ground is not None and last is not None and abs(last - ground) < _LANDED):
        yield "Landing", -1


def _record_tables(details: Mapping[str, Any], units: Mapping[str, str]) -> Iterator[RecordTable]:
    """Lists of records that are not plotted, such as one entry per component."""
    for parent, node in _walk(details):
        for key, rows in node.items():
            if not _is_record_list(rows) or _record_sweep(rows) is not None:
                continue
            names = [k for k, v in rows[0].items() if not isinstance(v, (list, dict))]
            if len(names) < 2:
                continue
            columns = []
            for name in names:
                quantity = describe(name, units)
                columns.append(HeadlineOutput(name=name, unit=quantity.unit, label=quantity.label))
            yield RecordTable(
                name=key,
                label=describe(f"{parent}_{key}" if parent else key, {}).label,
                columns=columns,
                rows=[[_cell(row.get(n)) for n in names] for row in rows[:MAX_TABLE_ROWS]],
                hidden_rows=max(0, len(rows) - MAX_TABLE_ROWS),
            )


def _text_lists(details: Mapping[str, Any]) -> Iterator[tuple[str, list[str]]]:
    """Lists of remarks, such as the assumptions a solver made."""
    for _, node in _walk(details):
        for key, value in node.items():
            if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
                yield key, value


# --------------------------------------------------------------------------- CSV sweeps


def _csv_blocks(folder: Path) -> Iterator[_Block]:
    """Sweeps that a run saved as CSV files. A blank line separates tables in one file."""
    for path in sorted((folder / "artifacts").glob("*.csv")):
        try:
            lines = _csv_rows(path)
        except (UnicodeDecodeError, csv.Error):
            continue
        tables = [list(group) for filled, group in groupby(lines, key=bool) if filled]
        for number, table in enumerate(tables, start=1):
            columns = _table_sweep(table)
            if columns is not None:
                name = path.stem if len(tables) == 1 else f"{path.stem}_{number}"
                yield _Block(name, path.relative_to(folder).as_posix(), columns)


def _table_sweep(table: Sequence[Sequence[str]]) -> dict[str, list[float | None]] | None:
    """Numeric columns of a CSV table, if its rows step through a variable."""
    header, *rows = table
    if len(rows) < MIN_PLOT_ROWS or any(len(row) != len(header) for row in rows):
        return None
    parsed = {name: _numbers([row[i] for row in rows]) for i, name in enumerate(header)}
    columns = {name: values for name, values in parsed.items() if values is not None}
    return columns if len(columns) > 1 and _swept_column(columns) is not None else None


def _numbers(cells: Sequence[str]) -> list[float | None] | None:
    """Parse a CSV column, or return None if it is not numeric."""
    values: list[float | None] = []
    for cell in cells:
        try:
            values.append(_finite(float(cell)) if cell.strip() else None)
        except ValueError:
            return None
    return values


# ------------------------------------------------------------------------------- shared


def _series(block: _Block, units: Mapping[str, str]) -> Series:
    """Label a block's columns for plotting."""
    columns = []
    swept = _swept_column(block.columns)
    for name, values in block.columns.items():
        quantity = describe(name, units)
        if name == swept == "x":
            # Sections along the body, not the points of an outline.
            quantity = Quantity("Distance from the nose", "m")
        columns.append(
            SeriesColumn(name=name, label=quantity.label, unit=quantity.unit, values=values)
        )
    label = describe(block.name, {}).label
    if swept is not None and block.name == "samples":
        against = describe(swept, units).label
        label = f"Against {against if against == 'Mach' else against.lower()}"
    return Series(
        name=block.name,
        label=label,
        source=block.source,
        x=swept,
        columns=columns,
        markers=[SeriesMarker(label=label, x=at) for label, at in block.markers],
        flight=block.flight,
    )


def _swept_column(columns: Mapping[str, Sequence[float | None]]) -> str | None:
    """First column that never decreases: the variable the others depend on.

    A few repeated values are fine: a trajectory repeats the time where a phase ends.
    """
    for name, values in columns.items():
        numbers = [v for v in values if v is not None]
        if len(numbers) < len(values) or any(a > b for a, b in pairwise(numbers)):
            continue
        if len(set(numbers)) > 0.95 * len(numbers):
            return name
    return None


def _without_duplicates(blocks: Sequence[_Block]) -> list[_Block]:
    """Drop a block when an earlier one holds the same rows, for example as a CSV copy."""
    kept: list[_Block] = []
    for block in blocks:
        if not any(_same_rows(block, other) for other in kept):
            kept.append(block)
    return kept


def _same_rows(block: _Block, other: _Block) -> bool:
    """Whether two blocks sweep the same values and share most of their columns.

    Columns are compared by value: a CSV copy often names them differently.
    """
    x, other_x = _swept_column(block.columns), _swept_column(other.columns)
    if x is None or other_x is None:
        return False
    if not _close(block.columns[x], other.columns[other_x]):
        return False
    dependent = [values for name, values in block.columns.items() if name != x]
    shared = [v for v in dependent if any(_close(v, w) for w in other.columns.values())]
    return 2 * len(shared) >= len(dependent)


def _close(a: Sequence[float | None], b: Sequence[float | None]) -> bool:
    return len(a) == len(b) and all(
        p == q or (p is not None and q is not None and math.isclose(p, q, rel_tol=1e-3, abs_tol=1e-9))
        for p, q in zip(a, b, strict=True)
    )


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_record_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(row, dict) for row in value)


def _finite(value: Any) -> float | None:
    """A JSON-safe number: Python writes NaN and infinity, which browsers reject."""
    return float(value) if _is_number(value) and math.isfinite(value) else None


def _cell(value: Any) -> bool | float | str | None:
    if isinstance(value, (bool, str)) or value is None:
        return value
    return _finite(value)


def _folders(root: Path) -> list[Path]:
    """Visible subfolders of a folder that may not exist."""
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "__")))
