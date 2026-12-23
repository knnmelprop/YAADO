# V-BAT: ducted-fan tail-sitter template

A VTOL example that takes off and lands standing on its tail. It is built from public data only and is a
preliminary-design starting point, not a model of the real product.

## Open it

Run `uv run yaado`, press `h` for the Hangar and pick **V-BAT** under Reference Examples. Use **Copy** to get
your own editable version.

From the command line:

```bash
uv run yaado -b --vehicle Hangar/examples/V-BAT/V-BAT.toml --solver avl_vortex_lattice
```

AVL, the SU2 deck writer and the OpenVSP script generator accept this vehicle. In the AVL results the
coefficients are referenced to the body cross-section, so `cl_alpha` looks large for an aircraft. AVL also
reports it as statically unstable: the duct at the tail, which adds stabilising area, is not modelled, and the
centre of gravity is a guess. Do not read stability from this template.

## Published data

| Quantity | Value (SI) | As published | Source |
|---|---|---|---|
| Wing span | 3.8 m | 12.5 ft | [1] |
| Height, standing on the tail | 2.9 m | 9.6 ft | [1] |
| Maximum takeoff mass | 75 kg | 165 lb | [1] |
| Maximum payload | 18.1 kg | 40 lb | [1] |
| Payload electrical power | 600 W | 600 W | [1] |
| Endurance | more than 43 200 s | 12+ h | [1] |
| Radio-limited range | 130 km to 180 km | 81 mi to 112 mi | [1] |
| Landing zone | 4.6 m x 4.6 m | 15 ft x 15 ft | [1] |
| Engine | heavy fuel (JP-5), driving a ducted fan | | [1] |

The 2021 announcement of the earlier V-BAT 128 [2] gives a 9.7 ft (3.0 m) span, a Suter TOA288 engine,
"over 90 knots" (46 m/s), 20 000 ft (6100 m) and up to 11 h. That is an older configuration, so the TOML does
not mix its values with the current ones.

## Estimates in the TOML

Fuselage diameter, nose length, wing position, wing chord (and so aspect ratio), sweep, taper, airfoil and
centre of gravity are not published. They are our assumptions and are marked `ESTIMATE` in the file.

## Hover power (estimate)

Momentum theory for a ducted fan whose exit area equals the fan area, at 75 kg, sea level ISA:
$`P_{ideal} = T^{3/2} / (2\sqrt{\rho A})`$. The fan diameter is **not published**, so it is swept, and the
figure of merit of 0.7 is assumed.

| Fan diameter (assumed) | Ideal power | Shaft power at figure of merit 0.7 |
|---|---|---|
| 0.5 m | 20.3 kW | 29.0 kW |
| 0.6 m | 16.9 kW | 24.2 kW |
| 0.7 m | 14.5 kW | 20.7 kW |

## What the schema cannot describe yet

- No propulsion block: `ComponentStore` has no piston engine and no ducted fan, and describing this vehicle
  with another engine type would give wrong results. So propulsion-based analyses do not apply.
- No duct, exhaust control vanes or tail-sitting ground stance.
- No fuel mass, payload mass, hover phase or transition in the mission model.

## Sources

1. Shield AI, V-BAT product page: <https://shield.ai/v-bat/>
2. Martin UAV, V-BAT 128 announcement (2021): <https://www.prnewswire.com/news-releases/martin-uav-unveils-v-bat-128-featuring-increased-payload-endurance-for-defense-and-private-sector-application-301258632.html>
