# YAADO Terminal

`Terminal/` is YAADO's single entry point: the `yaado` command opens the GUI in the browser, `yaado tui` the Textual cockpit, and `yaado -b` runs solvers as a one-liner. This file is for developers; usage is described in [GUIDE.md](GUIDE.md).

## Package Layout

| Path | Role |
|---|---|
| [`cli.py`](cli.py) | `yaado` entry point: starts the browser GUI, the cockpit with `tui`, or bare mode with `-b`. |
| [`solvers.py`](solvers.py) | UI-free solver catalog, compatibility rules and execution shared by both GUIs and bare mode. |
| [`gui/`](gui/) | Browser GUI: the local server and its frontend (see its [README](gui/README.md)). |
| [`app.py`](app.py) | Textual application: tab navigation, global keys and the active vehicle. |
| [`screens/`](screens/) | The Main, Hangar and Flight Deck tab views. |
| [`widgets/`](widgets/) | Reusable widgets: vehicle and FlightLogs trees, Component Store, parameter forms, modals, previews. |
| [`Assembly/`](Assembly/) | Vehicle template generation and assembly (see its [README](Assembly/README.md)). |
| [`formatting.py`](formatting.py) | Compact value, unit and aerospace-symbol formatting for labels. |
| [`system_utils.py`](system_utils.py) | Opens files and folders in the operating system's default applications. |
| [`theme.tcss`](theme.tcss) | Textual stylesheet. |

## How It Fits Together

- `cli.py` imports `Terminal.gui.server` and `Terminal.app` only when they are started, so bare mode loads neither. Keep FastAPI, Textual and `rich` imports out of `cli.py` and `solvers.py`.
- `execute_solver()` in `solvers.py` is the only execution path: bare mode calls it, and both Flight Decks do through `run_stage()`. It checks vehicle compatibility, merges parameter overrides over the catalog defaults, runs the solver and saves its FlightLogs artifacts.
- `SolverParam.parse()` holds the value parsing and bound checks used by the Flight Deck forms and `--set`.
- `FlightLogger` and `HangarView` write `FlightLogs/` and `Hangar/` relative to the current directory, while the vehicle and FlightLogs trees resolve them from the repository root.

## Adding a Solver

Add its `SolverDescriptor` to `REPAIRED_SOLVERS` and its prerequisites to `check_solver_compatibility` in `solvers.py`; it then appears in both Flight Decks and in `yaado -b --list-solvers`. The browser GUI builds its form, readouts and plots from the parameters, `headline_outputs` and the saved `results.json`, so it needs no change; give a column a better label in `_KNOWN` (`gui/quantities.py`) if its name does not explain itself.

Give its run name a display name in `ANALYSIS_DISPLAY_NAMES` (`widgets/flightlog_preview.py`) and `ANALYSIS_NAMES` (`widgets/flightlogs_tree.py`). A parameter with `default=None` is optional: blank in the form, `<placeholder>` in `--list-solvers`, and resolved by the solver. A `str` parameter with `choices` (a function of the vehicle returning `Choice(value, label)` entries, e.g. `aero_surface_choices`) is a list in the form. With `preselect=True` a blank is filled with the first entry; otherwise blank stays a choice meaning `placeholder`, and a value not in the list is kept. In bare mode it is plain text that the solver checks.

## Tests

Tests live in `tests/Terminal/`, mirroring this package. They must not write to `FlightLogs/`: logged runs should `monkeypatch.chdir(tmp_path)` first, or run with `enable_logging=False` / `--no-log`.
