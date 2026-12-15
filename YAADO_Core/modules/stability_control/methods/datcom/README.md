# DATCOM-Class Supersonic Stability

* **Method class**: `DatcomStabilityAnalysis` in [`datcom_class_sweep.py`](datcom_class_sweep.py)
* **Fidelity**: Level 1 (supersonic component build-up)
* **Status**: Repaired and verified.

This module calculates the center of pressure (CP) and the static margin of a slender finned rocket in supersonic flight. It is an in-house build-up in the style of Missile DATCOM, **not** a wrapper around the USAF Digital DATCOM program.

## Component Build-up

All slopes refer to $`A_{ref} = \pi d^2 / 4`$. Positions are from the nose tip.

* **Nose and shoulder**: the slender-body terms of the [Barrowman build-up](../barrowman/README.md). They do not depend on Mach number. The viscous cross-flow term grows with $`\alpha^2`$, so it adds nothing to the slope at $`\alpha = 0`$.
* **Each fin set**: the two exposed panels joined at the root form the exposed wing, with aspect ratio $`AR = 2s/\bar c`$:

```math
C_{N\alpha} = K_{fb} \, \frac{N}{2} \, \frac{4}{\beta} \, \eta \, \frac{A_{panel}}{A_{ref}}, \qquad \eta = \max\left(\tfrac{1}{2},\; 1 - \frac{1}{2 \beta AR}\right), \qquad \beta = \sqrt{M^2 - 1}
```

  * $`\eta`$ is the Puckett tip-loss factor. It is exact for a rectangular wing with $`\beta AR \ge 1`$ and approximate otherwise.
  * The fin CP is the planform centroid: half the MAC at the MAC station.

The fin slope is the same as the supersonic slope of the Barrowman build-up. This method differs in three ways: it uses the supersonic fin CP, it stays in supersonic flow instead of bridging to subsonic flow, and it adds the wing-tail interference below.

## Wing-Tail Interference

A fin set that starts behind the trailing edge of another flies in that set's trailing vortices. The vortices wash the aft fins down, and the build-up adds a negative term, `"<aft> in <front> vortices"`, at the aft fin set's CP. The method is that of Pitts, Nielsen and Kaattari, [NACA Report 1307](https://ntrs.nasa.gov/citations/19930091008) (1957), in [`wing_tail_interference.py`](wing_tail_interference.py):

* Each exposed front panel sheds one rolled-up vortex, with an image inside the body. Its strength comes from the front set's lift in the presence of the body (eq. 38). Its lateral position $`f`$ comes from slender-body theory (eq. 39), and it keeps that position back to the aft fins.
* Strip theory integrates the downwash of the vortices and their images across the aft panels and gives the tail interference factor $`i`$ (eqs. B4 and B13).
* The lift lost, referred to $`A_{ref}`$, is

```math
\Delta C_{N\alpha} = \frac{i \, K_{W(B)} \, C_{N\alpha,W} \, C_{N\alpha,T} \, A_{ref}}{8 \pi \, (f - r)(s_T - r)}
```

where $`C_{N\alpha,W}`$ and $`C_{N\alpha,T}`$ are the slopes of the front and aft sets alone (without $`K_{fb}`$), $`K_{W(B)}`$ is the slender-body wing-body lift ratio and $`s_T`$ is the aft semispan from the body axis.

The term is the slope at $`\alpha = 0`$, with the vortices in the plane of the aft fins. The fin sets are taken to be in line (same roll angle). A run warns when this applies, and again when the vortices pass within 10 % of the aft fin tips: there strip theory is least accurate and the loss changes quickly with the vortex height.

**Validation.** Table III of NACA R-1307 lists 15 wing-body-tail models tested at Mach 1.6 to 2.0 in NACA wind tunnels, with the measured lift slope and CP. A test combines this term with the report's estimate of the other components and compares the result with the measured CP:

| | Mean CP error | Largest CP error |
| :--- | :---: | :---: |
| Without wing-tail interference | 0.070 body lengths | 0.127 body lengths |
| With this term | 0.013 body lengths | 0.029 body lengths |
| The report's own estimate | 0.013 body lengths | 0.042 body lengths |

On the Harpoon at Mach 2, the wing vortices take 4.08 /rad from the aft fins, more than the 3.81 /rad they make alone. The CP moves from 2.22 m to 1.52 m. The wing vortices pass at 93 % of the tail semispan, where the loss depends strongly on their height: at $`\alpha = 4^\circ`$ they are 0.10 m above the tail plane (eq. 41), and the secant slope from $`0^\circ`$ to $`4^\circ`$ puts the CP at 1.88 m.

## Settings

| Setting | Unit | Default |
| :--- | :---: | :--- |
| `mach` | - | 2.0 (must be > 1) |
| `cg_from_nose` | m | Vehicle CG |
| `sm_required` | cal | 10 % of the body length |

The vehicle input is the same as for Barrowman. A logged run saves `cp_vs_mach.png` and `cp_vs_mach.csv`, from Mach 1.2 to 3 (or to the run Mach, if higher). The CSV gives the CP, so you can calculate the static margin for any CG.

## Warnings

The run warns when:

* Mach is below 1.2.
* A fin set has $`\beta AR \lt 1`$, so its tip-loss factor is held at the floor.
* The static margin is below the required value, or negative.

## Limits

* Linear theory: small angles of attack, no body lift. Fin-fin interference only between fin sets in line, one behind the other.
* Nose slope from slender-body theory, with no supersonic nose correction.
* Fin sets are trapezoidal, with $`K_{fb}`$ from subsonic slender-body theory.
* Close to Mach 1 the linear slopes grow without bound, and the wing-tail loss, their product, grows faster. Below Mach 1.2 it can exceed the whole vehicle's lift.
