# OpenVSP Model

* **Method class**: `OpenVSPExporter` in [`openvsp.py`](openvsp.py)
* **Fidelity**: Level 1 (parametric geometry)
* **Status**: Repaired and verified

This module turns a vehicle into an [OpenVSP](https://openvsp.org/) model, so you can open it in OpenVSP to look at it, change it, or analyse it there, for example with VSPAERO, CompGeom or the CFD mesher.

It always writes an OpenVSP script (`<vehicle>.vspscript`) that builds the model. If OpenVSP's script runner `vspscript` is on your `PATH`, the run also builds the model with it:
* it saves `<vehicle>.vsp3`;
* it measures the model with CompGeom;
* it exports the surface as STL;
* it compares OpenVSP's volumes with YAADO's own shape.

Without OpenVSP, run the script yourself later.

## The model

The model is built from the same outer shape as the [Gmsh mesher](../mesher_methods/README.md) and the AVL vortex lattice, so OpenVSP sees the vehicle the same way. Lengths are in meters, in body axes from the nose tip: $`x`$ aft, $`y`$ to starboard, $`z`$ up.

* **Body:** a fuselage geom with a point at the nose tip and circular sections along the profile. There are 16 sections along the nose, closer together at its tip and base, and one at the base. A smooth tail has 16 along its curve, and the sections of a rising tail are lifted. They are joined by straight lines, so the cylinder stays a cylinder. A `transition_length` gives a cone between the nose and the body; without one, a nose narrower than the body ends in a flat ring. The base is a flat cap. Pods, booms and tail cones are included.
* **Fins:** one wing geom per fin, turned about $`x`$ to the fin's roll angle. Its root lies just inside the body, as in the mesher, so OpenVSP joins the two without slivers. `fin_roll_deg` turns every set; by default an even set is a cross.
* **Wings:** a wing needs `root_le_from_nose`; without it, it is left out and the run says so. A wing is one geom that OpenVSP mirrors about $`y = 0`$ unless it has `mirrored = false`, with its dihedral as a turn about $`x`$, and its incidence and twist in its sections. Every break starts a new section.
* **Sections:** every section is given as airfoil points: NACA sections, coordinate files, and the double wedge of a fin without an airfoil. OpenVSP fits a curve through the points, so a straight-sided section gets points along each side and its corners twice.

| Input | Setting | From the TOML | Default |
| :--- | :--- | :--- | :--- |
| Build the model with OpenVSP, if installed | `build_model` | - | Yes |
| Lifting surfaces to include | `surfaces` (`none` for the body alone) | Fins and wings | Every placed one |
| First fin from up [deg] | `fin_roll_deg` | - | A cross for an even set |
| Thickness of fins without one | `fin_thickness_ratio` | `airfoil` or `thickness_ratio` | 0.04 |
| Body, if the vehicle has several | `body_name` | - | First body |

## What a run saves

In the run's `artifacts/` folder:
* `<vehicle>.vspscript`: the script. It builds the model, saves `<vehicle>.vsp3`, writes CompGeom's table `<vehicle>_compgeom.csv` and exports `<vehicle>.stl`.
* With OpenVSP installed: those three files and `openvsp.log`, OpenVSP's console output.

With OpenVSP installed, it also saves `figures/openvsp_model.png`: OpenVSP's surface in top, side and rear views and in 3-D.

Open the model in OpenVSP's window with:

```
vsp <vehicle>.vsp3
```

To build it yourself, run `vspscript -script <vehicle>.vspscript` in the `artifacts/` folder, or choose File > Run Script in OpenVSP.

**Checks:** OpenVSP's volume of each component is compared with YAADO's. For the body, that is the volume of its profile. For fins and wings, it is the section area times the chord squared, over the span from the root inside the body. A component more than 2% off gives a warning. A whole model more than 2% off stops the run. So does a body whose surface area is more than 5% off: a body that folds back on itself keeps its volume. OpenVSP errors in the script also stop the run, with OpenVSP's message.

## Verification

With OpenVSP 3.57.1, the volume of each model against YAADO's shape:

| Vehicle | Whole model | Body | Fins | Wing |
| :--- | ---: | ---: | ---: | ---: |
| AGM-84 Harpoon example (two cross fin sets) | -0.31% | -0.32% | +0.07% | - |
| ALVRJ example | -0.32% | -0.32% | +0.07% | - |
| Test vehicle: hemispherical nose with a step, three NACA 0010 fins, tapered NACA 2412 wing with 4° dihedral | -0.20% | -0.28% | -0.55% | +0.90% |
| Velis Electro example (tail cone, high wing, T-tail) | -0.40% | - | - | - |

The body is short mostly by the area a 49-sided polygon misses from a circle (0.27%), which is OpenVSP's tessellation; the straight lines between the nose sections take the rest. A double-wedge fin is within 0.07% of its exact volume. Tests repeat these checks wherever OpenVSP is installed.

**Limits:**
* Bodies of revolution; protrusions beyond `length` are left out.
* Control surfaces are not marked.
* Mass properties are not set; give the geoms a density in OpenVSP for its mass analysis.

## Installing OpenVSP

The OpenVSP model (`openvsp_model`) writes its script without OpenVSP. To build the `.vsp3` and the picture, it needs OpenVSP's script runner `vspscript` on your `PATH`. Version 3.57.1 is tested.

- [ ] 1. Install OpenVSP
- [ ] 2. Check

> [!IMPORTANT]
> Open a terminal in the `YAADO` folder (the one you cloned; see [Installation](../../../../README.md#1-installation)). Type the commands exactly as shown, one line at a time, and press Enter after each one.

### 1. Install OpenVSP

Pick your system.

<details>
<summary><b>Linux: Ubuntu 24.04 or 26.04, and WSL on Windows</b></summary>

1. Check your Ubuntu version:
   ```
   lsb_release -rs
   ```
2. Download the package for that version from the [OpenVSP download page](https://openvsp.org/download.php), for example `OpenVSP-3.57.1-Ubuntu-24.04_amd64.deb` (about 150 MB). The page asks for nothing; the e-mail field is optional.
3. Install it from the folder you downloaded it to:
   ```
   sudo apt install ./OpenVSP-3.57.1-Ubuntu-24.04_amd64.deb
   ```
   This installs the libraries it needs and puts `vsp` and `vspscript` in `/usr/local/bin`.

**Without sudo:** unpack the package into your home folder and put a small wrapper on your `PATH`. The wrapper needs `libcminpack.so.1`, from Ubuntu's `libcminpack1` package. Get it without sudo with `apt download libcminpack1` and `dpkg-deb -x`, then copy it into `~/.local/opt/openvsp-3.57.1/lib`.
   ```
   mkdir -p ~/.local/opt/openvsp-3.57.1/lib ~/.local/bin
   dpkg-deb -x OpenVSP-3.57.1-Ubuntu-24.04_amd64.deb ~/.local/opt/openvsp-3.57.1
   printf '#!/bin/sh\nexport LD_LIBRARY_PATH="$HOME/.local/opt/openvsp-3.57.1/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"\nexec "$HOME/.local/opt/openvsp-3.57.1/opt/OpenVSP/vspscript" "$@"\n' > ~/.local/bin/vspscript
   chmod +x ~/.local/bin/vspscript
   ```

</details>

<details>
<summary><b>Windows</b></summary>

> **Not tested yet.** Try the steps below. If they work, please open a pull request that replaces this note with the steps you used (see [CONTRIBUTING.md](../../../../CONTRIBUTING.md)). If they don't, open an issue and paste the error message.

1. Download the Windows zip from the [OpenVSP download page](https://openvsp.org/download.php) and unpack it, for example to `C:\OpenVSP`, so that `C:\OpenVSP\vspscript.exe` exists.
2. Open the Start menu, search for **Edit environment variables for your account**, select `Path`, click **Edit**, then **New**, and add that folder.
3. Open a new terminal and run `vspscript -help`.

</details>

<details>
<summary><b>macOS</b></summary>

> **Not tested yet.** Try the steps below. If they work, please open a pull request that replaces this note with the steps you used (see [CONTRIBUTING.md](../../../../CONTRIBUTING.md)). If they don't, open an issue and paste the error message.

1. Download the macOS build from the [OpenVSP download page](https://openvsp.org/download.php) and unpack it.
2. Add the folder that holds `vspscript` to your `PATH` in `~/.zshrc`, for example `export PATH="$HOME/OpenVSP:$PATH"`, and open a new terminal.

</details>

### 2. Check

Run:

```
uv run python -c "from YAADO_Core.modules.airframe.generator_methods.openvsp import openvsp_status; v, p = openvsp_status(); print(p or f'OpenVSP {v} OK')"
```

✅ **Ready:** it prints `OpenVSP 3.57.1 OK`, or your version. **OpenVSP Model** now shows `OpenVSP` and its version in the Flight Deck instead of "script only". The OpenVSP tests in `uv run pytest` skip themselves while no working OpenVSP is found. CI installs OpenVSP, so they run on every pull request.

### Something went wrong?

| You see | Fix |
|---|---|
| `'vspscript' is not on PATH` | Do step 1, then close and reopen the terminal. `which vspscript` must name it. |
| `error while loading shared libraries: libcminpack.so.1` | Install `libcminpack1` with apt, or follow the steps without sudo above. |
| `desktop-file-install: command not found` while installing the package | Run `sudo apt install desktop-file-utils`, then `sudo dpkg --configure openvsp`. |
| `OpenVSP at ... exits with status ...` | Run `vspscript -help` yourself to see OpenVSP's own message. |
