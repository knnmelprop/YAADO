# STEP Cross-Section Slicer

* **Method class**: `GmshSliceAnalysis` in [`gmsh.py`](gmsh.py)
* **Fidelity**: Level 0 (exact geometry of the CAD model)
* **Status**: Repaired and verified

Cuts a STEP model of the vehicle with planes along its axis, using Gmsh's OpenCASCADE kernel, and measures every section:

* **Material area**: the solid material the plane cuts, holes excluded.
* **Outline area**: the area inside the outer outline with every hole filled. Parts inside each other (a grain in a casing) or touching each other (fins on a tube) count once. This is the area distribution for wave drag.
* **Equivalent diameter**: the diameter of the circle with the outline area.
* **Largest radius**: the distance from the axis to the farthest point of the outline, such as a fin tip.

The stations are the centers of equal slices, so the sum of their areas integrates the volume. The run compares that with the CAD kernel's own volume and says so if they differ by more than 2%.

The model's length, largest radius and body diameter are compared with the vehicle's body, fins and wings. A difference above `tolerance` is reported; nothing is changed. The body diameter is the median equivalent diameter between the nose and the tail cone, away from the wings, so fins on less than half of the body do not affect it. It is not compared if the vehicle has pods or booms.

| Input | Setting | Default |
| :--- | :--- | :--- |
| STEP file | `step_file` | First STEP file found |
| CAD axis along the vehicle | `axis` (`x`, `y` or `z`) | `x` |
| Nose at the positive end of the axis | `reverse` | `false` |
| Number of stations | `n_stations` | 60 |
| Accepted relative difference from the vehicle | `tolerance` | 0.05 |

Put STEP files in `Hangar/geometry` (any `Hangar` folder works); the Flight Deck lists them, together with STEP files saved by the vehicle's own runs. Lengths are read in the file's own unit. Export the CAD model as solid bodies: a model of open surfaces has no volume to cut.

A logged run saves `sections.csv`, a figure of the areas and radii, and Gmsh's output.

## Installing Gmsh

The slicer and the [Euler mesher](../mesher_methods/README.md) use [Gmsh](https://gmsh.info/). It is a Python package, so `uv sync` already installed it with YAADO. On Linux it also needs one system library. This takes about 5 minutes.

- [ ] 1. Install the system library (Linux only)
- [ ] 2. Check

> [!IMPORTANT]
> Open a terminal in the `YAADO` folder (the one you cloned; see [Installation](../../../../README.md#1-installation)). Type the commands exactly as shown, one line at a time, and press Enter after each one.

### 1. Install the system library

Pick your system.

<details>
<summary><b>Linux: Ubuntu, Debian, and WSL on Windows</b></summary>

```
sudo apt update
sudo apt install libglu1-mesa
```

Type your password when asked; nothing appears while you type, which is normal.

</details>

<details>
<summary><b>Linux: Fedora</b></summary>

> **Not tested yet.** Try the steps below. If they work, please open a pull request that replaces this note with the steps you used (see [CONTRIBUTING.md](../../../../CONTRIBUTING.md)). If they don't, open an issue and paste the error message.

```
sudo dnf install mesa-libGLU
```

</details>

<details>
<summary><b>Windows</b></summary>

> **Not tested yet.** Try the steps below. If they work, please open a pull request that replaces this note with the steps you used (see [CONTRIBUTING.md](../../../../CONTRIBUTING.md)). If they don't, open an issue and paste the error message.

The Gmsh package for Windows should bring everything it needs: skip to the check. If the check fails, install YAADO in WSL (Windows Subsystem for Linux) instead and follow the Ubuntu steps.

</details>

<details>
<summary><b>macOS</b></summary>

> **Not tested yet.** Try the steps below. If they work, please open a pull request that replaces this note with the steps you used (see [CONTRIBUTING.md](../../../../CONTRIBUTING.md)). If they don't, open an issue and paste the error message.

The Gmsh package for macOS should bring everything it needs: skip to the check.

</details>

### 2. Check

Run:

```
uv run python -c "from YAADO_Core.modules.airframe.gmsh_process import gmsh_problem; print(gmsh_problem() or 'Gmsh OK')"
```

✅ **Ready:** it prints `Gmsh OK`. The slicer and the mesher now show **[READY]** in the Flight Deck.

### Something went wrong?

| You see | Fix |
|---|---|
| `libGLU.so.1: cannot open shared object file` | Do step 1. |
| `libXcursor.so.1`, `libXft.so.2` or `libXinerama.so.1: cannot open shared object file` (a minimal Linux or WSL) | `sudo apt install libxcursor1 libxft2 libxinerama1` |
| `The gmsh Python package is not installed` | Run `uv sync` in the `YAADO` folder. |
| `No module named 'YAADO_Core'` | Open the terminal in the `YAADO` folder, then run the check again. |
| Something else | Open an issue with the full error message. |

Gmsh runs in a child process ([`gmsh_process.py`](../gmsh_process.py)), so a run can be cancelled at once and a Gmsh crash does not take YAADO with it.
