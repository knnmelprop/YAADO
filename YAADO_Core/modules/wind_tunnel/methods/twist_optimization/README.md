# Multi-point wing twist

* **Method class**: `TwistOptimization` (inherits `BaseAnalysis`)
* **Fidelity**: Level 1 (vortex lattice, AVL through OptVL)

A twist that is best at one lift coefficient is not best at another. This finds the one twist
with the least induced drag over the lift coefficients of a mission, each with its weight, and
says what the compromise costs.

## Use

In the Flight Deck pick **Multi-Point Wing Twist** under AERODYNAMICS, or:

```bash
yaado -b --vehicle <wing>.toml --solver wing_twist \
  --set cl_points=0.3,0.5,0.8 --set weights=0.25,0.5,0.25 --set static_margin=0.05
```

The run saves `twist.png` (twist along the span, drag at every point) and `points.csv`.

## Method

Twist is free at 1/3, 2/3 and the tip, with the root at 0, and linear in between. The angle of
attack is free at every point. A vortex lattice is linear in twist and angle, so

```math
C_{D_i}(x) \approx c + g^T x + \tfrac12 x^T H x, \qquad x = (\alpha, \theta_{1/3}, \theta_{2/3}, \theta_{tip})
```

AVL is sampled to fit this, and the minimum of the weighted sum with every lift coefficient met
is the solution of one linear (KKT) system. The optimum is run in AVL again, trimmed to each
lift coefficient; the reported drag is AVL's, not the fit's.

The split into analysis, sensitivities and weighted multi-point optimisation follows the method
of K. Kubryński; this is its smallest form, not his code.

## Trim

With a static margin, the neutral point is taken from the lattice, the CG is put that fraction
of the mean chord `S/b` ahead of it, and the moment about the CG is zero at one point: the one
with the heaviest weight, or `trim_cl`. One fixed twist cannot trim a statically stable wing at
two lift coefficients, so the run reports the moment left at the others for an elevator or
elevons to take.

## Camber

One mean line, scaled by its maximum camber, is used along the whole span. It is read from the
root airfoil (a symmetric one gets the NACA 2412 line shape at zero camber) and written for AVL
as a thin section. `--set camber=2` changes it, and the trim twist follows.

`--set optimize_camber=true` also finds the camber, together with the twist. It needs a static
margin: without trim, camber loads the span like the angle of attack and has no optimum of its
own. The untwisted and untrimmed reference cases use the camber of the design, so the reported
saving and trim cost are those of twist and trim alone. The drag is induced drag only, so check a
large camber against section polars.

## Checks

* Unswept rectangular wing, aspect ratio 20: the twist at 1/3 and 2/3 span is within
  0.15 deg of lifting-line theory for an elliptic load,
  `theta(eta) - theta(0) = 2 CL / pi^2 (sqrt(1 - eta^2) - 1)`. At the tip the three linear
  segments stop short of the theory (about -4.0 deg against -5.8 deg at `CL = 0.5`).
* Its optimum twist doubles when `CL` doubles.
* A swept wing gains from washout, a single point has no compromise cost, and the trimmed
  point has no pitching moment.

## Not modelled

Body, thickness, profile drag, stall and camber that varies along the span.
