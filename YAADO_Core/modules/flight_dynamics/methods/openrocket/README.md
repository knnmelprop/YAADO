# OpenRocket Ascent and Stability

* **Method class**: `OpenRocketAnalysis` in [`openrocket_flight.py`](openrocket_flight.py)
* **Fidelity**: Level 1
* **External program**: [OpenRocket](https://openrocket.info) 24.12 (GPL-3.0), not shipped with YAADO

YAADO builds an OpenRocket model from the vehicle TOML and runs OpenRocket's own simulation in a separate Java process ([`OpenRocketRunner.java`](OpenRocketRunner.java)). A logged run saves `openrocket_model.ork`, which opens in the OpenRocket GUI, and the ascent as `ascent.csv` and `ascent.png`.

## Installing OpenRocket

1. Install Java 17 or newer, so that `java` is on `PATH`.
2. Download `OpenRocket-24.12.jar` from the [24.12 release](https://github.com/openrocket/openrocket/releases/tag/release-24.12).
3. Set the variable `OPENROCKET_JAR` to the path of the file, for example `export OPENROCKET_JAR="$HOME/OpenRocket-24.12.jar"`.

## Use

In the Flight Deck pick **OpenRocket Ascent and Stability**, or run:

```bash
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml --solver openrocket_flight
```

## What Goes Into the Model

| TOML | OpenRocket |
| :--- | :--- |
| `[bodies.*]` with `nose_length` | Nose cone and one body tube. `hemispherical` becomes an ellipsoid. |
| `[aero_surfaces.*]` with `type = "fins"` | Trapezoidal fin sets. Wings are left out. |
| Solid motor with `casing_length`, `casing_diameter` | Constant `thrust_mean` over `burn_time`, flush with the aft end |
| `[mass_properties]` `total_mass`, `cg_from_nose` | Lift-off mass and CG, propellant included |

There is no recovery device, so only the ascent up to apogee is reported. Other engines (sustainers, ramjets) are not flown.

## Check Against YAADO Barrowman

On `AGM-84_HARPOON` at Mach 0.3, OpenRocket gives the same `CN_alpha` as [`BarrowmanStabilityAnalysis`](../../../stability_control/methods/barrowman/README.md) (13.59 /rad) and a CP within 2 mm (2.236 m and 2.238 m). The test compares both.

## Limits

* Barrowman aerodynamics: trust the CP and drag for subsonic flight. Above Mach 0.8 the run warns.
* One stage, one motor, ISA atmosphere, steady wind.
