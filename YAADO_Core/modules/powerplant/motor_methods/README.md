# Motor Methods

## BATES Solid Grain (internal ballistics)

* **Module**: [`bates.py`](bates.py)
* **Fidelity**: Level 0 (quasi-steady, analytical)
* **Status**: New. Runs from the Flight Deck and bare mode as the solver "BATES Grain Ballistics" (`BatesGrainAnalysis`), with the grain, propellant and nozzle as options. A saved run holds the thrust curve as `motor.eng`, which the 3-DOF flight can fly (see [Real motors and thrust curves](#real-motors-and-thrust-curves)).

This module calculates the chamber pressure, thrust and remaining propellant mass of a BATES grain over the burn. A BATES grain is a stack of `N` cylindrical segments with a central core. The outer wall is inhibited, so the propellant burns on the core wall and on both segment ends.

```math
r = a P_c^n, \qquad
A_b(w) = N \left[ \pi (D_i + 2w)(L - 2w) + \frac{\pi}{2}\left(D_o^2 - (D_i + 2w)^2\right) \right]
```

At each burned web `w`, the gas generation equals the nozzle mass flow, which gives the chamber pressure:

```math
\rho_{prop} A_b a P_c^n = \frac{P_c A_t}{c^*}
\quad\Rightarrow\quad
P_c = \left(\frac{a \rho_{prop} c^* A_b}{A_t}\right)^{\frac{1}{1-n}}, \qquad F = C_F P_c A_t
```

The solver steps the web from 0 to `(Do - Di) / 2` and converts it to time with `dt = dw / r`. A segment burns most neutrally when `L = (3 Do + Di) / 2`: the burning area at ignition and at burnout are equal (`neutral_segment_length()`).

### Thrust coefficient

`nozzle_thrust_coefficient(area_ratio, half_angle_rad, gamma, ambient_pressure_ratio)` calculates `C_F` for a conical nozzle. It uses ideal isentropic flow and the cone loss `(1 + cos(alpha)) / 2` on the momentum part. It does not include viscous losses or flow separation. It is called at every step because `pa / Pc` changes during the burn.

### Inputs and outputs

| Item | Type | Meaning |
| :--- | :--- | :--- |
| `BatesGrainConfig` | frozen dataclass | Grain geometry, burn-rate law, propellant, nozzle, ambient pressure (all SI). |
| `solve_bates_burn(config)` | function | Returns a `SolidMotorBurnProfile`. |
| `SolidMotorBurnProfile` | frozen dataclass | Arrays `t`, `web_burned`, `burn_area`, `chamber_pressure`, `thrust`, `propellant_mass`. |
| `bates_thrust_curve(config, profile)` | function | Returns the burn as a `ThrustCurve`, with the total impulse, burn time, mean and peak thrust and Isp. |

### Limits

* The ambient pressure is constant over the burn. Tail-off after burnout and ignition transients are not modelled.
* The grain is not eroded, and the burn-rate law is the same for the whole burn.
* Flow separation is not modelled. `solve_bates_burn()` raises a `ValueError` when the exit pressure falls below 0.4 of the ambient pressure at any step (Summerfield criterion, `SEPARATION_PRESSURE_RATIO`), because the ideal `C_F` is not valid there and can even turn negative. Use a smaller throat or area ratio, or a lower ambient pressure. `nozzle_exit_pressure_ratio(area_ratio, gamma)` gives `pe / Pc`.
* The throat must be smaller than the initial core (port); otherwise the core, not the throat, would choke the flow, and `BatesGrainConfig` raises a `ValueError`. Erosive burning at a small port-to-throat ratio is not modelled.

### Tests

[`tests/YAADO_Core/modules/powerplant/test_bates_grain.py`](../../../../tests/YAADO_Core/modules/powerplant/test_bates_grain.py)

### Flight Deck and bare mode

`BatesGrainAnalysis` takes the motor as scalar options (`outer_diameter_m`, `core_diameter_m`, `segment_length_m`, `n_segments`, `burn_rate_ref_ms` at `burn_rate_ref_pressure_pa`, `burn_rate_exponent`, `propellant_density`, `characteristic_velocity`, `throat_diameter_m`, `nozzle_area_ratio`, `nozzle_half_angle_deg`, `gamma`, `ambient_pressure_pa`). A blank `segment_length_m` takes the neutral length. The defaults are a small motor to start from, not a recommendation. The vehicle is only passed through. Example: `yaado -b --vehicle <toml> --solver bates_grain --set throat_diameter_m=0.016`.

## Real Motors and Thrust Curves

* **Modules**: [`thrust_curve.py`](thrust_curve.py) (reader and writer), [`solid_motor.py`](solid_motor.py) (analysis)
* **Fidelity**: Level 0
* **Status**: New. Runs from the Flight Deck and bare mode as the solver "Solid Motor Performance" (`SolidMotorPerformanceAnalysis`).

`ThrustCurve` is the one container for the thrust of a solid motor against time, measured or computed. The 3-DOF flight, the parachute descent, the landing dispersion, the launch angle optimizer and this analysis take it from a RASP `.eng` file with the option `motor_file`.

![Thrust and propellant of the Estes C6](images/thrust_curve_c6.png)

### The `.eng` file

[thrustcurve.org](https://www.thrustcurve.org) publishes the measured curves of commercial motors in this format:

```text
; comment
name  diameter[mm]  length[mm]  delays  propellant mass[kg]  total mass[kg]  manufacturer
   time[s] thrust[N]
   ...
   time[s] 0
```

Put the file anywhere in `Hangar/`. [`Hangar/examples/motors`](../../../../Hangar/examples/motors) holds two real motors:

| File | Impulse of the file | Listed on thrustcurve.org | Isp | Flies |
| :--- | ---: | ---: | ---: | :--- |
| `Estes_C6.eng` | 8.82 N s | 8.82 N s | 83 s | model rockets of up to 0.1 kg |
| `Cesaroni_O25000.eng` | 30,907 N s | 30,794 N s | 214 s | the 520 kg reference example, to 140 m |

### Equations

The thrust is linear between the points, and the propellant burns in proportion to the impulse:

```math
I(t) = \int_0^t F\,dt, \qquad
I_{sp} = \frac{I(t_b)}{m_{prop}\,g_0}, \qquad
m_{prop}(t) = m_{prop}\left(1 - \frac{I(t)}{I(t_b)}\right)
```

The analysis also gives the ratio of the mean thrust to the launch weight, and the velocity gain without drag and gravity, $`\Delta v = I_{sp}\,g_0 \ln(m_0 / m_1)`$. Without a file, it uses the vehicle's own motor with the constant sea-level thrust $`I_{sp}\,\dot m\,g_0`$ of the 3-DOF flight.

### Functions

| Function | Meaning |
| :--- | :--- |
| `read_eng(path)`, `parse_eng(text)` | Read a file. A missing point at ignition is added at zero thrust. Broken files and files with several motors give a `ValueError` that says what is wrong. |
| `format_eng(curve)` | Write a file. A curve that ends with thrust gets a drop to zero over 0.1 % of the burn time, which the format needs. |
| `motor_from_curve(curve)` | Build a `SolidMotor` with the mean thrust and the measured Isp. |
| `format_toml(curve)` | The same motor as a TOML block to paste into a vehicle file. |

A run saves `thrust_curve.png` and `motor.eng`, and with a motor file also `motor.toml`.

![The Cesaroni O25,000 in the Flight Deck](images/solid_motor_flight_deck.png)

### Assumptions

* An `.eng` file has no vacuum Isp, so it equals the measured one and the thrust does not grow with altitude.
* It has no propellant density, so `motor.toml` holds the example value of the schema, 1750 kg/m³. No flight analysis uses it.
* The launch mass stays that of the vehicle file, which must include the motor.
* Delays and ejection charges are not read.

### Bare mode

```bash
yaado -b --vehicle <toml> --solver solid_motor --set motor_file=Hangar/examples/motors/Estes_C6.eng
yaado -b --vehicle <toml> --solver point_mass_3dof_boost --set motor_file=Hangar/examples/motors/Cesaroni_O25000.eng
```

### Tests

[`tests/YAADO_Core/modules/powerplant/test_thrust_curve.py`](../../../../tests/YAADO_Core/modules/powerplant/test_thrust_curve.py)
