# SU2 Euler Flow and Configuration Decks

* **Method classes**: `SU2EulerAnalysis` in [`su2_euler.py`](su2_euler.py) runs SU2; `SU2ConfigGeneration` in [`su2_config_template.py`](su2_config_template.py) only writes decks
* **Fidelity**: Level 2 (compressible Euler CFD)
* **Status**: Repaired and verified

## Running SU2 (`su2_euler`)

`SU2EulerAnalysis` does the whole chain: it meshes the vehicle with the [Gmsh mesher](../../../airframe/mesher_methods/README.md) (or takes a mesh saved by it), writes one deck per case, runs `SU2_CFD` on each, and reads the last row of each history file:

* **Per case:** $`C_D`$, $`C_L`$, $`C_m`$ about the moment point (nose up positive), the axial and normal force coefficients $`C_A`$ and $`C_N`$, and the drag without the base. The residual drop and the iterations show whether the case converged.
* **Per Mach number:** $`C_D`$ at the angle of attack nearest zero, and, from two or more angles, the slopes $`C_{N_\alpha}`$ and $`C_{m_\alpha}`$ (least-squares lines), which place the aerodynamic center at $`x_{ac} = x_{ref} - L_{ref} \, C_{m_\alpha} / C_{N_\alpha}`$.
* A case has converged when the density residual is 8 orders of magnitude below the freestream density. Cases that stop at the iteration limit, or whose residual falls fewer than 3 orders, are reported.

| Input | Setting | Default |
| :--- | :--- | :--- |
| Mach numbers, 0.3 to 10 | `mach_list` | 2.0 |
| Angles of attack [deg] | `alpha_list_deg` | 0, 4 |
| Altitude [m] | `altitude_m` | 0 |
| Saved mesh | `mesh_file` | Mesh the vehicle now |
| Resolution of a new mesh | `cells_per_diameter` | 16 |
| Lifting surfaces of a new mesh | `surfaces` | Every placed one |
| Thickness of fins without one | `fin_thickness_ratio` | 0.04 |
| Iteration limit per case | `iterations` | 3000 |
| SU2 threads | `threads` | Half of the processors |
| Moment reference point [m] | `cg_from_nose` | `mass_properties.cg_from_nose` |

A logged run saves the mesh, the decks, SU2's log and history of every case, the surface solution (`surface_*.csv` and `.vtu`, for ParaView), `coefficients.csv`, and figures of the coefficients and the convergence.

**Verification:** on a 10° cone-cylinder at Mach 2, the forebody drag (the cone's surface pressure) is 2.3% below the Taylor-Maccoll value $`C_p = 0.1045`$ at 10 cells per diameter. A test repeats this check wherever SU2 and Gmsh are installed.

### Installing SU2

Download the build for your system from the [SU2 releases](https://github.com/su2code/SU2/releases) (YAADO is checked with v8.5.0; on Linux `SU2-v8.5.0-linux64-omp.zip`), unpack it, and put its `bin` folder on `PATH`, or point the `SU2_RUN` environment variable at it. The OpenMP build needs no MPI. A processor without the instructions the release was built for stops it at once (illegal instruction); YAADO reports this, and SU2 then has to be built from source for that machine: follow the [SU2 build instructions](https://su2code.github.io/docs_v7/Build-SU2-Linux-MacOS/) on the source of tag [v8.5.0](https://github.com/su2code/SU2/tree/v8.5.0).

## Decks only (`su2_euler_decks`)

This module writes one [SU2](https://su2code.github.io/) configuration deck per pair of Mach number and angle of attack: every Mach number gets every angle. The decks set up SU2's compressible Euler solver (JST scheme, converged on the density residual) for the freestream of the ISA atmosphere at `altitude_m`.

* **References:** the force coefficients use the body's frontal area $`\pi d^2/4`$, and the moment coefficients the body diameter $`d`$, about the vehicle CG from `mass_properties`. For an aircraft, set `ref_area` and `ref_length` to the wing area and mean chord. Without a CG the moments are taken about the nose tip, and the run says so.
* **Mesh:** every deck reads `airframe.su2`, with the wall markers `airframe` and `base` and the far-field marker `farfield`, as the Gmsh mesher writes them. For a half model the decks add the marker `symmetry` and halve `REF_AREA`, so that the coefficients stay those of the whole vehicle. `domain=auto` decides as the mesher does with its defaults: half if the vehicle is symmetric about $`y = 0`$. A half model has no meaningful side force, rolling or yawing moment.
* **Option names** follow SU2 v8. A test has `SU2_CFD` read a deck of each kind in a dry run, because SU2_CFD stops on an unknown option. CI installs the v8.5.0 release, so this test and the cone check below run on every pull request.

| Input | Setting | From the TOML | Default |
| :--- | :--- | :--- | :--- |
| Mach numbers | `mach_list` | - | 0.8, 1.5, 2.0, 2.5, 3.0 |
| Angles of attack [deg] | `alpha_list_deg` | - | 0 |
| Altitude [m] | `altitude_m` | - | 0 |
| Force reference area [m²] | `ref_area` | Body `diameter` | Body frontal area |
| Moment reference length [m] | `ref_length` | Body `diameter` | Body diameter |
| Moment reference point [m] | `cg_from_nose` | `mass_properties.cg_from_nose` | Nose tip |
| Half or full model mesh | `domain` (`auto`, `half`, `full`) | Fins and wings | `auto` |
| Body, if the vehicle has several | `body_name` | - | First body |

A logged run saves the decks (for example `su2_mach2p50_aoam2p00.cfg` for Mach 2.5 at -2°) and `run_manifest.json`, which lists every case, in the run's `artifacts/` folder. Run a case with `SU2_CFD su2_mach2p50_aoa0p00.cfg` in a folder that also holds the mesh.

**Limits:**
* Inviscid: no skin friction, and base drag is unreliable. The history lists `CD(airframe)` and `CD(base)` separately; add a friction and a base drag estimate for total drag.
* Euler is meant for transonic and supersonic flow. Below about Mach 0.3 use a low-speed method such as XFOIL for sections.

**Reference:** Economon, T. D. et al., "SU2: An Open-Source Suite for Multiphysics Simulation and Design", *AIAA Journal* 54(3), 2016.
