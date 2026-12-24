# Wing design loop

* **Method class**: `WingDesignLoop` (inherits `BaseAnalysis`)
* **Fidelity**: Level 1 (statistical constraint curves, then vortex lattice)

One run from performance requirements to a twisted wing:

1. [Constraint analysis](../constraint_analysis/README.md) gives the wing loading that needs
   the least thrust within the stall limit (or enter your own).
2. Mass, wing loading and aspect ratio give area, span and chords.
3. Cruise, climb and turn give three lift coefficients.
4. [Multi-point wing twist](../../../wind_tunnel/methods/twist_optimization/README.md)
   optimises the twist for them, with cruise weighted most.
5. The span efficiency that comes out is compared with the Oswald efficiency assumed in step 1.
   If it is lower, run again with a lower one.

## Use

In the Flight Deck pick **Wing Design Loop** under FLIGHT DYNAMICS, or:

```bash
yaado -b --vehicle <uav>.toml --solver wing_design_loop \
  --set stall_speed=20 --set cruise_speed=50 --set aspect_ratio=8
```

The run saves `constraints.png`, `twist.png`, `points.csv` and `sized_vehicle.toml`. Open
`sized_vehicle.toml` in the Hangar to go on with any other solver on the new wing.

## Not modelled

Wing mass does not follow the new area, so the loop does not iterate on mass. Tail and fuselage
are left as they are. The limits of the two methods it chains apply.
