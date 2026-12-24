# Ducted-fan tail-sitter (VTOL example)

A generic civilian survey drone that takes off and lands standing on its tail. It does not model any real
product: every number in the TOML is a design choice made for this example.

## Open it

Run `uv run yaado`, press `h` for the Hangar and pick **Ducted Fan Tail Sitter** under Reference Examples. Use
**Copy** to get your own editable version.

From the command line:

```bash
uv run yaado -b --vehicle Hangar/examples/Ducted_Fan_Tail_Sitter/Ducted_Fan_Tail_Sitter.toml --solver avl_vortex_lattice
```

AVL, the SU2 deck writer and the OpenVSP script generator accept this vehicle. AVL references its coefficients
to the body cross-section, so `cl_alpha` looks large for an aircraft.

## Vehicle

| Quantity | Value |
|---|---|
| Takeoff mass | 20 kg |
| Wing span, mean chord | 2.0 m, 0.22 m |
| Body length, diameter | 1.5 m, 0.2 m |
| Centre of gravity from the nose | 0.60 m |

## Hover power (estimate)

Momentum theory for a ducted fan whose exit area equals the fan area, at 20 kg, sea level ISA:
$`P_{ideal} = T^{3/2} / (2\sqrt{\rho A})`$. The figure of merit of 0.7 is an assumption.

| Fan diameter | Ideal power | Shaft power at figure of merit 0.7 |
|---|---|---|
| 0.35 m | 4.0 kW | 5.7 kW |
| 0.40 m | 3.5 kW | 5.0 kW |
| 0.45 m | 3.1 kW | 4.4 kW |

## What the schema cannot describe yet

- No propulsion block: `ComponentStore` has no electric or piston engine and no ducted fan, so
  propulsion-based analyses do not apply.
- No duct, exhaust control vanes or tail-sitting ground stance.
- No hover phase or transition in the mission model.
