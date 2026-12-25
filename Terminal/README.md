# YAADO Terminal

`Terminal/` is YAADO's single entry point: the `yaado` command opens the GUI in the browser, and `yaado -b` runs solvers as a one-liner. This file is for developers; usage is described in [GUIDE.md](GUIDE.md).

## Package Layout

| Path | Role |
|---|---|
| [`cli.py`](cli.py) | `yaado` entry point: starts the browser GUI, or bare mode with `-b`. |
| [`solvers.py`](solvers.py) | UI-free solver catalog, compatibility rules and execution shared by the GUI and bare mode. |
| [`gui/`](gui/) | Browser GUI: the local server and its frontend (see its [README](gui/README.md)). |
| [`Assembly/`](Assembly/) | Vehicle template generation and assembly (see its [README](Assembly/README.md)). |
| [`system_utils.py`](system_utils.py) | Opens files and folders in the operating system's default applications. |

## How It Fits Together

- `cli.py` imports `Terminal.gui.server` only when it starts the GUI, so bare mode does not load it. Keep FastAPI imports out of `cli.py` and `solvers.py`.
- `execute_solver()` in `solvers.py` is the only execution path: bare mode calls it, and the Flight Deck does through `run_stage()`. It checks vehicle compatibility, merges parameter overrides over the catalog defaults, runs the solver and saves its FlightLogs artifacts.
- `SolverParam.parse()` holds the value parsing and bound checks used by the Flight Deck forms and `--set`.
- `FlightLogger` writes `FlightLogs/` relative to the current directory. The GUI reads and writes `Hangar/` and `FlightLogs/` in its workspace: the directory it was started in if that holds a `Hangar/`, else the repository.

## Adding a Solver

Add its `SolverDescriptor` to `REPAIRED_SOLVERS` and its prerequisites to `check_solver_compatibility` in `solvers.py`; it then appears in the Flight Deck and in `yaado -b --list-solvers`. The GUI builds its form, readouts and plots from the parameters, `headline_outputs` and the saved `results.json`, so it needs no change; give a column a better label in `_KNOWN` (`gui/quantities.py`) if its name does not explain itself.

A parameter with `default=None` is optional: blank in the form, `<placeholder>` in `--list-solvers`, and resolved by the solver. A `str` parameter with `choices` (a function of the vehicle returning `Choice(value, label)` entries, e.g. `aero_surface_choices`) is a list in the form. With `preselect=True` a blank is filled with the first entry; otherwise blank stays a choice meaning `placeholder`, and a value not in the list is kept. In bare mode it is plain text that the solver checks.

## Tests

Tests live in `tests/Terminal/`, mirroring this package. They must not write to `FlightLogs/`: logged runs should `monkeypatch.chdir(tmp_path)` first, or run with `enable_logging=False` / `--no-log`.
