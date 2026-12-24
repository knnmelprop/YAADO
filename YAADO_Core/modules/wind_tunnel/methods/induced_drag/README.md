# Minimum induced drag (Trefftz plane)

* **Functions**: `minimum_induced_drag` and `wing_line` in [`trefftz.py`](trefftz.py)
* **Solver**: `trefftz_induced_drag` ([`analysis.py`](analysis.py)), in the Flight Deck and in `yaado -b`
* **Fidelity**: Level 1 (inviscid, incompressible, flat wake)

It finds the circulation distribution with the least induced drag for one or more lifting lines, planar or not, at a given lift and, optionally, pitching moment and root bending moment.

## Method

The wake trace in the cross-flow plane carries the circulation $`\Gamma`$. With $`w`$ the velocity normal to the trace,

```math
D_i = \frac{\rho}{2} \int \Gamma\, w\, dl, \qquad K = \frac{D_i\, \pi\, q\, b^2}{L^2} = \frac{1}{e}
```

The drag is quadratic in $`\Gamma`$ and the constraints are linear, so Lagrange multipliers give one linear system. Panels are cosine-spaced over the developed length of each line, with collocation points at the mid-angles.

## Use

```python
from YAADO_Core.modules.wind_tunnel.methods.induced_drag.trefftz import (
    minimum_induced_drag,
    wing_line,
)

result = minimum_induced_drag([wing_line(10.0, winglet_height=1.4)], 1000.0, 30.0, 1.2)
result.span_efficiency_factor  # 0.768
```

```bash
uv run yaado -b --vehicle <vehicle.toml> --solver trefftz_induced_drag --set lift=1000 --set winglet_height=0.1
```

In the Flight Deck pick **Trefftz-Plane Induced Drag** (Aerodynamics). Blank lift means the vehicle weight. The run saves `load_distribution.png`: the optimum circulation against the elliptic one. It warns when CL is beyond stall or Mach is above 0.3.

![Flight Deck form of the solver](images/flight_deck_form.png)

Example: a 2.5 m, 8 kg UAV at 22 m/s with 0.25 m winglets.

![Optimum circulation with winglets against the elliptic planar wing](images/load_distribution.png)

## Checks in the tests

| Case | K |
| :--- | ---: |
| Planar wing (elliptic load) | 1.000 |
| Vertical winglets, h/b = 0.10 / 0.14 / 0.15 | 0.820 / 0.769 / 0.757 |
| Two equal wings far apart | 0.5 |
| 30° sweep, pitching moment held at 90 % / 80 % of the elliptic one | 1.08 / 1.32 |
| Root bending moment reduced | matches a Fourier lifting-line solution |

## Limits

* A pitching-moment constraint needs sweep or a second surface: on a single unswept wing the moment follows from the lift.
* Two lifting lines must stay at least about one panel length apart in the y-z plane, and a segment between two bends must hold at least two panels; otherwise the function raises `ValueError`.
* In `minimum_induced_drag` the root bending moment is prescribed exactly; in the solver it is an upper limit.
* The solver sizes the load, not the twist or chord that produce it. It has no profile drag and no stall limit.
* The Flight Deck entry treats one wing; use the function for several surfaces or a trim moment.

References: M. M. Munk, NACA Report 121 (1921); I. Kroo, *Annu. Rev. Fluid Mech.* 33 (2001).
