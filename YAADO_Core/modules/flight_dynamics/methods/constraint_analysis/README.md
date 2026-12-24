# Constraint analysis (T/W vs W/S)

* **Method class**: `ConstraintAnalysis` (inherits `BaseAnalysis`)
* **Fidelity**: Level 0 (algebraic, no iteration)
* **Scope**: subsonic jet aircraft with a parabolic drag polar

Which requirement sizes the engine and the wing? Each requirement is a curve of the sea-level
static thrust-to-weight ratio against wing loading. The design point is the aircraft as it is
now. A point that misses a requirement is a normal result: the run names it and says how much
thrust, how little mass or what wing area would be needed.

## Use

In the Flight Deck pick **Constraint Analysis (T/W vs W/S)** under FLIGHT DYNAMICS. Mass,
turbojet thrust, wing area and aspect ratio are read from the vehicle when left blank. The
other fields start at values for a small jet UAV; the run lists those you have not changed.

```bash
yaado -b --vehicle Hangar/examples/AGM-84_HARPOON/AGM-84_HARPOON.toml \
  --solver constraint_analysis --set cl_max=1.2 --set stall_speed=120 --json
```

The run saves `constraints.png` with the curves, the feasible region and the design point.

## Model

With $`q = \tfrac12 \rho V^2`$, loading $`w = W/S`$ and $`k = 1/(\pi e A)`$:

```math
\left(\frac{T}{W}\right)_{cruise} = \frac{q\,C_{D0}}{w} + \frac{k\,w}{q}
```

```math
\left(\frac{T}{W}\right)_{climb} = \sin\gamma + \frac{q\,C_{D0}}{w} + \frac{k\,w \cos^2\gamma}{q}, \qquad \sin\gamma = \frac{\mathrm{ROC}}{V}
```

```math
\left(\frac{T}{W}\right)_{turn} = \frac{q\,C_{D0}}{w} + \frac{k\,n^2 w}{q}
```

```math
\left(\frac{T}{W}\right)_{takeoff} = \frac{V_{LOF}^2}{2 g_0 S_G} + \frac{q_r C_{D,TO}}{w} + \mu \left(1 - \frac{q_r C_{L,TO}}{w}\right)
```

```math
w_{stall} = \tfrac12 \rho_0 V_s^2 C_{L,max}
```

The lift-off speed $`V_{LOF}`$ is 1.1 times the stall speed in the take-off configuration, and
$`q_r`$ is taken at $`V_{LOF}/\sqrt{2}`$. Cruise and turn are divided by the thrust lapse
$`(\rho/\rho_0)^{n_T}`$ to refer them to sea-level static thrust.

These are the usual preliminary-design relations (see S. Gudmundsson, *General Aviation
Aircraft Design*, chapter 3).

## How it is checked

* Cruise, climb, turn and the inertial term of the take-off against
  [ADRpy](https://github.com/sobester/ADRpy) 0.2.6, a separate implementation of the same
  relations.
* The take-off with friction and drag by integrating the ground run from rest to lift-off: at
  the returned thrust the aircraft lifts off within 2 % of the required distance. ADRpy
  averages these two terms differently, so it is not the reference for them.

No worked example of the book has been reproduced.

## Not modelled

* Compressibility and wave drag: keep the speeds subsonic.
* Fuel burned before cruise: every condition uses the take-off mass.
* Loss of static thrust with forward speed.
* Landing distance; only the stall speed limits wing loading.
