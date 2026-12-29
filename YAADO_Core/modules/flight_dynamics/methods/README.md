# 3-DOF Point-Mass Boost Trajectory Analysis

* **Method Class**: `PointMass3DOFBoostAnalysis` (inherits `BaseAnalysis`)
* **Orchestration Function**: `run_boost_study()`
* **Fidelity**: Level 0 (Analytical / ODE integration)
* **Status**: Repaired and Verified

This module simulates the 2D vertical-plane trajectory (range $`x`$, altitude $`h`$, and velocity components $`v_x, v_h`$) of a rocket booster stage from launch rail release through motor burnout or full unpowered coast to ground impact.

## Physical & Mathematical Model

### 1. Equations of Motion
Point-mass equations in the vertical launch plane:
```math
\frac{dx}{dt} = v_x, \quad \frac{dh}{dt} = v_h
```
```math
\frac{dv_x}{dt} = \frac{T_x - D \cdot u_x}{m(t)}, \quad \frac{dv_h}{dt} = \frac{T_h - D \cdot u_h}{m(t)} - g_0
```

where:
* $`(u_x, u_h) = (v_{rel,x} / V_{rel}, v_h / V_{rel})`$ is the unit vector of the velocity relative to the air, $`\vec{v}_{rel} = (v_x - v_w(h), v_h)`$ (see 1a).
* $`T(t) = \dot{m} \cdot g_0 \cdot I_{sp}(h)`$ is the altitude-compensated thrust during motor burn ($`t \le t_{burn}`$), or the thrust curve of a motor file (see 1c). Its direction is the launch angle $`\theta_{launch}`$ by default (see 1b).
* $`D = \frac{1}{2} \rho(h) V_{rel}^2 C_D(M_{rel}) A_{ref}`$ is aerodynamic drag opposing the relative velocity. Speed, Mach number and dynamic pressure use $`\vec{v}_{rel}`$.
* $`m(t)`$ decreases linearly from `launch_mass` to dry burnout mass over `burn_time`. With a motor file, it decreases in proportion to the impulse.

### 1a. Wind (optional)

The model is planar, so the wind is a signed horizontal component along $`+x`$: positive is a tailwind, negative a headwind. Crosswind is not modelled. The profile is a power law over the height above the ground plane:

```math
v_w(h) = v_{ref} \left(\frac{h - h_{ground}}{h_{ref}}\right)^{\alpha}
```

| Setting (`setup()` / `BoosterParams`) | Default | Meaning |
| :--- | :---: | :--- |
| `wind_speed_ms` | 0 | $`v_{ref}`$ [m/s]; 0 switches the wind off exactly. |
| `wind_ref_height_m` | 10 | $`h_{ref}`$ [m]. |
| `wind_shear_exponent` | 0 | $`\alpha`$; 0 gives a constant wind. |

The wind effect shows in `flight_range`, `apogee_altitude` and the burnout state.

### 1b. Launch rail and thrust direction (optional)

| Setting | Default | Meaning |
| :--- | :---: | :--- |
| `rail_length_m` | 0 (no rail) | While the distance from the launch point is below this length, the motion is constrained to the rail at $`\theta_{launch}`$: $`dv/dt = (T - D_{\parallel})/m - g_0 \sin\theta_{launch}`$. The vehicle cannot slide back down the rail. |
| `thrust_direction` | `"fixed"` | After the rail: `"fixed"` keeps $`\theta_{launch}`$; `"gravity_turn"` aligns thrust with the velocity relative to the air (a stable vehicle weathercocks into the wind), $`\theta = \operatorname{atan2}(v_h, v_x - v_w(h))`$, which is $`\operatorname{atan2}(v_h, v_x)`$ without wind; `"pitch_schedule"` changes $`\theta`$ with a smoothstep from $`\theta_{launch}`$ at `pitch_over_time_s` (before burnout) to `burnout_elevation_deg` at burnout. |
| `pitch_over_time_s` | 0 | Start of the pitch schedule [s]. |
| `burnout_elevation_deg` | none | Required for `"pitch_schedule"`. |

With a rail, the results report `rail_departure_time`, `rail_departure_velocity` and `left_rail` (false if the vehicle never reached the end of the rail). With the defaults (no wind, no rail, `"fixed"`) the trajectory is identical to the earlier fixed-angle model.

### 1c. Real thrust curve (optional)

`motor_file` flies the vehicle on the thrust curve of a RASP `.eng` file, for example a commercial motor from thrustcurve.org or the `motor.eng` of a BATES grain run (see the [motor README](../../powerplant/motor_methods/README.md#real-motors-and-thrust-curves)). The vehicle then needs no motor of its own.

* The thrust is linear between the points of the file. The Isp is constant over the burn and over the altitude, because the file has no vacuum Isp.
* The launch mass stays `mass_properties.total_mass`, so it must include this motor. The run repeats this as a warning.
* The vehicle stands still until the thrust lifts it.
* A motor whose peak thrust cannot lift the vehicle, or whose propellant weighs more than the vehicle, is refused before the flight.

![Flight of a 58 g rocket on the measured curve of the Estes C6 and on its mean thrust](images/real_motor_flight.png)

The picture shows a 58 g rocket on the measured curve of the Estes C6 (apogee 575.0 m) and on a `SolidMotor` with the same impulse and burn time at constant thrust (571.0 m). A separate RK4 integration with 0.5 ms steps gives the same 575.0 m.

### 2. Environment & Atmosphere
Atmospheric conditions ($`\rho, p, T, a`$) are evaluated via the centralized standard atmosphere in [`YAADO_Core.Foundation.atmosphere`](../../Foundation/atmosphere.py) (`isa_atmosphere` for scalar ODE steps, `isa_atmosphere_array` for vectorized trajectory postprocessing). The model supports launch sites above sea level or in terrain depressions below sea level ($`h_{ground} \lt 0`$).

### 3. Aerodynamics Build-Up
Drag coefficient $`C_D(M)`$ uses a piecewise Mach build-up:
* **Subsonic** ($`M \lt M_{transonic}`$): constant body base/skin drag $`C_{D,sub}`$.
* **Transonic** ($`M_{transonic} \le M \lt M_{supersonic}`$): linearly interpolated drag rise to $`C_{D,trans}`$.
* **Supersonic** ($`M \ge M_{supersonic}`$): supersonic wave drag $`C_{D,sup}`$ plus fin wave drag per fin, as below.

```math
C_{D,total} = C_{D,body}(M) + N_{fins} \cdot C_{D,wave/fin}
```

## Assumptions & Limitations

* **Point-mass model**: Rotational degrees of freedom, moments of inertia, and attitude dynamics are neglected.
* **Thrust elevation**: By default thrust is aligned with the fixed launch angle $`\theta_{launch}`$ without active pitch programming or TVC, and the trajectory arcs over under gravity. A gravity turn or a pitch schedule can be selected after the rail (see 1b). There is no thrust vectoring or attitude dynamics.
* **Zero-lift flight**: Angle of attack is assumed near zero ($`\alpha \approx 0`$). Aerodynamic lift forces are neglected. Valid for high launch rail angles (e.g. 80°–85°).

## Vehicle Component Resolution

The solver extracts all physical parameters from a declarative `BaseVehicleConfig` via [`ComponentStore`](../../ComponentStore/__init__.py) registries:
* **Booster Motor**: Auto-discovered from `vehicle.propulsion` matching `BOOSTER_COMPONENTS` (e.g. `SolidMotor`). Provides `propellant_mass`, `burn_time`, `isp_sl`, and `isp_vacuum`.
* **Airframe Body**: Auto-discovered from `vehicle.bodies` matching `BODY_COMPONENTS`. Provides `diameter` for reference area $`A_{ref} = \frac{\pi}{4} d_{ref}^2`$.
* **Aero Surfaces (Fins)**: Auto-discovered from `vehicle.aero_surfaces` matching `AERO_COMPONENTS` (e.g. `Fins`). Provides fin count for wave drag.
* **Mass**: Reads `vehicle.mass_properties.total_mass`.

*Disambiguation*: If the vehicle defines multiple components in a subsystem (e.g., booster motor + sustainer ramjet, or wings + aft fins), pass `motor_name`, `body_name`, or `fins_name` explicitly.

## Simulation Modes

| Mode | `stop_at_burnout` | Description |
| :--- | :---: | :--- |
| **Boost Phase** (default) | `True` | Integrates strictly from ignition to motor burnout ($`t = t_{burn}`$). Returns burnout velocity, Mach, altitude, range, and max dynamic pressure. |
| **Full Flight** | `False` | Continues integration past burnout through unpowered ballistic coast until apogee and ground impact ($`h \le h_{ground}`$). Returns apogee altitude/time, total flight range, total duration, and impact speed. |

## Output Data Structure

The analysis returns a standardized `AnalysisResults` container:
* **`results.data`**: SI scalar outputs accessible via dictionary key indexing (`results["burnout_mach"]`):
  * `burnout_time`, `burnout_velocity`, `burnout_mach`, `burnout_altitude`, `range_at_burnout`
  * `q_max` (maximum dynamic pressure in Pa)
  * `apogee_altitude`, `apogee_time`, `apogee_range` (when `stop_at_burnout=False`)
  * `flight_time`, `flight_range`, `impact_velocity` (when `stop_at_burnout=False`)
* **`results.metadata`**: Rich metadata containing:
  * `_boost_samples`: Frozen [`TrajectorySamples`](point_mass_3dof.py) dataclass for the powered boost phase (typed NumPy arrays: `t_s`, `x_m`, `h_m`, `v_ms`, `mach`, `q_pa`, `thrust_n`, `mass_kg`).
  * `_samples`: Frozen `TrajectorySamples` dataclass for the complete flight.
  * Model documentation, warnings, ground impact flags.

## Generated Artifacts (Disk Logging)

When `enable_logging=True`, `FlightLogger` writes artifacts to `FlightLogs/PointMass3DOFBoostAnalysis_<timestamp>/`:
* `results.json`: Complete scalar metrics and serialized dense trajectory samples.
* `summary.csv`: Key scalar metrics in CSV format.
* `boost_phase.png`: 2x2 multi-panel plot ($`V(t)`$, $`h(t)`$, $`M(t)`$, $`q(t)`$) for the boost phase.
* `full_flight.png`: Full boost + coast trajectory to apogee and impact (when `stop_at_burnout=False`).
* `launch_angle_sweep.csv` & `launch_angle_sweep.png`: Burnout Mach, burnout altitude, and apogee sensitivity across launch angles.

## Usage Examples

### 1. High-Level Study Runner (`run_boost_study`)

Runs the baseline trajectory, sensitivity sweep, generates all plots, and saves disk artifacts:

```python
from pathlib import Path
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig
from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import run_boost_study

# 1. Load vehicle configuration
config_path = Path("Hangar/examples/ALVRJ/ALVRJ.toml")
vehicle = BaseVehicleConfig.from_toml(config_path)

# 2. Run study (ALVRJ defines both strakes and fins, so fins_name is explicit)
results = run_boost_study(
    vehicle,
    fins_name="aft_control_fins",
    launch_angle_deg=83.0,
    altitude_m=0.0,
    stop_at_burnout=False,
    enable_logging=True,
    show_figures=False,
)

# 3. Access scalar outputs (canonical SI floats)
print(f"Burnout velocity: {results['burnout_velocity']:.1f} m/s (Mach {results['burnout_mach']:.2f})")
print(f"Burnout altitude: {results['burnout_altitude']:.1f} m")
print(f"Max dynamic pressure: {results['q_max']:.0f} Pa")
print(f"Apogee altitude:  {results['apogee_altitude']:.1f} m")
print(f"Total range:      {results['flight_range']:.1f} m")

# 4. Access dense trajectory samples directly
samples = results.metadata["_boost_samples"]
print(f"Recorded {len(samples.t_s)} boost telemetry points.")
```

### 2. Standard Framework Analysis (`PointMass3DOFBoostAnalysis`)

Direct workflow integration via the `BaseAnalysis` interface:

```python
from YAADO_Core.modules.flight_dynamics.methods.point_mass_3dof import PointMass3DOFBoostAnalysis

analysis = PointMass3DOFBoostAnalysis()
analysis.setup(
    vehicle,
    launch_angle_deg=83.0,
    altitude_m=0.0,
    fins_name="aft_control_fins",
    stop_at_burnout=True,
    enable_logging=False,  # Zero disk I/O for fast optimization / sweeps
)
results = analysis.execute()
```

## Parachute Descent

* **Method class**: `ParachuteDescentAnalysis` in [`parachute_descent.py`](parachute_descent.py)
* **Fidelity**: Level 0 (planar point mass)
* **Status**: New. Runs from the Flight Deck and bare mode as the solver "Parachute Descent".

This analysis starts at the apogee of a full 3-DOF flight (`stop_at_burnout=False`) and does not change `boost_dynamics()`. The vehicle has its burnout mass. The drogue opens at apogee and the main opens at `main_deployment_altitude` above the ground. Both open instantly: there is no opening-shock or inflation model. The horizontal speed at apogee is the start speed, and drag opposes the velocity relative to the air with the ISA density (no wind).

```math
m\,\dot{\vec{v}} = -\tfrac{1}{2}\rho(h)\,\lVert\vec{v}\rVert\,C_d A\,\vec{v} + m\vec{g}
```

Inputs are the frozen `ParachuteConfig` (drag coefficient and diameter of the drogue and of the main, the main deployment altitude, and an optional landing-speed limit that you give; no limit is hardcoded). Outputs in `ParachuteDescentResults`: the speed under the drogue (just before the main opens) and under the main (at touchdown), the time from apogee to landing, `landing_x`, the peak drag deceleration (at main opening), and `landing_speed_within_limit` (`None` without a limit).

**Flight Deck and bare mode:** the solver "Parachute Descent" flies the vehicle to apogee first and takes the parachute values as scalar options (`drogue_cd`, `drogue_diameter_m`, `drogue_speed_target_ms`, `main_cd`, `main_diameter_m`, `landing_speed_target_ms`, `main_deployment_altitude_m`, `descent_speed_limit_ms`). A blank `drogue_diameter_m` sizes the drogue for `drogue_speed_target_ms` at the main deployment altitude, and a blank `main_diameter_m` sizes the main for `landing_speed_target_ms`, so the defaults stay sensible for any vehicle mass. The defaults are starting points, not recommendations. Example: `yaado -b --vehicle <toml> --solver parachute_descent --set main_deployment_altitude_m=400`.

Two helpers use the steady-descent balance $`v = \sqrt{2 m g / (\rho C_d A)}`$:

* `steady_descent_speed(mass, cd, diameter, altitude)`
* `size_main_diameter(mass, target_speed, cd, altitude)`, $`D = \sqrt{8 m g / (\pi \rho C_d v^2)}`$. Use the landing altitude to size for the landing speed.

`plot_descent(samples)` plots $`h(t)`$ and $`v(t)`$.

```python
flight_analysis = PointMass3DOFBoostAnalysis()
flight_analysis.setup(vehicle, stop_at_burnout=False)
flight = flight_analysis.execute()

chutes = ParachuteConfig(
    drogue_cd=1.5, drogue_diameter=0.6,
    main_cd=2.2, main_diameter=size_main_diameter(12.0, 6.0, 2.2),
    main_deployment_altitude=300.0, descent_speed_limit=7.0,
)
analysis = ParachuteDescentAnalysis()
analysis.setup(vehicle, flight=flight, parachutes=chutes)
descent = analysis.execute()
```

Limits: no wind drift (see #72), no opening shock, no recovery component in the schema.

## Landing Dispersion

* **Method class**: `LandingDispersionAnalysis` in [`landing_dispersion.py`](landing_dispersion.py)
* **Fidelity**: Level 0 (Monte Carlo over the 3-DOF flight and the parachute descent)
* **Status**: Verified. Runs from the Flight Deck and bare mode as "Landing Dispersion" (`landing_dispersion`).

A real flight never matches its inputs exactly. This analysis flies the vehicle `n_runs` times, each time with random scatter around the given inputs, and answers two questions: how likely is the required apogee, and where can the vehicle land?

```bash
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver landing_dispersion \
         --set required_apogee_m=4300 --set launch_azimuth_deg=60 \
         --set latitude_deg=52.0 --set longitude_deg=19.0
```

### Scatter

Every input has its own normal distribution around its nominal value. Give the standard deviations:

| Scatter in | Setting | Default |
| :--- | :--- | :--- |
| Launch mass | `launch_mass_sigma_percent` | 1% |
| Propellant mass; the dry mass stays | `propellant_mass_sigma_percent` | 1% |
| Specific impulse, at sea level and in vacuum alike | `isp_sigma_percent` | 1% |
| All drag coefficients of the body and fins, by one factor | `drag_sigma_percent` | 10% |
| Launch elevation | `launch_angle_sigma_deg` | 1° |
| Launch azimuth | `launch_azimuth_sigma_deg` | 2° |
| Wind along the flight direction | `wind_speed_sigma_ms` | 0 m/s |

The defaults are assumptions, not measurements: replace them with what you know about your motor, scales and launch rail. Inputs that cannot exist, such as a negative mass, are drawn again. The same `seed` always gives the same flights.

`recovery=parachute` adds the drogue and main parachute of the [descent analysis](#parachute-descent), with the same options and sizing.

`motor_file` flies on the thrust curve of a real motor (see 1c). Every flight keeps the shape and burn time of the curve; its thrust follows the scattered propellant mass and specific impulse.

### From the flight to the map

The flight is planar: a downrange distance $`r`$ in the direction of the azimuth $`\psi`$, clockwise from north. Close to the launch site at latitude $`\phi_0`$ the ground is taken as flat, and the radii of curvature of the WGS 84 ellipsoid, $`R_M`$ along the meridian and $`R_N`$ across it, turn the distance into degrees:

```math
\Delta \phi = \frac{r \cos\psi}{R_M}, \qquad \Delta \lambda = \frac{r \sin\psi}{R_N \cos\phi_0}
```

```math
R_M = \frac{a (1 - e^2)}{(1 - e^2 \sin^2\phi_0)^{3/2}}, \qquad R_N = \frac{a}{\sqrt{1 - e^2 \sin^2\phi_0}}
```

### Results

* **Apogee**: mean, standard deviation, percentiles, and `apogee_probability`, the share of flights that reach `required_apogee_m`. Both are above sea level, as in the 3-DOF analysis. `apogee_curve` gives the share for every other altitude; move the slider in the Flight Deck to read it.
* **Landing**: the center, half axes and direction of the 2-sigma ellipse, from the covariance of the landing points. About 86% of the landing points are inside it, not 95%: that is the rule for one variable, not two.
* **Files**: `apogee_histogram.png`, `landing_map.png`, `runs.csv` with one row per flight, and `landing.kml`.

![Apogees of 500 flights of the Harpoon example; 75% reach the required 4300 m](images/apogee_histogram.png)

![Their landing points, 2 km from the launch site at an azimuth of 60 degrees, with the 2-sigma ellipse](images/landing_map.png)

With $`N`$ flights, a share $`p`$ is known to about $`\pm 2 \sqrt{p (1 - p) / N}`$: for 75% of 500 flights that is 4 percentage points.

**Google Earth:** open `landing.kml` in Google Earth Pro, or in [Google Earth for the web](https://earth.google.com/web) with **Open local KML editor > Open KML from device**, which needs no account. It shows the launch site, the nominal flight in 3D, the ellipse and every landing point. Set `altitude_m` to the elevation of your launch site; otherwise the flight starts above or below the terrain.

### Verification

* Without scatter, every flight equals the 3-DOF analysis, or the parachute descent.
* For the Harpoon example, linear error propagation (one input changed at a time, the effects added as squares) gives a standard deviation of the apogee of 134 m and a 595 × 146 m ellipse. 500 flights give 133 m and 592 × 150 m.
* A rotated normal distribution with known axes comes back within 3%.

### Limits

* No crosswind, no turning into the wind, and no wind drift under the parachutes. In wind, the real landing area is larger and lies elsewhere: do not use this map alone to clear a landing area.
* The ground is flat, at the altitude of the launch site.
