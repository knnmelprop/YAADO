# AVL Vortex Lattice

* **Method class**: `AVLAnalysis` in [`avl_runner.py`](avl_runner.py); the AVL model is built in [`avl_model.py`](avl_model.py)
* **Fidelity**: Level 1 (vortex-lattice method with a slender-body model)
* **Status**: Repaired and verified

This module models the whole vehicle in [AVL](https://web.mit.edu/drela/Public/web/avl/) (Drela and Youngren): the body, every fin set and every placed wing. It runs AVL through [OptVL](https://github.com/joanibal/optvl), a Python module built from AVL, which `uv sync` installs. AVL solves inviscid, linear potential flow with a Prandtl-Glauert correction, so it fits the subsonic part of a flight: launch, low-speed flight, descent and recovery, and drones and aircraft.

For each angle of attack of a sweep, it gives the lift, the induced drag and the pitching moment. At the design angle it adds the stability derivatives:
* the lift and moment slopes, $`C_{L_\alpha}`$ and $`C_{m_\alpha}`$, the neutral point and the static margin;
* the sideslip derivatives $`C_{Y_\beta}`$, $`C_{l_\beta}`$, $`C_{n_\beta}`$;
* the damping derivatives $`C_{m_q}`$, $`C_{l_p}`$, $`C_{n_r}`$;
* the derivatives of every control surface.

The derivatives are in stability axes, and the control derivatives are per radian.

## The AVL model

The model is built from the same outer shape as the [Gmsh mesher](../../../airframe/mesher_methods/README.md), so AVL, the mesh and SU2 see the vehicle in the same place. Coordinates are body axes from the nose tip: $`x`$ aft, $`y`$ to starboard, $`z`$ up.

* **Fins:** each fin is an AVL surface of its own, at its roll angle around the body. Any fin count works. `fin_roll_deg` turns every set, as in the mesher; by default an even set is a cross. With `carry_through` (the default), each fin continues inside the body to the axis with its root chord, the way a wing is carried through a fuselage in AVL. This gives the lift the body carries between opposite fins. Without it, each fin stops at the body and sheds a vortex at its root, as if it were an isolated small wing: ALVRJ's lift slope then drops from 10.5 to 4.5 /rad.
* **Wings:** a wing needs `root_le_from_nose`; without it, it is left out and the run says so. AVL gets the starboard half and mirrors it with `YDUPLICATE`. Every break of a wing is a section.
* **Sections:** AVL takes only the camber line of each section. A cambered airfoil is written as a coordinate file. A symmetric airfoil, and a fin without one, is a flat plate.
* **Body:** with `include_body` (the default), the body is an AVL body: a slender-body source and doublet line whose radius follows the body's profile. It gives the nose lift, the body's own pitching moment, and the upwash the body induces on the fins. Its centerline follows a tail that rises (`tail_rise`).
* **Control surfaces:** each control surface of the TOML becomes an AVL control variable, with a hinge at `1 - chord_fraction` and sections at its span fractions.
  * On a fin set, an `elevator` or `flap` pitches the vehicle: each fin deflects by the sine of its angle from up, so the fins pointing up and down do not move. A `rudder` yaws it, with the cosine. An `aileron` or `custom` control deflects every fin the same way, which rolls the vehicle.
  * On a wing, every control deflects the full amount, and the mirrored half of an aileron moves the other way.
  * A `tab` turns the same way as the control surface that carries it.
  * Control surfaces of one wing or fin set may touch but not overlap: AVL would add them up. The run refuses an overlap, and a surface that ends before it starts, and names the surfaces.
  * AVL matches control names of at most 15 characters, so longer names are shortened in the deck. The results use the TOML names.
* **Vortices:** `chordwise_vortices` along every chord, cosine-spaced. `spanwise_vortices` along the longest fin or wing half; shorter ones get fewer, so the vortices are about the same width everywhere. They are shared out over the spans between sections and gather at the root, the tip and the control-surface edges.

**References:** all moments are taken about the vehicle CG, `cg_from_nose` and `cg_z`.

* **A wing with `is_reference = true`** gives its area, mean aerodynamic chord and span, as is usual for aircraft. The static margin is then a share of the mean chord, and the run also reports the span efficiency of the lift, from AVL's Trefftz-plane drag:

```math
\mathrm{SM} = \frac{x_{np} - x_{ref}}{c_{ref}} \qquad e = \frac{C_L^2}{\pi \, (b_{ref}^2 / S_{ref}) \, C_{D,i}}
```

* **Without one**, as for SU2 and Barrowman, the force coefficients use the body's frontal area $`\pi d^2/4`$, and the moment coefficients the body diameter $`d`$ as both chord and span. The static margin is then in calibers.

| Input | Setting | From the TOML | Default |
| :--- | :--- | :--- | :--- |
| Mach number, below 0.6 | `mach` | - | 0.3 |
| Angles of attack [deg], within ±15 | `alpha_list_deg` | - | -4 to 10 by 2 |
| Design angle [deg] | `alpha_design_deg` | - | 4 |
| Model the body | `include_body` | Body | Yes |
| Fins through the body | `carry_through` | - | Yes |
| First fin from up [deg] | `fin_roll_deg` | - | A cross for an even set |
| Chordwise vortices | `chordwise_vortices` | - | 8 |
| Spanwise vortices of the longest panel | `spanwise_vortices` | - | 12 |
| Force reference area [m²] | `ref_area` | Reference wing, or body `diameter` | Wing area, or body frontal area |
| Reference chord [m] | `ref_length` | Reference wing, or body `diameter` | Mean aerodynamic chord, or body diameter |
| Reference span [m] | `ref_span` | Reference wing | Wing span, or `ref_length` |
| Moment reference point [m] | `cg_from_nose` | `mass_properties.cg_from_nose` | Nose tip |
| Main body, if several are at the origin | `body_name` | - | First of them |

## Seeing the model

A logged run saves three figures:
* `avl_model.png` shows the vortex lattice and the body exactly as AVL built them, in top, side and rear views and in 3-D, with the moment reference point and the neutral point. The panel corners are read back from AVL, so this is what AVL solved, not what YAADO meant to write.
* `loading.png` colors every panel by its pressure difference $`\Delta C_p`$ at the design angle and plots the spanwise loading $`c \, c_l / c_{ref}`$ of every surface.
* `coefficients.png` plots $`C_L`$ and $`C_m`$ against the angle of attack, and the induced drag polar.

It also saves `sweep.csv` and `controls.csv` in the run's `artifacts/` folder. With them it saves the AVL input itself: the deck `<vehicle>.avl`, the airfoil files and the body profile `<body>_body.dat`. The deck names the other files without a folder, so it opens in the original AVL from that folder. In AVL, `OPER` and then `G` draw the geometry:

```
cd FlightLogs/<vehicle>/avl_vortex_lattice_<time>/artifacts
avl <vehicle>.avl
```

`avl_console.log` holds anything AVL printed. If AVL reports a file it cannot read, the run stops with that message instead of solving without it.

## Verification

* **Rectangular wing:** an untapered, unswept flat wing of aspect ratio 8 has $`C_{L_\alpha}`$ = 4.56 /rad. That is 7% under Helmbold's lifting-line value of 4.91 /rad, which runs a few percent high at this aspect ratio, and it changes by less than 0.1% from 4 by 8 to 24 by 60 vortices. The neutral point is at 0.24 chords and the span efficiency is 0.97. A test checks this case.

* **Rockets:** both examples at Mach 0.3 with the default model, against Barrowman, against slender-body theory, and against SU2 Euler:

| Mach 0.3 | ALVRJ $`C_{N_\alpha}`$ [1/rad] | ALVRJ static margin [cal] | Harpoon $`C_{N_\alpha}`$ [1/rad] | Harpoon static margin [cal] |
| :--- | ---: | ---: | ---: | ---: |
| AVL | 10.5 | +3.43 | 16.4 | -0.40 |
| Barrowman | 7.2 | +2.83 | 13.6 | +0.55 |
| Slender-body interference | 11.1 | +3.78 | 21.6 | +0.98 |
| SU2 Euler, not converged | 10.1 | +4.21 | 17.4 | -0.10 |

The slender-body row takes Barrowman's fin slope, divides it by Barrowman's interference factor $`1 + \tau`$ and multiplies it by Spreiter's wing-body factor, with $`\tau = r/(r+s)`$, then adds the nose's 2 /rad:

```math
K = \frac{1 - \tau^2 + \tau^4}{(1 - \tau)^2}
```

Barrowman's $`1 + \tau`$ leaves out the lift the body carries between the fins, which slender-body theory and AVL include. On ALVRJ, with one fin set, AVL is within 5% of slender-body theory. On the Harpoon, the tail fins sit in line behind the mid-body wings and fly in their downwash, which AVL and SU2 model and Barrowman and the slender-body row do not: in AVL the tail fins add about 7.8 /rad on their own but 3.1 /rad behind the wings. SU2 at Mach 2 finds the same loss: 4.3 /rad alone and 1.9 /rad behind the wings (issue #162). AVL's neutral point there, 1.91 m, lies between SU2's aerodynamic centers of 2.02 m at Mach 0.3 and 1.89 m at Mach 2. At Mach 0.3, SU2's compressible solver stopped at its 3000-iteration limit without converging, so its row is a rough check only.

**Limits:**
* Mach below about 0.6: the Prandtl-Glauert correction fails toward transonic flow. Use SU2 or the supersonic stability methods above it.
* Attached, linear flow: no stall and no body vortices, so angles of attack beyond about 15° are not credible.
* Inviscid: the drag is induced drag only. Add skin friction, base drag and the drag of thickness for total drag.
* The body model is slender-body theory. It does not see the base, flow separation or the cross-flow lift of a body at higher angles.
* A rising tail makes the vehicle too nose-down. AVL multiplies the slope of the centerline by the change of the cross-section, and leaves out the opposite force where the centerline bends. On the airplane template it finds a pitching moment coefficient of -0.067 from the rise, and slender-body theory -0.026, so the airplane trims about 2° too low. The static margin is hardly affected.
* AVL needs at least one fin set or placed wing; it cannot solve a body alone.
* Wakes are flat and leave along $`x`$. A wake that passes close to a surface behind it, as from a front fin set onto a tail fin set in line with it, gives a kink in that surface's loading.

**Reference:** Drela, M. and Youngren, H., *AVL 3.36 User Primer*, MIT.

## Installing AVL

The AVL vortex lattice (`avl_vortex_lattice`) uses the `optvl` Python package. `uv sync` installs it with the rest of YAADO (see [Installation](../../../../../README.md#1-installation)), from ready-built wheels for Linux, Windows and macOS. You do not need to install AVL itself.

Check it in a terminal in the `YAADO` folder:

```
uv run python -c "from YAADO_Core.modules.wind_tunnel.methods.avl.avl_runner import avl_problem; print(avl_problem() or 'AVL OK')"
```

✅ **Ready:** it prints `AVL OK`. **AVL Vortex Lattice** now shows **[READY]** in the Flight Deck.

### Something went wrong?

| You see | Fix |
|---|---|
| `The optvl Python package is not installed` | Run `uv sync`. |
| `OptVL does not load` | Your Python or system has no OptVL wheel. Check that `uv run python --version` is 3.9 to 3.14, and open an issue with the message. |

The original AVL is only needed to open a saved deck yourself. Get it from the [AVL page](https://web.mit.edu/drela/Public/web/avl/).
