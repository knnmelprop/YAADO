# Wing design loop

* **Method class**: `WingDesignLoop` (inherits `BaseAnalysis`)
* **Fidelity**: Level 1 (statistical constraint curves, then vortex lattice)

One run from performance requirements to a twisted wing:

1. [Constraint analysis](../constraint_analysis/README.md) gives the wing loading that needs
   the least thrust within the stall limit (or enter your own).
2. Mass, wing loading and aspect ratio give area, span and chords.
3. The airframe mass follows the wing and steps 2 and 3 repeat until the take-off mass changes
   by less than 0.01 % (`mass.py`). The passes are shown and plotted; a mass that runs away is
   an error that says what to change.
4. Cruise, climb and turn give three lift coefficients.
5. [Multi-point wing twist](../../../wind_tunnel/methods/twist_optimization/README.md)
   optimises the twist for them, with cruise weighted most.
6. The span efficiency that comes out is compared with the Oswald efficiency assumed in step 1.
   If it is lower, run again with a lower one.

## Airframe mass

Noth, A., *Design of Solar Powered Airplanes for Continuous Flight*, Diss. ETH No. 18010, 2008,
table 3.1, fit to 415 sailplanes (92 radio-controlled, 323 manned):

```math
W_{af}\,[\mathrm{N}] = 5.58\, S^{1.59} AR^{0.71}
```

It is the whole airframe of a sailplane. A powered UAV is often heavier: raise
`airframe_factor` once you know a real one. The run warns outside about 0.1 to 30 m^2 and
aspect ratio 5 to 40. If the vehicle has a wing, its mass is taken to include that wing's
airframe and only the difference is added; if it has none, `mass` is the mass without airframe.

## Use

In the Flight Deck pick **Wing Design Loop** under FLIGHT DYNAMICS, or:

```bash
yaado -b --vehicle <uav>.toml --solver wing_design_loop \
  --set stall_speed=20 --set cruise_speed=50 --set aspect_ratio=8
```

The run saves `constraints.png`, `twist.png`, `points.csv` and `sized_vehicle.toml`. Open
`sized_vehicle.toml` in the Hangar to go on with any other solver on the new wing.

## Not modelled

Structural loads, fuel burn and the CG shift of a heavier wing. Tail and fuselage dimensions are
left as they are. The limits of the two methods it chains apply.
