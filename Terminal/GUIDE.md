# YAADO Guide

YAADO runs in two ways: in the browser, for building vehicles and exploring results; and as a one-line bare mode for scripts and batch jobs.

## Browser GUI

Run from the repository root:

```bash
uv run yaado
```

(or plain `yaado` with the project's virtual environment activated). The page opens in your browser. Keep the terminal open while you work, and press `Ctrl+C` there to stop YAADO; a solver that is still running is cancelled. After you update YAADO, stop it and start it again.

> [!IMPORTANT]
> YAADO keeps your vehicles in `Hangar/` and your runs in `FlightLogs/` of the folder you start it in, so always start it from the same one. In a folder without a `Hangar/`, it uses those of the repository.

![The Flight Deck in the browser: solvers on the left, the results in the middle, saved runs on the right](gui/images/flight-deck-dark.png)

- **Main**: all vehicles and saved runs, a preview of the one you pick, and every analysis that YAADO offers. Click an analysis to open it in the Flight Deck.
- **Hangar**: build a vehicle. The reference examples are read-only: use **Copy to edit** to start from one.
- **Flight Deck**: pick a solver, set its parameters and run it, or line up several in the analysis pipeline. A solver that cannot run on the vehicle says what is missing. Each stage of the pipeline shows the values you changed. Click a stage to change more of them, or to run it alone with **Run stage**; **Done** goes back to the solver.

Change the vehicle with its name at the top. Point at a solver or a component to read what it does.

In the Hangar:

- To add a component, click **Add** or drag it from the Component Store onto the vehicle. Fins and wings land where you drop them.
- To select a component, click it in the drawing, in the 3D view or in the list. `Ctrl`+click selects several, to remove them together.
- To move selected fins, wings or the center of gravity, drag them along the body.
- Values are saved as you type. A wrong value is marked and not saved.
- The nose of a body is as wide as the body. For a narrower or wider nose, set **Nose diameter** and **Transition length**, the length of the cone between the two.
- The tail of a body is a straight cone from **Tail length** and **Tail diameter**. Set **Tail type** to `smooth` for a tail without a corner, and **Tail rise** to lift its end, as airplanes need for takeoff.
- Control surfaces of one wing can touch but not overlap. For a trim tab on an aileron, elevator or rudder, choose the function `tab`.
- **Undo** and **Redo** step through every change of the vehicle since you opened it.

### Building an Airplane

![An airplane in the Hangar: three views, its stability, and the sections of the wing](gui/images/hangar-builder.png)

1. Click **New** and choose **Airplane** to start from a body, a wing, a tailplane and a fin that fit each other. In an empty vehicle, add the **Airplane parts** from the Component Store: they are sized to the body that is there.
2. Click a wing in the drawing and drag its points. Squares move the leading edge, circles the trailing edge, and diamonds the height. The size is shown while you drag. Hold `Shift` to keep to one direction, and press `Esc` to cancel. The arrow keys move the point that has the focus.
3. For exact sizes, type them in the table of **sections**. **Add section** splits the longest part of the wing. Move the new section to make a cranked wing, or give it a dihedral of 80 for a winglet.
4. Read **Stability** beside the drawing. AVL runs again after every change and gives the neutral point, the static margin and the derivatives. Values that make the airplane unstable are marked.
5. Click **Run and save in Flight Deck** for the full AVL run with its plots and files. **Export AVL files** downloads the `.avl` file with its airfoils and bodies, to use in AVL outside YAADO.

To zoom into the drawing, click it first and use the wheel. **Whole sheet** goes back.

The stability values are for Mach 0.3 and hold for small angles. AVL has no viscous drag and no stall, see its [README](../YAADO_Core/modules/wind_tunnel/methods/avl/README.md).

### Reading the Results

The results of a run have a slider: move it to read every quantity at that time, Mach number or angle of attack, or drag the line in any plot. A click in a plot moves it there. Drag beside the line to zoom. Double-click the plot or press `Space` to go back. Meshes open in 3D, and an SU2 run colors the surface by its pressure coefficient. In 3D, drag to turn; click the view first to zoom with the wheel.

**Play** replays a flight, from a countdown to the last sample, at 1, 5 or 10 times real time. The plots draw as it plays, and the events light up when they happen: ignition, burnout, max q, apogee, parachutes and landing. Click an event to go to it. A run of Point-Mass 3-DOF Boost ends at burnout unless you set **Stop at Burnout** to no. A run of Parachute Descent starts at the apogee.

![Replay of a flight](gui/images/flight-replay.gif)

Click a file of a run to see it, copy it, or open it with the program your computer uses for that type of file (**Open in system viewer**). The full path of every vehicle, run and file is shown with a **Copy path** button.

Runs go on in the background, one at a time. **Cancel** stops XFOIL, Gmsh and SU2 at once; the other solvers stop when their calculation ends. A cancelled solver saves no run, and the rest of the pipeline is skipped.

| Key | Action |
|---|---|
| `m`, `h`, `f` | Open Main, Hangar or Flight Deck |
| `r` | Run the solver |
| `a`, `x`, `c` | Add to the pipeline, run it, clear it |
| `k` | Cancel the run |
| `p` | Play or pause a flight |
| `Space` | Show all data again in zoomed plots |
| `Delete` | Remove the selected components in the Hangar, or the open stage of the pipeline |
| `Ctrl+Z`, `Ctrl+Shift+Z` | Undo and redo a change of the vehicle |
| `Esc` | Clear the selection, or close the open stage |
| `d` | Switch between dark and light mode |

| Option | Effect |
|---|---|
| `--port N` | Listen on this port instead of the first free one from 8765 on. |
| `--no-browser` | Print the address without opening it. |

The page is only for your computer: YAADO listens on `127.0.0.1`, and the address holds a secret token that is new at every start. To use YAADO on another machine, forward the port with SSH and open the printed address on your side:

```bash
ssh -L 8765:127.0.0.1:8765 user@machine
```

## Bare Mode (`-b`)

`yaado -b` runs a single solver in one line, with no prompts and no GUI. Results and FlightLogs artifacts are identical to a Flight Deck run.

```bash
# List solvers, their parameters, defaults and units
yaado -b --list-solvers

# Run a solver; prints headline outputs and the FlightLogs run directory
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver point_mass_3dof_boost

# Override parameters and print machine-readable JSON instead
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver point_mass_3dof_boost \
         --set launch_angle_deg=45 --set stop_at_burnout=false --json

# Chance of a 4300 m apogee and the landing area, from 500 flights with random scatter
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver landing_dispersion \
         --set required_apogee_m=4300 --set latitude_deg=52.0 --set longitude_deg=19.0

# Ramjet cycle: Mach, combustor temperature and mass flow come from the vehicle unless set
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver heiser_pratt_cycle \
         --set altitude_m=12000 --set eta_inlet=0.8

# Real motor from a RASP .eng file: its impulse and thrust, then a full flight on its thrust curve
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver solid_motor \
         --set motor_file=Hangar/examples/motors/Cesaroni_O25000.eng
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver point_mass_3dof_boost \
         --set motor_file=Hangar/examples/motors/Cesaroni_O25000.eng --set stop_at_burnout=false

# Parametric cycle per unit air flow: specific thrust, TSFC and efficiencies at Mach 3
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver mattingly_cycle --set mach=3 --set tt4=2200

# Nozzle throat and exit sized for full expansion, for a 0.05 m^2 inlet capture area
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver grzywka_nozzle --set capture_area=0.05

# Inlet recovery of a 21 deg conical spike at the ramjet's design Mach
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver conical_inlet --set cone_half_angle_deg=21

# Multi-ramp inlet: optimum 4-ramp schedule, or given ramp angles as a comma list
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver multi_shock_inlet --set n_oblique_shocks=4
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver multi_shock_inlet --set deflections_deg=8,9,10

# Static stability: static margin at Mach 0.5 with the burnout CG
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver barrowman_stability \
         --set mach=0.5 --set cg_from_nose=2.2

# Body lift at 8 deg angle of attack, and the tail-fin span that meets the required margin
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver barrowman_extended \
         --set alpha_deg=8

# Mass, center of gravity and inertia of the parts, at launch and at burnout; writes a mass_properties.toml
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver inertia_buildup

# Aircraft: drag of every part, then speeds, climb, range and endurance with 30 % of the energy left
yaado -b --vehicle Hangar/examples/VELIS_ELECTRO/VELIS_ELECTRO.toml --solver drag_buildup --set velocity=46.3
yaado -b --vehicle Hangar/examples/VELIS_ELECTRO/VELIS_ELECTRO.toml --solver aircraft_performance \
         --set cl_max=1.47 --set cruise_speed=46.3 --set energy_reserve=0.3

# Supersonic static margin (DATCOM-class build-up) at Mach 2.5
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver datcom_class_stability --set mach=2.5

# Supersonic cross-check: Ackeret fins against Barrowman at Mach 2.5
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver ackeret_fin_check --set mach=2.5

# XFOIL section polar of one surface; fins need an airfoil
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver xfoil_polar \
         --set surface=planar_equivalent --set mach=0.3
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver xfoil_polar \
         --set surface=aft_control_fins --set airfoil=NACA0010 --set alpha_end_deg=20

# SU2 decks for a 3 x 3 Mach and angle-of-attack grid at 10 km
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver su2_decks \
         --set flow_model=euler --set mach_list=0.8,1.5,2.5 --set alpha_list_deg=-2,0,4 --set altitude_m=10000

# SU2 Euler flow: mesh the vehicle, run SU2 at two angles of attack, read the forces back
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver su2 --set flow_model=euler \
         --set mach_list=2.5 --set alpha_list_deg=0,4 --set cells_per_diameter=12

# SU2 turbulent flow (RANS), which adds the skin friction; far slower than Euler
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver su2 \
         --set flow_model=rans --set turbulence_model=sa --set mach_list=2 --set alpha_list_deg=0

# Mesh of the vehicle for SU2, and a STEP file of it; the second one with boundary-layer cells
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver gmsh_euler_mesh \
         --set cells_per_diameter=12 --set fin_thickness_ratio=0.05
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver gmsh_euler_mesh \
         --set cells_per_diameter=12 --set boundary_layers=true --set mach=2

# Cross-sections of a STEP model, compared with the vehicle
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver gmsh_step_slicer \
         --set step_file=Hangar/geometry/airframe.step --set axis=x
```

| Option | Effect |
|---|---|
| `--vehicle TOML` | Vehicle configuration file to analyze. |
| `--solver ID` | Solver to run (see `--list-solvers`). |
| `--set NAME=VALUE` | Override a solver parameter, in the unit listed by `--list-solvers`. Repeatable. Defaults in `<angle brackets>` come from the vehicle or fuel, and `<required>` ones must be set. |
| `--json` | Print all scalar results, units, parameters and the run directory as JSON. |
| `--no-log` | Write nothing to `FlightLogs/`. |
| `--no-sweep` | Skip the parameter sweep (and its figure and CSV) saved with logged runs. |
| `--list-solvers` | List the solver catalog, then exit. |

For a real motor, put its RASP `.eng` file, for example from [thrustcurve.org](https://www.thrustcurve.org), anywhere in `Hangar/`. The 3-DOF flight, the parachute descent, the landing dispersion, the launch angle optimizer and the solid motor analysis then offer it as **Motor File**. A saved BATES grain run holds a `motor.eng` too, so you can fly the motor you designed. The launch mass stays the `total_mass` of the vehicle, so it must include the motor (see the [module README](../YAADO_Core/modules/powerplant/motor_methods/README.md#real-motors-and-thrust-curves)).

The ramjet's `fuel_type` sets the heating value (kerosene, JP-10, hydrogen, methane, propane or ethanol), and its `inlet` table holds the capture area, spike and ramps that the inlet and cycle solvers read (see the [module README](../YAADO_Core/modules/powerplant/cycle_methods/README.md#fuels)).

For the ramjet cycle, set real losses on the engine in the vehicle TOML (see the [module README](../YAADO_Core/modules/powerplant/cycle_methods/README.md)). `--set` overrides them, and the run warns about each loss that falls back to a placeholder.

For an aircraft, mark the main wing with `is_reference = true` and give every wing, fin and body its position (see [Describing an Aircraft](../YAADO_Core/ComponentStore/README.md#describing-an-aircraft)). AVL, the drag buildup and the performance then use its area, mean chord and span. The trajectory solvers are for rockets with a solid motor; an aircraft flies in **Aircraft Performance** (see the [module README](../YAADO_Core/modules/flight_dynamics/methods/aircraft_performance/README.md)).

For the XFOIL polar, pick the wing or fin set with `--set surface=NAME`, unless the vehicle has only one. The `xfoil` executable must be on `PATH`; on Ubuntu and Debian the packaged build needs a wrapper (see the [module README](../YAADO_Core/modules/wind_tunnel/methods/xfoil/README.md#installing-xfoil)).

For SU2, `SU2_CFD` must be on `PATH` (see [Installing SU2](../YAADO_Core/modules/wind_tunnel/methods/su2/README.md#installing-su2)). Every run needs a `flow_model`, because each one answers a different question (see [Flow models](../YAADO_Core/modules/wind_tunnel/methods/su2/README.md#flow-models)). An Euler case takes from seconds to minutes, a RANS case of a whole vehicle half an hour or more; pick a mesh saved by the mesher with `mesh_file` to skip meshing again.

For the mesh, give each wing its position with `root_le_from_nose`, and fins an `airfoil` or a `thickness_ratio`, in the vehicle TOML (see the [module README](../YAADO_Core/modules/airframe/mesher_methods/README.md)). An unplaced wing is left out, and fins without a thickness get `fin_thickness_ratio`; the run says so. The SU2 decks pick a half or full model as the mesher does (`domain=auto`); set `domain` if your mesh was made otherwise.

For the STEP slicer, put the CAD model in `Hangar/geometry` or any other `Hangar` folder, exported as solid bodies (see the [module README](../YAADO_Core/modules/airframe/slicer_methods/README.md)).

For static stability, give each fin set its position with `root_le_from_nose` in the vehicle TOML (see the [module README](../YAADO_Core/modules/stability_control/methods/barrowman/README.md)). A single fin set without it is placed flush with the aft end of the body, and the run says so.

Logged runs are saved to `FlightLogs/<vehicle>/<solver>_<timestamp>/` under the current directory. Exit status is `0` on success, `1` if the vehicle cannot be loaded or the solver fails, and `2` for invalid arguments. Errors go to stderr, so stdout stays clean for piping.
