# SU2 Flow and Configuration Decks

* **Method classes**: `SU2Analysis` in [`su2_runner.py`](su2_runner.py) runs SU2; `SU2ConfigGeneration` in [`su2_config_template.py`](su2_config_template.py) only writes decks
* **Fidelity**: Level 2 (compressible CFD: Euler, laminar Navier-Stokes, or RANS)
* **Status**: Repaired and verified

## Flow models

Pick the equations with `flow_model`. There is no default, because each model answers a different question, and a run without it stops:

| `flow_model` | Solves | Gives | Leaves out |
| :--- | :--- | :--- | :--- |
| `euler` | Inviscid flow | Wave drag, lift, moment, aerodynamic center, in seconds to minutes | Skin friction; the base drag is not reliable |
| `navier_stokes` | Laminar flow | The same, and laminar skin friction | Turbulence, so the friction is far too low at the Reynolds numbers of most flights |
| `rans` | Turbulent flow, with the `turbulence_model` | The same, and turbulent skin friction | Transition: the flow is turbulent from the nose tip on. The base pressure is only a rough value |

`rans` needs a `turbulence_model`: `sa` (Spalart-Allmaras, one equation, the more robust one) or `sst` (Menter SST-2003m, two equations). The other flow models take none.

The viscous models use adiabatic no-slip walls, Sutherland's viscosity with the constants of the ISA, and the Reynolds number of the flight altitude and the body length. They need a mesh with [boundary-layer cells](../../../airframe/mesher_methods/README.md#boundary-layer-cells): the run makes one, sized for its highest Mach number, and refuses a saved mesh without them.

## Running SU2 (`su2`)

`SU2Analysis` does the whole chain: it meshes the vehicle with the [Gmsh mesher](../../../airframe/mesher_methods/README.md) (or takes a mesh saved by it), writes one deck per case, runs `SU2_CFD` on each, and reads the last row of each history file:

* **Per case:** $`C_D`$, $`C_L`$, $`C_m`$ about the moment point (nose up positive), the axial and normal force coefficients $`C_A`$ and $`C_N`$, and the drag without the base. Viscous cases also give the pressure drag and the friction drag, from SU2's forces breakdown. RANS cases also give the $`y^+`$ that 95% of the wall nodes stay below; above 5 the run warns you.
* **Per Mach number:** $`C_D`$ at the angle of attack nearest zero, and, from two or more angles, the slopes $`C_{N_\alpha}`$ and $`C_{m_\alpha}`$ (least-squares lines), which place the aerodynamic center at $`x_{ac} = x_{ref} - L_{ref} \, C_{m_\alpha} / C_{N_\alpha}`$.

**Convergence:** a case has converged when it passes one of two checks, and `coefficients.csv` says which one:

1. `residual`: the density residual is 8 orders of magnitude below the freestream density. An Euler case stops there.
2. `drag`: $`C_D`$ changed by at most 0.1% over the last 200 iterations. A viscous case stops there, because its residual often levels off earlier.

Cases that pass neither, or whose residual falls fewer than 3 orders, are reported.

| Input | Setting | Default |
| :--- | :--- | :--- |
| Flow model | `flow_model` (`euler`, `navier_stokes`, `rans`) | None: set it |
| Turbulence model of `rans` | `turbulence_model` (`sa`, `sst`) | None: set it for `rans` |
| Mach numbers, 0.3 to 10 | `mach_list` | 2.0 |
| Angles of attack [deg] | `alpha_list_deg` | 0, 4 |
| Altitude [m] | `altitude_m` | 0 |
| Saved mesh | `mesh_file` | Mesh the vehicle now |
| Resolution of a new mesh | `cells_per_diameter` | 16 |
| Lifting surfaces of a new mesh | `surfaces` | Every placed one |
| Thickness of fins without one | `fin_thickness_ratio` | 0.04 |
| $`y^+`$ of the first cell of a new viscous mesh | `y_plus` | 1 |
| Growth of its layers | `layer_growth` | 1.2 |
| Number of its layers | `n_layers` | As many as cover the boundary layer |
| Iteration limit per case | `iterations` | 3000 |
| SU2 threads | `threads` | Half of the processors |
| Moment reference point [m] | `cg_from_nose` | `mass_properties.cg_from_nose` |

A logged run saves the mesh, the decks, SU2's log and history of every case, the forces breakdown of viscous cases, the surface solution (`surface_*.csv` and `.vtu`, for ParaView), `coefficients.csv`, and figures of the coefficients and the convergence.

## Verification

**Euler:** on a 10° cone-cylinder at Mach 2, the forebody drag (the cone's surface pressure) is 2.3% below the Taylor-Maccoll value $`C_p = 0.1045`$ at 10 cells per diameter. A test repeats this check wherever SU2 and Gmsh are installed; another one runs a short RANS case on a mesh with boundary-layer cells.

**Viscous:** the same cone-cylinder, 1.17 m long and 0.2 m in diameter, at Mach 2 at sea level ($`Re_L = 5.4 \times 10^7`$), on 12 processor cores. The pressure drag is that of the airframe without the base:

| Flow | Cells per diameter | Nodes | Pressure $`C_D`$ | Friction $`C_D`$ | $`y^+`$ (95%) | Time |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `euler` | 12 | 8,494 | 0.1021 | - | - | 11 s |
| `navier_stokes` | 12 | 101,773 | 0.1044 | 0.0047 | - | 5 min |
| `rans`, `sa` | 12 | 101,773 | 0.1056 | 0.0320 | 0.70 | 2.5 min |
| `rans`, `sst` | 12 | 101,773 | 0.1055 | 0.0313 | 0.69 | 2.5 min |
| `rans`, `sa` | 20 | 264,517 | 0.1053 | 0.0321 | 0.71 | 8 min |
| Theory | | | 0.1045 | 0.0310 turbulent, 0.0030 laminar | | |

The theory is Taylor-Maccoll for the pressure and a flat plate of the same wetted area and length for the friction (van Driest II; reference temperature for laminar flow). On the cylinder, which is nearly a flat plate, the turbulent friction follows van Driest II within a few percent. On the cone it is higher, as it should be: the boundary layer is thinner there and the flow outside it denser.

![Turbulent skin friction along the cone-cylinder, against a flat plate](images/skin_friction_cone.png)

The laminar friction agrees with the flat plate only on the cylinder. Its boundary layer is so thin that this mesh smears the short peaks at the shoulder and at the edge of the base, and the total comes out about 60% too high. Refine the mesh before you use laminar friction.

**Whole vehicle:** the Harpoon example at Mach 2 at sea level ($`Re_L = 1.8 \times 10^8`$), `rans` with `sa`, 12 cells per diameter: 879,200 prisms and 101,465 tetrahedra, 471,066 nodes, 1,133 iterations in 25 minutes on 12 cores. $`y^+`$ stays below 0.92 on 95% of the wall. The friction drag is 0.090; flat plates for the body, the wings and the fins add up to 0.096. The pressure drag is 0.203 without the base, and 0.249 on the base.

![Pressure and skin friction on the Harpoon example at Mach 2](images/harpoon_rans.png)

**Convergence:** all viscous runs went on for hundreds of iterations or more after they had met the `drag` check. $`C_D`$ then changed by another 0.04% to 0.22%.

**Base:** between 12 and 20 cells per diameter the drag of the base still changes from 0.267 to 0.252, and steady RANS is not accurate in the wake of a blunt base anyway. Compare vehicles without it.

## Decks only (`su2_decks`)

This module writes one [SU2](https://su2code.github.io/) configuration deck per pair of Mach number and angle of attack: every Mach number gets every angle. The decks set up the chosen flow model (JST scheme) for the freestream of the ISA atmosphere at `altitude_m`. Use them to run SU2 on another computer, such as a cluster.

* **References:** the force coefficients use the body's frontal area $`\pi d^2/4`$, and the moment coefficients the body diameter $`d`$, about the vehicle CG from `mass_properties`. A wing with `is_reference = true` replaces them with its area and mean aerodynamic chord. Without a CG the moments are taken about the nose tip, and the run says so.
* **Mesh:** every deck reads `airframe.su2`, with the wall markers `airframe` and `base` and the far-field marker `farfield`, as the Gmsh mesher writes them. Viscous decks need a mesh made with `boundary_layers=true` for the same Mach number and altitude; the run says which values. For a half model the decks add the marker `symmetry` and halve `REF_AREA`, so that the coefficients stay those of the whole vehicle. `domain=auto` decides as the mesher does with its defaults: half if the vehicle is symmetric about $`y = 0`$. A half model has no meaningful side force, rolling or yawing moment.
* **Option names** follow SU2 v8. A test has `SU2_CFD` read a deck of each kind in a dry run, because SU2_CFD stops on an unknown option. CI installs the v8.5.0 release, so this test, the cone check and a short RANS run happen on every pull request.

| Input | Setting | From the TOML | Default |
| :--- | :--- | :--- | :--- |
| Flow model | `flow_model` (`euler`, `navier_stokes`, `rans`) | - | None: set it |
| Turbulence model of `rans` | `turbulence_model` (`sa`, `sst`) | - | None: set it for `rans` |
| Mach numbers | `mach_list` | - | 0.8, 1.5, 2.0, 2.5, 3.0 |
| Angles of attack [deg] | `alpha_list_deg` | - | 0 |
| Altitude [m] | `altitude_m` | - | 0 |
| Force reference area [m²] | `ref_area` | Reference wing, or body `diameter` | Wing area, or body frontal area |
| Moment reference length [m] | `ref_length` | Reference wing, or body `diameter` | Mean aerodynamic chord, or body diameter |
| Moment reference point [m] | `cg_from_nose` | `mass_properties.cg_from_nose` | Nose tip |
| Half or full model mesh | `domain` (`auto`, `half`, `full`) | Fins and wings | `auto` |
| Body, if the vehicle has several | `body_name` | - | First body |

A logged run saves the decks (for example `su2_mach2p50_aoam2p00.cfg` for Mach 2.5 at -2°) and `run_manifest.json`, which lists every case, in the run's `artifacts/` folder. Run a case with `SU2_CFD su2_mach2p50_aoa0p00.cfg` in a folder that also holds the mesh.

**Limits:**
* `euler` has no skin friction, and its base drag is unreliable. The history lists `CD(airframe)` and `CD(base)` separately; add a friction and a base drag estimate for total drag, or use `rans`.
* No transition, wall functions or heat transfer, and no wake refinement behind the base.
* The solvers are compressible: they suit transonic and supersonic flow. Below about Mach 0.3 use a low-speed method such as XFOIL for sections.

**Reference:** Economon, T. D. et al., "SU2: An Open-Source Suite for Multiphysics Simulation and Design", *AIAA Journal* 54(3), 2016.

## Installing SU2

The SU2 run (`su2`) starts the program `SU2_CFD`, which you install on its own. YAADO is tested with SU2 v8.5.0. This takes about 10 minutes.

- [ ] 1. Download SU2 and add it to your terminal
- [ ] 2. Check

> [!IMPORTANT]
> Open a terminal in the `YAADO` folder (the one you cloned; see [Installation](../../../../../README.md#1-installation)). Type the commands exactly as shown, one line at a time, and press Enter after each one.

### 1. Download SU2 and add it to your terminal

Pick your system.

<details>
<summary><b>Linux: Ubuntu, Debian, and WSL on Windows</b></summary>

1. Install the tools for downloading and unpacking:
   ```
   sudo apt update
   sudo apt install curl unzip
   ```
2. Download SU2 into a folder of its own and unpack it. The download holds a second zip file, so unpack twice:
   ```
   mkdir -p ~/.local/opt/su2-8.5.0
   cd ~/.local/opt/su2-8.5.0
   curl -LO https://github.com/su2code/SU2/releases/download/v8.5.0/SU2-v8.5.0-linux64-omp.zip
   unzip SU2-v8.5.0-linux64-omp.zip
   unzip linux64-omp.zip
   ```
3. Tell your terminal where SU2 is. These two lines add it to your terminal's start-up file, `~/.bashrc`:
   ```
   echo 'export SU2_RUN="$HOME/.local/opt/su2-8.5.0/bin"' >> ~/.bashrc
   echo 'export PATH="$SU2_RUN:$PATH"' >> ~/.bashrc
   ```
4. Close the terminal and open a new one in the `YAADO` folder. Run:
   ```
   SU2_CFD --help
   ```
   The first line is `SU2 v8.5.0 "Harrier", The Open-Source CFD Code`.

</details>

<details>
<summary><b>Windows</b></summary>

> **Not tested yet.** Try the steps below. If they work, please open a pull request that replaces this note with the steps you used (see [CONTRIBUTING.md](../../../../../CONTRIBUTING.md)). If they don't, open an issue and paste the error message.

1. Download `SU2-v8.5.0-win64-omp.zip` from the [SU2 v8.5.0 release](https://github.com/su2code/SU2/releases/tag/v8.5.0) and unpack it to `C:\SU2`. If it holds a second zip file, unpack that too.
2. Find the folder that holds `SU2_CFD.exe`, for example `C:\SU2\bin`.
3. Open the Start menu, search for **Edit environment variables for your account**, and add a variable `SU2_RUN` with that folder as its value. Also add the folder to `Path`.
4. Open a new terminal and run `SU2_CFD --help`.

</details>

<details>
<summary><b>macOS</b></summary>

> **Not tested yet.** Try the steps below. If they work, please open a pull request that replaces this note with the steps you used (see [CONTRIBUTING.md](../../../../../CONTRIBUTING.md)). If they don't, open an issue and paste the error message.

1. Download `SU2-v8.5.0-macos64.zip` from the [SU2 v8.5.0 release](https://github.com/su2code/SU2/releases/tag/v8.5.0), and unpack it to `~/.local/opt/su2-8.5.0` (unpack a second zip file inside it too).
2. Add it to your terminal (macOS uses `zsh`):
   ```
   echo 'export SU2_RUN="$HOME/.local/opt/su2-8.5.0/bin"' >> ~/.zshrc
   echo 'export PATH="$SU2_RUN:$PATH"' >> ~/.zshrc
   ```
3. Open a new terminal and run `SU2_CFD --help`. If macOS refuses to open it because the developer cannot be verified, run `xattr -dr com.apple.quarantine ~/.local/opt/su2-8.5.0` once. On an Apple Silicon Mac, a build for Intel processors may also need Rosetta: `softwareupdate --install-rosetta`.

</details>

### 2. Check

Run:

```
uv run python -c "from YAADO_Core.modules.wind_tunnel.methods.su2.su2_runner import su2_problem; print(su2_problem() or 'SU2 OK')"
```

✅ **Ready:** it prints `SU2 OK`. **SU2 Flow** now shows **[READY]** in the Flight Deck.

### Something went wrong?

| You see | Fix |
|---|---|
| `SU2_CFD not found on PATH or in $SU2_RUN` | Do step 1, then close and reopen the terminal. Check with `echo $SU2_RUN` that it names the folder holding `SU2_CFD`. |
| `SU2_CFD --help` gives `command not found`, but the file exists | Close and reopen the terminal, so that it reads `~/.bashrc` again. |
| `Permission denied` | `chmod +x ~/.local/opt/su2-8.5.0/bin/SU2_CFD` |
| `uses instructions this processor lacks` or `Illegal instruction` | Your processor is too old for the release build. Build SU2 from source instead: follow the [SU2 build instructions](https://su2code.github.io/docs_v7/Build-SU2-Linux-MacOS/) with the source of [v8.5.0](https://github.com/su2code/SU2/tree/v8.5.0), then point `SU2_RUN` at the folder holding your `SU2_CFD`. |
| `is too old: the decks need v8 or newer` | Another SU2 comes first on `PATH`. Put the v8.5.0 folder first, as in step 1. |
| Something else | Open an issue with the full error message. |

The OpenMP build needs no MPI. YAADO runs it with half of your processor's threads unless you set `threads`.
