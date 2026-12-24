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
  --set cl_points=0.3,0.5,0.8 --set weights=0.25,0.5,0.25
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

## Checks

* A swept wing gains from washout, and a single point has no compromise cost (tests).
* The result is not compared with published twist distributions.

## Not modelled

Body, camber, thickness, profile drag, stall and pitch trim. Without a trim constraint a swept
tailless wing's optimum may not be one it can fly without a control surface.
