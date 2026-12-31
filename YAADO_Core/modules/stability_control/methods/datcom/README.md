# DATCOM-Class Supersonic Stability

* **Method class**: `DatcomStabilityAnalysis` in [`datcom_class_sweep.py`](datcom_class_sweep.py)
* **Fidelity**: Level 1 (supersonic component build-up)
* **Status**: Repaired and verified.

This module calculates the center of pressure (CP) and the static margin of a slender finned rocket in supersonic flight. It is an in-house build-up in the style of Missile DATCOM, **not** a wrapper around the USAF Digital DATCOM program.

## Component Build-up

All slopes refer to $`A_{ref} = \pi d^2 / 4`$. Positions are from the nose tip.

* **Nose and transition**: the slender-body terms of the [Barrowman build-up](../barrowman/README.md). They do not depend on Mach number. The viscous cross-flow term grows with $`\alpha^2`$, so it adds nothing to the slope at $`\alpha = 0`$.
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

**Reference angle.** The loss is the secant slope at $`\alpha_{ref} = 4^\circ`$. The vortices stream back along the free stream from the front trailing edge, so at the aft fin CP they sit at a height (eq. 41)

```math
h = \left(x_{cp,T} - x_{TE,W}\right) \sin \alpha_{ref}
```

above the aft fin plane. At $`\alpha = 0`$ they would lie in that plane. There strip theory is singular at the tips of tapered fins, and a vehicle whose vortices pass close to its tail tips would see the CP jump with small changes of span. The finite height removes that spike. The price is a smaller loss on vehicles whose vortices pass well inside the tail span, where $`\alpha = 0`$ fits the wind-tunnel data better (see the table below).

**Fin layouts.** The method is planar: one lifting pair of front panels sheds two vortices, which act on one pair of aft panels.

* The front and aft sets are taken to be in line (same roll angle). YAADO has no roll angle per fin set, so it cannot check this.
* **X layouts** (both sets rolled 45°) use the same term as + layouts. In line, every aft panel sits directly behind a front panel in either layout, and slender-body theory gives a cruciform set the same lift at any roll angle. This is an approximation: the wind-tunnel models below are not X layouts.
* **Interleaved sets** (aft fins rolled 45° from the front fins) are not modeled. The vortices then pass between the aft panels, and the term overstates the loss.
* Fin sets with **more than 4 fins** are rejected when they are in line with another set: all their lift would go into two vortices.

A run warns when the term applies, and again when the vortices pass within 10 % of the aft fin tips, where the loss depends most on the vortex height.

**Mach range.** The wind-tunnel models below cover Mach 1.62 to 1.99. The loss is the product of two fin slopes that grow as $`1/\beta`$ close to Mach 1, so it grows faster than the fin lift and can exceed the whole vehicle's lift. A vehicle with fin sets in line is therefore refused below Mach 1.6, and its CP sweep starts at Mach 1.6.

**Validation.** Table III of NACA R-1307 lists 15 wing-body-tail models tested at Mach 1.62 to 1.99 in NACA wind tunnels, with the measured lift slope and CP. The test checks only the new term: the other components (nose, wing and tail in the presence of the body, and body lift) are the report's own estimates, not YAADO's. The measured slopes are fits close to $`\alpha = 0`$.

| CP error, in body lengths | Mean | Largest |
| :--- | :---: | :---: |
| Without wing-tail interference | 0.070 | 0.127 |
| With this term, vortex height at $`\alpha = 0`$ | 0.013 | 0.029 |
| With this term at $`\alpha_{ref} = 4^\circ`$, as the solver runs | 0.034 | 0.070 |
| The report's own estimate | 0.013 | 0.042 |

**Harpoon.** At Mach 2 the wing vortices take 2.36 /rad from the aft fins, which make 3.81 /rad alone. The CP moves from 2.22 m to 1.88 m, within 0.01 m of SU2's 1.892 m (issue #162 asks for 0.077 m, or 0.02 body lengths), and the static margin is −0.49 cal. Across tail spans of 80 % to 110 % the CP stays between 1.80 m and 1.93 m with no spike. The vortices pass at 93 % of the tail semispan, the region where strip theory is least accurate.

## Settings

| Setting | Unit | Default |
| :--- | :---: | :--- |
| `mach` | - | 2.0 (must be > 1, or at least 1.6 with fin sets in line) |
| `cg_from_nose` | m | Vehicle CG |
| `sm_required` | cal | 10 % of the body length |

The vehicle input is the same as for Barrowman. A logged run saves `cp_vs_mach.png` and `cp_vs_mach.csv`, from Mach 1.2 (1.6 with fin sets in line) to 3 (or to the run Mach, if higher). The CSV gives the CP, so you can calculate the static margin for any CG.

## Warnings

The run warns when:

* Mach is below 1.2.
* A fin set flies in the vortices of another, and again when the vortices pass close to its tips.
* A fin set has $`\beta AR \lt 1`$, so its tip-loss factor is held at the floor.
* The static margin is below the required value, or negative.

## Limits

* Linear theory: small angles of attack, no body lift. Fin-fin interference only between fin sets in line, one behind the other.
* Nose slope from slender-body theory, with no supersonic nose correction.
* Fin sets are trapezoidal, with $`K_{fb}`$ from subsonic slender-body theory.
* Wing-tail interference only from Mach 1.6, for in-line sets of up to 4 fins.
