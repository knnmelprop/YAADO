# Thrust of Turbojets and Electric Propellers

* **Code**: `propulsion_from_vehicle` in [`thrust_sources.py`](thrust_sources.py)
* **Fidelity**: Level 0 (formulas and tables, instant)
* **Status**: Implemented and verified.

Gives a solver two things for the engines of a vehicle: the largest thrust at an airspeed and altitude, and what a smaller thrust consumes. The [aircraft performance](../../flight_dynamics/methods/aircraft_performance/README.md) flies with it. It is not a solver of its own.

Several engines of one kind add up and run at the same share of their thrust. The `engines` setting picks some of them. Turbojets and propellers together are not modeled.

## Turbojet

`TurbojetEngine`, with the static thrust $`T_0`$, `sfc` and, if known, the air mass flow $`\dot m`$ and the fuel flow at idle $`\dot m_{idle}`$. The largest thrust, and the fuel flow for a smaller thrust $`T`$:

```math
T_{max} = \frac{\rho}{\rho_0} \, (T_0 - \dot m V) \qquad \dot m_{fuel} = \frac{\rho}{\rho_0} \left[ \dot m_{idle} + (sfc \; T_0 - \dot m_{idle}) \frac{T}{T_{max}} \right]
```

* Without `mass_flow` the thrust does not fall with speed, and the run says so.
* Outside `mach_range` there is no thrust.
* Without `idle_fuel_flow` the fuel flow is $`sfc \; T`$, and the run says so. That is good near full thrust only. Small turbojets burn about a fifth of their full flow at idle: JetCat gives 120 of 585 ml/min for its [P180-NX](https://www.jetcat.de/en/productdetails/produkte/jetcat/produkte/RC%20ENGINES/Engines/p180_nx). An aircraft that cruises at low throttle then gets a range several times too long, so take the value from the engine's data sheet.

## Electric propeller

`ElectricPropeller`, with the shaft power `max_power` and the `diameter`, which gives the disk area $`A`$. The battery gives the shaft power divided by `motor_efficiency`.

**Without tables** it is an ideal actuator disk with the losses in `efficiency` $`\eta`$:

```math
P_{shaft} = \frac{T}{\eta} \left( V + v_i \right) \qquad v_i = \sqrt{\frac{V^2}{4} + \frac{T}{2 \rho A}} - \frac{V}{2}
```

The motor gives its full power at any speed and altitude, as with a variable-pitch propeller. A fixed-pitch propeller cannot do that: the highest speed and the ceiling are then optimistic.

**With tables** it is a fixed-pitch propeller. Give `advance_ratio` $`J`$, `thrust_coefficient` $`C_T`$, `power_coefficient` $`C_P`$ and `max_rpm`, from the maker or a wind-tunnel database:

```math
J = \frac{V}{n D} \qquad T = C_T \, \rho \, n^2 D^4 \qquad P_{shaft} = C_P \, \rho \, n^3 D^5
```

The propeller turns as fast as the power and `max_rpm` allow. Past the last advance ratio it gives no thrust.

## Batteries and fuel

The energy of all `Battery` components and the fuel of all `FuelTank` components add up. A battery gives its `energy` at any power: cell sag and temperature are not modeled.
