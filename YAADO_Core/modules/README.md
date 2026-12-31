# Physics Modules

This directory contains the swappable physics solvers for the YAADO framework. Solvers derive from `BaseAnalysis` and return standard `AnalysisResults` containers.

## Repaired and Verified Methods:

| Submodule | Method / Tool | File | Fidelity | Description |
| :--- | :--- | :--- | :---: | :--- |
| **Flight Dynamics** | `PointMass3DOFBoostAnalysis` | [`flight_dynamics/methods/point_mass_3dof.py`](flight_dynamics/methods/point_mass_3dof.py) | L0 | 3-DOF point-mass rocket boost trajectory simulation, on a constant or a measured thrust curve |
| **Flight Dynamics** | `LandingDispersionAnalysis` | [`flight_dynamics/methods/landing_dispersion.py`](flight_dynamics/methods/landing_dispersion.py) | L0 | Monte Carlo spread of the apogee and landing point of a 3-DOF flight, with a Google Earth map |
| **Flight Dynamics** | `AircraftPerformanceAnalysis` | [`flight_dynamics/methods/aircraft_performance/aircraft_performance.py`](flight_dynamics/methods/aircraft_performance/README.md) | L0 | Stall and highest speed, climb, ceiling, glide, range and endurance of an aircraft with turbojets or electric propellers |
| **Powerplant** | `HeiserPrattCycleAnalysis` | [`powerplant/cycle_methods/heiser_pratt.py`](powerplant/cycle_methods/heiser_pratt.py) | L2 | 1-D two-gas ramjet station cycle with finite nozzle area ratio |
| **Powerplant** | `MattinglyCycleAnalysis` | [`powerplant/cycle_methods/mattingly.py`](powerplant/cycle_methods/mattingly.py) | L2 | Parametric real-ramjet cycle per unit air flow: specific thrust, TSFC and efficiencies vs. Mach |
| **Powerplant** | `GrzywkaNozzleAnalysis` | [`powerplant/cycle_methods/grzywka.py`](powerplant/cycle_methods/grzywka.py) | L2 | Combustor and fully expanded nozzle sizing (throat and exit) with three thrust levels |
| **Powerplant** | `ConicalInletAnalysis` | [`powerplant/inlet_methods/taylor_maccoll.py`](powerplant/inlet_methods/taylor_maccoll.py) | L0 | Single-cone inlet recovery with the Taylor-Maccoll conical shock |
| **Powerplant** | `MultiShockInletAnalysis` | [`powerplant/inlet_methods/wedge.py`](powerplant/inlet_methods/wedge.py) | L0 | Multi-ramp external-compression inlet with the Oswatitsch optimum ramp schedule |
| **Powerplant** | `BatesGrainAnalysis` | [`powerplant/motor_methods/bates.py`](powerplant/motor_methods/bates.py) | L0 | Internal ballistics of a BATES solid grain: chamber pressure, thrust and propellant over the burn |
| **Powerplant** | `SolidMotorPerformanceAnalysis` | [`powerplant/motor_methods/solid_motor.py`](powerplant/motor_methods/solid_motor.py) | L0 | Impulse, thrust and propellant use of the vehicle's solid motor or of a real one from a RASP `.eng` file, and the ideal velocity it gives |
| **Wind Tunnel** | `DragBuildupAnalysis` | [`wind_tunnel/methods/drag_buildup/drag_buildup.py`](wind_tunnel/methods/drag_buildup/README.md) | L0 | Subsonic drag polar of an aircraft, with the drag of every part |
| **Wind Tunnel** | `AVLAnalysis` | [`wind_tunnel/methods/avl/avl_runner.py`](wind_tunnel/methods/avl/avl_runner.py) | L1 | AVL vortex lattice (OptVL) of the body, fins and wings below Mach 0.6: neutral point, static margin, damping and control derivatives, and pictures of the lattice and its loading |
| **Wind Tunnel** | `XFOILAnalysis` | [`wind_tunnel/methods/xfoil/xfoil_runner.py`](wind_tunnel/methods/xfoil/xfoil_runner.py) | L1 | XFOIL viscous section polar of a chosen wing or fin set, with a Reynolds number sweep |
| **Wind Tunnel** | `SU2Analysis` | [`wind_tunnel/methods/su2/su2_runner.py`](wind_tunnel/methods/su2/su2_runner.py) | L2 | SU2 flow (Euler, laminar or RANS) over a Mach and angle-of-attack grid: meshes, runs SU2 and reads drag, skin friction, lift, moment and the aerodynamic center |
| **Wind Tunnel** | `SU2ConfigGeneration` | [`wind_tunnel/methods/su2/su2_config_template.py`](wind_tunnel/methods/su2/su2_config_template.py) | L2 | SU2 configuration decks (Euler, laminar or RANS) for a Mach and angle-of-attack grid (decks only, for running SU2 elsewhere) |
| **Airframe** | `GmshMeshAnalysis` | [`airframe/mesher_methods/gmsh_euler.py`](airframe/mesher_methods/gmsh_euler.py) | L2 | Mesh for inviscid or viscous flow in SU2 format, and a STEP file, built from the vehicle components |
| **Airframe** | `GmshSliceAnalysis` | [`airframe/slicer_methods/gmsh.py`](airframe/slicer_methods/gmsh.py) | L0 | Cross-section areas and radii of a STEP model along the vehicle axis, compared with the vehicle |
| **Airframe** | `InertiaBuildupAnalysis` | [`airframe/mass_methods/inertia_buildup.py`](airframe/mass_methods/inertia_buildup.py) | L0 | Mass, center of gravity and inertia tensor, built up from the parts of the vehicle, at launch, at burnout, with less fuel and without payload |
| **Airframe** | `OpenVSPExporter` | [`airframe/generator_methods/openvsp.py`](airframe/generator_methods/openvsp.py) | L1 | OpenVSP model of the body, fins and wings from the mesher's shape: writes the script, and with OpenVSP installed builds the `.vsp3`, checks its volume and draws it |
| **Stability & Control** | `BarrowmanStabilityAnalysis` | [`stability_control/methods/barrowman/barrowman_stability.py`](stability_control/methods/barrowman/barrowman_stability.py) | L0 | Barrowman CP and static margin of a slender rocket with any number of fin sets |
| **Stability & Control** | `BarrowmanExtendedAnalysis` | [`stability_control/methods/barrowman/barrowman_extended.py`](stability_control/methods/barrowman/barrowman_extended.py) | L0 | Barrowman with Galejs body lift at an angle of attack, and tail-fin span sizing |
| **Stability & Control** | `DatcomStabilityAnalysis` | [`stability_control/methods/datcom/datcom_class_sweep.py`](stability_control/methods/datcom/datcom_class_sweep.py) | L1 | In-house DATCOM-class supersonic build-up of normal force and CP, with wing-tail interference (NACA R-1307) (not a wrapper around USAF Digital DATCOM) |
| **Stability & Control** | `AckeretFinAnalysis` | [`stability_control/methods/ackeret/ackeret_fin_check.py`](stability_control/methods/ackeret/ackeret_fin_check.py) | L0 | Supersonic static margin with Ackeret fins, checked against Barrowman |

## Not Yet Repaired and/or Verified Methods:

| Submodule | Method / Tool | File | Fidelity | Description |
| :--- | :--- | :--- | :---: | :--- |

## Rules for Repair

* **Kill untyped dictionaries; use typed containers**:
  * Do not use untyped dictionaries for internal state or multi-variable returns. Use typed, frozen dataclasses (e.g. `TrajectorySamples`, `TrajectoryMetrics`).
  * Remove dictionary emulation methods (`to_dict`, `from_dict`, `__getitem__`, `get`, `__contains__`) and "backwards compatibility" shims. The framework does not need them; `FlightLogger` / `YaadoJSONEncoder` serializes dataclasses natively via `asdict()`.
  * Do not churn metadata dictionaries in loops. Sweeps and ODE routines should only extract and return the raw numbers or dataclasses needed, avoiding repeated 40-key documentation dict allocations.
  * Strip out filler comments, self-evident docstrings, and essays in comments.

* **Single source of truth & centralized constants**:
  * Import universal physics constants (`G0`, `R_AIR`, `P0_ISA`, etc.) from `YAADO_Core.Foundation.constants`. Do not define loose duplicates at the top of solver files.
  * Use centralized atmosphere models from `YAADO_Core.Foundation.atmosphere` (`isa_atmosphere` for scalar, `isa_atmosphere_array` for vectorized) rather than ad-hoc ISA calculations.
  * Solver-specific default parameters, tolerances, and thresholds belong as class attributes on the analysis class inheriting `BaseAnalysis`.

* **Component resolving (no hardcoded schemas)**:
  * Solvers must operate on generic registry tuples and union types in `ComponentStore` (e.g. `BOOSTER_COMPONENTS` / `AnyBoosterComponent`, `BODY_COMPONENTS` / `AnyBodyComponent`, `AERO_COMPONENTS` / `AnyAeroComponent`).
  * Never hardcode specific leaf classes (like `SolidMotor` or `Fuselage`) in solver resolution logic or type annotations. Subsystem discovery must use `isinstance(comp, SUBSYSTEM_COMPONENTS)`.
  * Never import vehicle schemas from `Hangar/` into `YAADO_Core/`.

* **Strict data contracts & Mypy compliance**:
  * Remove dual-path typing: never accept `T | Mapping[str, Any]` or write `if isinstance(x, dict): ... else: ...` to accommodate loose mock tests. Fix the tests to supply the typed dataclass/model.
  * Remove redundant runtime type casting (e.g. unnecessary `float(...)` or `int(...)` calls in hot ODE loops). If Mypy complains about types, fix the upstream return signatures (e.g. separating scalar vs. vectorized functions).
  * When external libraries require function attributes (like SciPy's `solve_ivp` event callables `terminal` and `direction`), attach them via `setattr()` to satisfy static checkers cleanly.
  * The module must pass `uv run mypy <file>` with zero errors.

* **Logger integration & plotting rules**:
  * Connect `FlightLogger` (`self.logger` from `BaseAnalysis`). Solvers should save artifacts (results JSON, figures, CSVs) via logger methods (`save_json`, `save_figure`, `save_text`).
  * Plotting routines must be headless-safe: create figures with `plt.subplots()`, return the `Figure` object, and never call `plt.show()` unconditionally. Interactive windows must be strictly opt-in (`show_figures: bool = False`).
  * Plot axes must reflect physical constraints (e.g. speed and dynamic pressure clipped at 0.0, altitude lower-bounded at `ground_altitude_m`).
  * Support diskless runs: respect `enable_logging=False` for zero disk I/O in automated sweeps and unit tests.

* **Single entry-point**:
  * No standalone `argparse` blocks, CLI scripts, or runnable `if __name__ == "__main__":` blocks inside solver modules. All execution goes through the analysis class's `execute()` method or the main YAADO CLI (`Terminal/`).

* **Usable from the CLI**:
  * A module counts as repaired only once it can be used through the Flight Deck and `yaado -b`. Follow [Adding a Solver](../../Terminal/README.md#adding-a-solver).

* **Verification on real TOML configurations**:
  * Make sure the method can actually run by testing it on an actual TOML file from `Hangar/examples/` (or via vehicle factory), not just synthetic unit mocks.
  * Ensure the tests of the module pass locally (`uv run pytest --tb=short tests/<path>`), and the full test suite in the CI of the PR.