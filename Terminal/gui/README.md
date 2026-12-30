# Browser GUI

`yaado` starts a local FastAPI server and opens this GUI in the browser. Usage is described in [GUIDE.md](../GUIDE.md#browser-gui); this file is for developers.

## Layout

| Path | Role |
|---|---|
| [`server.py`](server.py) | The API routes, and `serve()`, which `yaado` calls. |
| [`models.py`](models.py) | Pydantic models of every request and response. The frontend's types are generated from them. |
| [`security.py`](security.py) | Token, Host and Origin checks on every request. |
| [`catalog.py`](catalog.py) | Solvers, their readiness and the component schemas as form fields. |
| [`vehicles.py`](vehicles.py) | Reading and writing the TOML files in `Hangar/`. |
| [`shapes.py`](shapes.py) | Triangles of a vehicle for the 3D view, from the core's `outer_shape_from_vehicle`. |
| [`stability.py`](stability.py) | The quick AVL run of the Hangar, where a newer request for the same vehicle stops the older one, and the export of the AVL files. |
| [`runs.py`](runs.py) | Runs one pipeline at a time in a thread, with cancelling and the live log. |
| [`flightlogs.py`](flightlogs.py) | Turns a run folder into metrics, sweeps, tables and notes. |
| [`surfaces.py`](surfaces.py) | Reads `.su2` and `.stl` surfaces, and SU2's surface values. |
| [`quantities.py`](quantities.py) | Labels and units of result columns. |
| [`frontend/`](frontend/) | The page: React and TypeScript, built with Vite. Plots use Plotly, the 3D view Three.js. |
| [`images/`](images/) | Pictures of the GUI for the documentation. |
| [`static/`](static/) | The built page. It is committed, so users need no Node.js. Do not edit it. |

## Working on the Server

The server imports no vehicle and no solver by name: solvers come from `REPAIRED_SOLVERS`, components from the registries in `ComponentStore`. Values cross the API in SI units; the frontend picks kilometers or kilopascals for display.

The server can run solvers and write files, so it listens on `127.0.0.1` only. A request needs the token of this start (in a cookie or the `X-YAADO-Token` header), the right `Host`, and no foreign `Origin`. Only the files in `static/assets/` load without a token. `POST /api/flightlog/open` hands a file to the system's program for it, so it takes only the file types in `_OPENABLE`: a run folder may come from someone else, and must not be able to start a program.

## Working on the Frontend

You need Node.js 22. In `Terminal/gui/frontend/`:

```bash
npm ci
```

Start YAADO, copy the address it prints, and start the development server in a second terminal. Its page reloads when you save a file:

```bash
uv run yaado --no-browser
```

```bash
YAADO_URL='http://127.0.0.1:8765/?token=...' npm run dev
```

| Command | Does |
|---|---|
| `npm run types` | Generates `src/api/schema.d.ts` from the server. Run it after changing `models.py` or a route. |
| `npm test` | Runs the tests. |
| `npm run build` | Checks the types and writes the page to `static/`. |

A running server keeps the page it started with, so that the page and the API always match. Restart it to see a new build.

Commit `schema.d.ts` and `static/` together with the change: CI builds both again and fails if they differ.

The colors of both modes are in `src/theme.ts`. The drawings of solvers and components are in `src/components/icons.tsx`, by solver id and component type; a new solver without one gets the drawing of its discipline. The texts of the hover cards come from the server: a solver's `description`, and the first paragraphs of a component's docstring.

The Hangar's drawing is in `src/scene/`:

| File | Does |
|---|---|
| `planform.ts` | Sections of a wing in meters, to and from the fields of `Wings`. It must agree with `Wings.stations` in Python; its test holds numbers from there. |
| `handles.ts` | The points that can be dragged, and what a move changes. |
| `sheet.ts` | Outlines of the parts and the layout of the three views. |
| `Drawing.tsx` | Draws the sheet and handles the pointer and the keys. |

Do not write types for API data by hand; import them from `src/api/client.ts`.

## Tests

The server's tests are in `tests/Terminal/gui/` and write only below `tmp_path`. The frontend's tests are next to its sources (`*.test.ts`, `*.test.tsx`).
