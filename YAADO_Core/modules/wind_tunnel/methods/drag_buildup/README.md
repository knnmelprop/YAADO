# Subsonic Drag Buildup

* **Method class**: `DragBuildupAnalysis` in [`drag_buildup.py`](drag_buildup.py)
* **Fidelity**: Level 0 (handbook formulas, instant)
* **Status**: Implemented and verified.

Finds the drag polar of an aircraft below Mach 0.6 and lists the drag of every part:

```math
C_D = C_{D0} + K \, C_L^2
```

The performance solver uses the same drag model at every speed and altitude.

## Vehicle

* A wing with `is_reference = true` and `root_le_from_nose`. It gives the reference area and the aspect ratio.
* A main body. Every other body, wing and fin set with a position is counted too.
* `drag_area` on the equipment in the airflow, such as a landing gear, an antenna or a cooling intake. The run says so if no part has one.

## Method

**Exposed surface:** a grid on every part finds what lies outside the others, from the same outer shape as the mesher and the 3D view. It agrees with the surface of the solid model within 1 % on eight aircraft layouts and on both rocket examples.

**Friction:** every part is a flat plate with its exposed surface $`S_w`$ and the Reynolds number over its length, or over its mean chord. The first part of the length $`x_t`$ is laminar. It ends at the Reynolds number `transition_reynolds`, and at `max_laminar_fraction` of the length at the latest. With $`Re_t = x_t Re`$:

```math
C_f = x_t \frac{1.328}{\sqrt{Re_t}} + \frac{C_{f,t}(Re) - x_t C_{f,t}(Re_t)}{(1 + 0.144 M^2)^{0.65}} \qquad C_{f,t}(Re) = \frac{0.455}{(\log_{10} Re)^{2.58}}
```

**Shape:** Hoerner's form factors, with the thickness ratio $`t/c`$ of a surface and the diameter over length $`d/l`$ of a body:

```math
F_{surface} = 1 + 2 \frac{t}{c} + 60 \left( \frac{t}{c} \right)^4 \qquad F_{body} = 1 + 1.5 \left( \frac{d}{l} \right)^{1.5} + 7 \left( \frac{d}{l} \right)^3
```

**Flat base** of a body with the diameter $`d_b`$, from the friction drag of the body on its frontal area $`C_{Df}`$. Here $`d`$ is the largest diameter of the body, the nose included:

```math
C_{D,base} = \frac{0.029 \, (d_b/d)^3}{\sqrt{C_{Df}}}
```

**Change of diameter behind the nose:** the cross-section changes by $`\Delta S`$ over the `transition_length` $`L_t`$, from the diameter $`d_n`$ to $`d`$, at the angle $`\varphi`$ to the axis. The drag area follows OpenRocket. Where the body widens, or ends in a flat ring ($`\varphi = 90^\circ`$):

```math
\Delta S_D = 0.8 \sin^2 \varphi \, \Delta S
```

Where it narrows, the flow separates if the transition is steep:

```math
\Delta S_D = (0.12 + 0.13 M^2) \, |\Delta S| \, \min\left(1, \max\left(0, \frac{3 - \gamma}{2}\right)\right) \qquad \gamma = \frac{L_t}{d_n - d}
```

**Rising tail:** the flow under an upswept tail makes vortices. With the angle $`u`$ in radians between the body axis and the line from the start of the tail to the center of its end, and the frontal area $`S_{max}`$, Raymer gives (equation 12.36):

```math
\Delta S_D = 3.83 \, u^{2.5} \, S_{max}
```

**Interference, gaps and leaks:** `excrescence_fraction` of the drag of all bodies and surfaces.

**Drag that grows with lift:** the span efficiency of the wing after Nita and Scholz, a factor for the fuselage, and 38 % of the zero-lift drag as the viscous share:

```math
K = \frac{1}{\pi A e} \qquad \frac{1}{e} = \frac{1}{e_{theo} \, [1 - 2 (d/b)^2]} + 0.38 \, C_{D0} \, \pi A
```

A given `oswald_efficiency` replaces $`e`$. The published formula for the effect of sweep on $`e_{theo}`$ lacks a minus sign in its exponent; the code has it.

## Settings

| Input | Setting | Default |
| :--- | :--- | :--- |
| Airspeed [m/s] | `velocity` | Level flight at a lift coefficient of 0.5 |
| Altitude [m] | `altitude_m` | 0 |
| Oswald efficiency | `oswald_efficiency` | Estimated from the wing |
| Interference, gaps and leaks | `excrescence_fraction` | 0.1 |
| Transition Reynolds number | `transition_reynolds` | 500 000 |
| Largest laminar share | `max_laminar_fraction` | 0.5 |
| Main body, if several are at the origin | `body_name` | First of them |

## Saved Files

* `drag_breakdown.png`: zero-lift drag of every part, in counts.
* `drag_polar.png`: the polar and the lift-to-drag ratio, with the points of level flight and of the best glide.
* `drag_parts.csv`: surface, Reynolds number, friction, form factor, and the drag areas of the base, the transition, the rising tail and the whole of every part.

## How Close It Is

Lowest section drag of a NACA 2412 wing against XFOIL with free transition ($`N_{crit} = 9`$), which stands for a smooth surface in calm air:

| Reynolds number | XFOIL, smooth | This method | This method, all turbulent |
| ---: | ---: | ---: | ---: |
| 200 000 | 0.0098 | 0.0120 | 0.0157 |
| 400 000 | 0.0068 | 0.0096 | 0.0136 |
| 1 000 000 | 0.0055 | 0.0073 | 0.0114 |
| 3 000 000 | 0.0051 | 0.0080 | 0.0094 |
| 6 000 000 | 0.0051 | 0.0077 | 0.0083 |

The default is on the safe side of a smooth wing: 20 to 60 % above it. For a smooth composite wing, raise `transition_reynolds` to 1 to 3 million. For a rough or taped wing, or one behind a propeller, set it to 0.

## Limits

* No separation: the polar does not know the stall, and at high lift the real drag is higher.
* The lowest drag is at zero lift. A cambered wing has it at a small positive lift.
* No trim drag of the tail, no cooling drag, no propeller slipstream.
* An engine outside the bodies has no drag of its own: describe its nacelle as a body.
