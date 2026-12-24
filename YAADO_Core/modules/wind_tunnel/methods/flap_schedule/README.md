# Flap Schedule (XFOIL)

* **Method class**: `FlapScheduleAnalysis` in [`analysis.py`](analysis.py)
* **Fidelity**: Level 1

Deflects a plain flap on a section, runs one XFOIL polar per deflection, and picks for every flight point (a lift coefficient) the listed deflection with the least drag.

| Setting | Meaning | Default |
| :--- | :--- | :--- |
| `surface`, `airfoil` | Surface and section that carry the flap | Surface's own airfoil |
| `flap_chord_ratio` | $`E = c_f/c`$; the hinge is at mid thickness | 0.25 |
| `deflections_deg` | Flap angles, positive down (0 is always added) | -5, 0, 5, 10, 15 |
| `flight_cl` | Lift coefficients to choose a deflection for | 0.2, 0.5, 1.0 |
| `mach`, `altitude_m`, `reynolds`, `n_crit`, `xtr_top`, `xtr_bottom` | As in the [XFOIL polar](../xfoil/README.md) | |

## Thin-airfoil cross-check

Thin-airfoil theory gives the lift of a small deflection of a plain flap as

```math
\frac{dC_L}{d\delta} = 2(\varphi + \sin\varphi), \qquad \varphi = 2\arcsin\sqrt{E}
```

(about $`8\sqrt{E}`$ for small $`E`$). The run reports XFOIL's slope at zero angle of attack, from deflections within 10 deg, as a fraction of this. For small deflections XFOIL usually lands near 1, because thickness adds lift and the boundary layer takes some away; a value far from 1 points to separation or convergence trouble. This compares two calculations: built flaps with gaps and hinge leaks often do worse.

## Limits

* Sealed plain flap on a 2-D section: no gap, slot, hinge moment or finite-span effects.
* The sharp hinge corner is only as good as XFOIL's paneling; large deflections separate and are less reliable.
* At 10 deg of deflection and more, XFOIL polars can show jumps at single angles where it converged to a poor solution. Look at `flap_schedule.png` before trusting a choice that rests on one.
