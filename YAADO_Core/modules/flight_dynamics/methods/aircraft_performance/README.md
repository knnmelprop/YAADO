# Aircraft Performance

* **Method class**: `AircraftPerformanceAnalysis` in [`aircraft_performance.py`](aircraft_performance.py)
* **Fidelity**: Level 0 (steady flight, less than a second)
* **Status**: Implemented and verified.

Finds the stall speed, the highest speed, the climb, the ceilings, the best glide, the range and the endurance of an aircraft with turbojets or electric propellers, below Mach 0.6.

## Vehicle

* A wing with `is_reference = true` and `root_le_from_nose`, and a main body.
* `mass_properties.total_mass`: the takeoff mass, with fuel, batteries and payload.
* One or more `TurbojetEngine` or `ElectricPropeller` components.
* `FuelTank` or `Battery` components. Without them there is no range and endurance.

[`VELIS_ELECTRO.toml`](../../../../../Hangar/examples/VELIS_ELECTRO/VELIS_ELECTRO.toml) is a complete example.

## Method

The drag $`D(V, h, L)`$ comes from the [drag buildup](../../../wind_tunnel/methods/drag_buildup/README.md) and the thrust $`T(V, h)`$ from the [engines](../../../powerplant/thrust_methods/README.md). The solver goes through the airspeeds from the stall to Mach 0.6.

**Stall speed**, with the largest lift coefficient `cl_max` and the wing area $`S`$:

```math
V_s = \sqrt{\frac{2 m g_0}{\rho \, S \, C_{L,max}}}
```

**Speed limits:** level flight is possible where $`T \ge D`$ with the lift equal to the weight.

**Climb** at the largest thrust, with the climb angle $`\gamma`$. The best climb is at `speed_margin` times the stall speed or faster:

```math
\sin \gamma = \frac{T - D(L = m g_0 \cos \gamma)}{m g_0} \qquad \dot h = V \sin \gamma
```

**Ceilings:** the altitude where the best climb rate falls to 100 ft/min (service) and to 0 (absolute), up to 20 km.

**Range and endurance** in level flight and still air, on the fuel or energy without `energy_reserve`. Fuel makes the aircraft lighter, so its flow is integrated over the mass; a battery keeps its mass:

```math
R = \int \frac{V}{\dot m_{fuel}} \, dm \qquad R = \frac{V E}{P_{battery}}
```

They are given at the cruise speed, and at the best speed for each mass.

## Settings

| Input | Setting | Default |
| :--- | :--- | :--- |
| Altitude [m] | `altitude_m` | 0 |
| Cruise speed, true airspeed [m/s] | `cruise_speed` | Speed of the longest range |
| Largest lift coefficient of the aircraft | `cl_max` | 1.26 times the cosine of the sweep, a typical value without flaps |
| Lowest speed of climb, cruise and loiter over the stall speed | `speed_margin` | 1.2 |
| Fuel or energy that stays unused | `energy_reserve` | 0.2 |
| Engines that run | `engines` | All |
| Drag settings | see the [drag buildup](../../../wind_tunnel/methods/drag_buildup/README.md#settings) | |

`cl_max` sets the stall speed. Take it from a flight test or a similar aircraft. The highest lift coefficient of an [XFOIL](../../../wind_tunnel/methods/xfoil/README.md) polar is that of the section; the whole aircraft reaches about 0.9 of it.

## Saved Files

* `speeds.png`: drag and thrust, climb rate, and fuel flow or battery power over the airspeed.
* `flight_envelope.png`: speed limits and best climb rate over the altitude.
* `speeds.csv`, `envelope.csv`: the numbers of both.

![Drag and thrust, climb rate and battery power of the Velis Electro example over the airspeed](images/velis_speeds.png)

![Flight envelope of the Velis Electro example](images/velis_envelope.png)

## How Close It Is

The Pipistrel Virus SW and Velis Electro share one airframe. Pipistrel publishes their performance ([Virus SW](https://www.pipistrel.si/products/light-sport-microlight/virus-sw/), [Velis Electro](https://www.pipistrel.si/products/general-aviation/velis-electro/)). The fuselage, the tail and the landing gear in the example are partly estimates, and they are not fitted to these numbers.

The Virus SW has a variable-pitch propeller, as the default propeller model assumes. Pipistrel does not give the mass for the climb rate; it is calculated at 472.5 kg, the lower of the two takeoff masses:

| | 80 hp, published | 80 hp, calculated | 100 hp, published | 100 hp, calculated |
| :--- | ---: | ---: | ---: | ---: |
| Highest speed [km/h] | 264 | 259 | 283 | 280 |
| Best climb rate [m/s] | 6.1 | 6.9 | 8.4 | 8.9 |
| Best glide ratio | 17 | 17.9 | 17 | 17.9 |
| Speed of the best glide [km/h] | 118 | 116 | 118 | 116 |

The Velis Electro has a fixed-pitch propeller, and there are no published tables of it. The default model is clearly too optimistic for it:

| | Published | Calculated |
| :--- | ---: | ---: |
| Highest speed [kn] | 98 | 129 |
| Best climb rate [m/s] | 3.3 | 3.9 |
| Best glide ratio | 15 | 18.0 |
| Battery power at 90 kn [kW] | 35 | 24 |

Its published ceiling of 3660 m is an operating limit, not the altitude where the climb ends. For a fixed-pitch propeller, give its [tables](../../../powerplant/thrust_methods/README.md#electric-propeller) or lower `efficiency` until one measured cruise power agrees.

## Limits

* Steady flight only: no takeoff, landing, turns or gusts. The fuel or energy of the climb is not counted.
* No flaps, and no compressibility: above Mach 0.6 the drag model ends.
* No trim drag and no drag of a stopped or windmilling propeller.
* The limits of the engine with altitude, such as cooling, and of the structure are not known to the solver.
