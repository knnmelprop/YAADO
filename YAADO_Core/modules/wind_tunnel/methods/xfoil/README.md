# XFOIL Section Polar

* **Method class**: `XFOILAnalysis` in [`xfoil_runner.py`](xfoil_runner.py)
* **Fidelity**: Level 1 (panel method coupled with an integral boundary layer)
* **Status**: Repaired and verified.

This module runs [XFOIL](https://web.mit.edu/drela/Public/web/xfoil/) (Drela, 1989) in batch mode on the section of **one** lifting surface that you pick from the vehicle: a wing (`Wings`) or a fin set (`Fins`). A plane or a rocket usually has several surfaces, so you choose one with `surface`. In the Flight Deck the parameter is a list of the vehicle's surfaces with their airfoils, for example `planar_equivalent: NACA0006` or `aft_control_fins: no airfoil`. Surfaces with an airfoil come first.

XFOIL solves the viscous flow around the 2-D section: lift, drag (friction and pressure), quarter-chord moment and the transition point at each angle of attack. It uses $`e^n`$ transition with the exponent `n_crit`, and the Karman-Tsien correction for compressibility.

* **Section:** a wing uses `airfoil_root`. A fin set uses its optional `airfoil` field. The `airfoil` setting overrides both, and a surface without an airfoil needs it. In the Flight Deck it is a list, right below the surface: blank uses the surface's own airfoil, and the entries are the vehicle's airfoils, common NACA sections and every `.dat` file in `Hangar/airfoils/`. In bare mode it is a NACA 4- or 5-digit designation (`NACA2412`, `NACA23012`) or the path of a coordinate file. Coordinate files are in Selig or Lednicer format, for example from the [UIUC database](https://m-selig.ae.illinois.edu/ads/coord_database.html). A relative path is resolved from the folder you run YAADO in.
* **Chord:** the mean aerodynamic chord of the surface. For a wing it comes from `span`, `aspect_ratio` and `taper_ratio`; for a fin set from `chord_root` and `chord_tip`.
* **Reynolds number:** $`Re = \rho V \bar{c} / \mu`$, with $`V = M a`$ and $`\rho`$, $`a`$, $`\mu`$ from the ISA atmosphere at `altitude_m`. Set `reynolds` to compare with wind tunnel data. `mach` then only sets the compressibility correction, and 0 is incompressible.

| Input | Setting | From the TOML | Default |
| :--- | :--- | :--- | :--- |
| Surface | `surface` | `[aero_surfaces.<name>]` | The only one, else required |
| Flight Mach | `mach` | - | 0.15 (at most 0.7) |
| Altitude [m] | `altitude_m` | - | 0 |
| Angles of attack [deg] | `alpha_start_deg`, `alpha_end_deg`, `alpha_step_deg` | - | -5 to 15 by 0.5 |
| Transition exponent | `n_crit` | - | 9 (average wind tunnel); 11-13 for clean free flight, 4-8 for turbulent air |
| Forced transition | `xtr_top`, `xtr_bottom` | - | 1 (free) |
| NeuralFoil overlay | `compare_neuralfoil` | - | off |
| Airfoil | `airfoil` | `airfoil_root` or `airfoil` | Required for a fin set without `airfoil` |
| Chord [m] | `chord` | Planform | Mean aerodynamic chord |
| Reynolds number | `reynolds` | - | From the flight condition |

The sweep starts at the angle nearest zero and goes up to the last angle. It then restarts from a fresh boundary layer and goes down to the first. An angle that does not converge is retried once, approached from 0.1° nearer zero after a fresh start. Angles that still fail are left out of the polar, and the run lists them. The upward sweep, the downward sweep and the retries are separate XFOIL calls of at most 20 s each. Near stall at higher Mach numbers XFOIL can diverge and slow down; such a call is stopped, keeps the angles it solved, and the run says so.

**Outputs:** $`C_{L,max}`$ and its angle, $`(L/D)_{max}`$ and its angle, $`C_{D,min}`$, the lift slope fitted from 2° below to 6° above the zero-lift angle, the zero-lift angle and the moment at zero lift. The run warns if the lift still rises at the last angle, because then stall lies beyond the sweep.

A logged run saves:
* `polar.png` and `polar.csv`: the section shape, the lift curve, the drag polar, $`C_L/C_D`$ and $`C_m`$;
* `polar_vs_reynolds.png` and `polar_vs_reynolds.csv`: the same section at 0.25, 0.5, 2 and 4 times the run's Reynolds number, which shows how sensitive it is to speed and size;
* `xfoil_input.txt`, `xfoil_output.log` and `xfoil_polar.txt`: the raw XFOIL input and output.

### Forced transition (trip)

By default the boundary layer turns turbulent where the $`e^n`$ criterion says (`n_crit`). `xtr_top` and `xtr_bottom` force it at a given $`x/c`$ instead, as a trip strip, a panel joint or insect residue does; transition can still happen earlier on its own. Run the section free and tripped (for example 0.05 on both sides) to see how much of its drag polar depends on keeping the flow laminar.

### NeuralFoil comparison

Tick **Compare NeuralFoil** (`compare_neuralfoil`) to overlay [NeuralFoil](https://github.com/peterdsharpe/NeuralFoil) on the same section, angles, $`Re`$, `n_crit` and trips. It is optional: install it with `uv sync --extra neuralfoil`. The run reports the RMS differences in $`C_L`$ and $`C_D`$, saves `neuralfoil.csv`, and warns when NeuralFoil's own confidence drops below 0.7 (common for very thin sections).

NeuralFoil is trained on XFOIL results, so agreement is not experimental validation. It has no Mach input; YAADO applies the Prandtl-Glauert factor to lift and moment, so compare at low Mach.

For example, NACA 2412 at $`Re = 5 \times 10^5`$, $`M = 0`$, `n_crit` 9, -4 to 10 deg:

| Transition | XFOIL $`C_{D,min}`$ | RMS $`C_L`$ difference | RMS $`C_D`$ difference |
|---|---|---|---|
| free | 0.0063 | 0.006 | 0.0001 |
| tripped at 0.05 | 0.0127 | 0.004 | 0.0001 |

### Comparison with wind tunnel data

NACA 0012 at $`Re = 6 \times 10^6`$, $`M = 0.15`$, against Ladson, NASA TM 4074 (1988), 180 grit trip, as distributed by the [Turbulence Modeling Resource](https://tmbwg.github.io/turbmodels/naca0012_val.html). XFOIL with `n_crit` 9:

![XFOIL against Ladson's NACA 0012 data](images/ladson_naca0012.png)

With transition tripped at 0.05, like the tunnel model, drag is within 5 % from -4 to 11 deg and about 7 % high at 12-13 deg. Lift agrees to about 0.01 within 2 deg of zero and is 6-8 % high from 4 to 13 deg. Leaving transition free instead underpredicts the drag by about a third near zero lift. This is one section at one high Reynolds number; it says nothing about low Reynolds numbers.

**Limits:**
* A 2-D section. A finite surface has a lower lift slope and an earlier stall, and it adds induced drag. Use a vortex-lattice method for the whole surface.
* Below a Reynolds number of about 50 000, laminar separation bubbles dominate and XFOIL is less reliable; the run warns.
* Only attached and lightly separated flow is credible. $`C_{L,max}`$ is usually somewhat optimistic.
* The Karman-Tsien correction is valid only below the critical Mach number of the section.

## Installing XFOIL

The XFOIL polar (`xfoil_polar`) starts the program `xfoil`, which you install on its own. This takes about 10 minutes.

- [ ] 1. Install XFOIL
- [ ] 2. Check

> [!IMPORTANT]
> Open a terminal in the `YAADO` folder (the one you cloned; see [Installation](../../../../../README.md#1-installation)). Type the commands exactly as shown, one line at a time, and press Enter after each one.

### 1. Install XFOIL

Pick your system.

<details>
<summary><b>Linux: Ubuntu, Debian, and WSL on Windows</b></summary>

The Ubuntu and Debian package of XFOIL stops on harmless floating-point exceptions (SIGFPE) at its first angle of attack. A small wrapper switches that off, so you install both.

1. Install XFOIL and a C compiler:
   ```
   sudo apt update
   sudo apt install xfoil gcc
   ```
2. Build the wrapper's helper and write the wrapper:
   ```
   mkdir -p ~/.local/lib ~/.local/bin
   echo 'void _gfortran_set_fpe(int v) { (void)v; }' | gcc -shared -fPIC -x c - -o ~/.local/lib/xfoil_nofpe.so
   printf '#!/bin/sh\nLD_PRELOAD="$HOME/.local/lib/xfoil_nofpe.so" exec /usr/bin/xfoil "$@"\n' > ~/.local/bin/xfoil
   chmod +x ~/.local/bin/xfoil
   ```
3. Make your terminal find the wrapper before the packaged XFOIL:
   ```
   echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
   ```
4. Close the terminal and open a new one in the `YAADO` folder. Run:
   ```
   which xfoil
   ```
   It names the wrapper in your home folder (`/home/<you>/.local/bin/xfoil`), not `/usr/bin/xfoil`.

</details>

<details>
<summary><b>Windows</b></summary>

> **Not tested yet.** Try the steps below. If they work, please open a pull request that replaces this note with the steps you used (see [CONTRIBUTING.md](../../../../../CONTRIBUTING.md)). If they don't, open an issue and paste the error message.

1. Download `XFOIL6.99.zip` from the [XFOIL page](https://web.mit.edu/drela/Public/web/xfoil/) and unpack it to `C:\XFOIL`, so that `C:\XFOIL\xfoil.exe` exists.
2. Open the Start menu, search for **Edit environment variables for your account**, select `Path`, click **Edit**, then **New**, and add `C:\XFOIL`.
3. Open a new terminal and run `xfoil`; type `QUIT` and press Enter to leave it.

</details>

<details>
<summary><b>macOS</b></summary>

> **Not tested yet.** Try the steps below. If they work, please open a pull request that replaces this note with the steps you used (see [CONTRIBUTING.md](../../../../../CONTRIBUTING.md)). If they don't, open an issue and paste the error message.

There is no official XFOIL build for macOS. Try building it from the source on the [XFOIL page](https://web.mit.edu/drela/Public/web/xfoil/) with `gfortran` (`brew install gcc`), or run YAADO in a Linux virtual machine and follow the Ubuntu steps.

</details>

### 2. Check

Run:

```
uv run python -c "from YAADO_Core.modules.wind_tunnel.methods.xfoil.xfoil_runner import xfoil_problem; print(xfoil_problem() or 'XFOIL OK')"
```

✅ **Ready:** it prints `XFOIL OK`. **XFOIL Section Polar** now shows **[READY]** in the Flight Deck. The XFOIL tests in `uv run pytest` skip themselves while no working XFOIL is found; CI installs XFOIL with this wrapper, so they run on every pull request.

### Something went wrong?

| You see | Fix |
|---|---|
| `XFOIL executable 'xfoil' not found on PATH` | Do step 1, then close and reopen the terminal. |
| `XFOIL stopped on a floating-point exception (SIGFPE)` | The packaged XFOIL comes first on `PATH`. Do steps 2 to 4 of the Ubuntu instructions; `which xfoil` must name the wrapper in `~/.local/bin`. |
| `exits with status 127` or `cannot open shared object file` | The wrapper cannot find its helper. Run step 2 again, without changing the commands. |
| `gcc: command not found` | `sudo apt install gcc` |
| Something else | Open an issue with the full error message. |

**Reference:** Drela, M., "XFOIL: An Analysis and Design System for Low Reynolds Number Airfoils", *Low Reynolds Number Aerodynamics*, Lecture Notes in Engineering 54, Springer, 1989.
