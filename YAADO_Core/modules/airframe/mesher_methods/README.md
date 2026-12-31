# Gmsh Flow Mesher

* **Method class**: `GmshMeshAnalysis` in [`gmsh_euler.py`](gmsh_euler.py)
* **Fidelity**: Level 2 (meshes for compressible CFD, inviscid or viscous)
* **Status**: Repaired and verified. The [SU2 runner](../../wind_tunnel/methods/su2/README.md) makes its meshes with it.

Builds the vehicle from its components as one solid, cuts it out of a sphere, and fills the rest with tetrahedra. With `boundary_layers`, layers of thin prisms cover the walls first, as viscous flow needs. The shape comes from [`outer_shape.py`](../outer_shape.py):

* **Bodies**: a tangent ogive, cone, or half ellipsoid nose on a cylinder, with a flat base or a tail cone (`tail_length`, `tail_diameter`). The tail is straight, or curved at first with `tail_type = "smooth"`, and `tail_rise` lifts its end above the axis. Pods, booms and nacelles are further bodies with `x_from_nose`, `y` and `z`; `mirrored` adds one on the other side. Axes: $`x`$ aft from the nose tip, $`z`$ up, $`y`$ to starboard.
* **Fins**: every fin set at its `root_le_from_nose`; one set without it sits flush with the aft end. The section is the fin's `airfoil`, or a double wedge of its `thickness_ratio`. A fin with neither gets `fin_thickness_ratio`, and the run says so.
* **Wings**: placed by the root leading edge at `root_le_from_nose`, `root_y` and `root_z`, with `dihedral`, `incidence`, `twist` and `breaks`. With `mirrored = false` it is a single panel, such as a vertical fin with a `dihedral` of 90. A wing without `root_le_from_nose` is left out, and the run says so.

A vehicle that is symmetric about $`y = 0`$ is meshed as half a model. Fins roll to a symmetric position unless `fin_roll_deg` is set: four fins form a cross, three have one fin up. A rolled or cambered fin set needs the full model, which `domain=auto` picks by itself.

| Input | Setting | Default |
| :--- | :--- | :--- |
| Cells across the body diameter; sets the whole mesh | `cells_per_diameter` | 16 |
| Lifting surfaces: names separated by commas, or `none` | `surfaces` | Every placed one |
| Half or full vehicle | `domain` (`auto`, `half`, `full`) | `auto` |
| First fin from straight up [deg] | `fin_roll_deg` | Symmetric |
| Thickness of fins that give none | `fin_thickness_ratio` | 0.04 |
| Far-field radius in body lengths | `farfield_lengths` | 8 |
| Prisms on the walls for viscous flow | `boundary_layers` | `false` |

These settings size the prisms, and apply only with `boundary_layers`:

| Input | Setting | Default |
| :--- | :--- | :--- |
| Highest Mach number of the flow | `mach` | 2.0 |
| ISA altitude of the flow [m] | `altitude_m` | 0 |
| Wanted y+ of the first node off the wall | `y_plus` | 1 |
| Height of a cell over the one below it | `layer_growth` | 1.2 |
| Number of layers | `n_layers` | As many as cover the boundary layer |

**Cell sizes:** cells are smallest at the nose tip and the edges of fins and wings (about a third of the cells around them), and grow linearly toward the far field. The number of cells grows with about the cube of `cells_per_diameter`, everywhere at once, so meshes at 12, 16 and 24 are a fair refinement study. The Harpoon example has about 270 000 tetrahedra at 16.

## Boundary-layer cells

The first cell must be thin enough to resolve the friction at the wall: about $`y^+ = 1`$, because there are no wall functions. Its height comes from the freestream and flat-plate estimates over the body length $`L`$, with $`c_f = 0.026/Re_L^{1/7}`$:

```math
h_1 = \frac{y^+ \, \nu}{V \sqrt{c_f / 2}}, \qquad \delta = \frac{0.37 \, L}{Re_L^{0.2}}
```

The layers grow by `layer_growth` until they cover the boundary-layer thickness $`\delta`$ at the end of the body. The Harpoon example at Mach 2 at sea level ($`Re_L = 1.8 \times 10^8`$) gets 50 layers from 0.73 µm to 33 mm in all. A mesh made for one Mach number and altitude is good for others where $`y^+`$ stays near 1 or below; the SU2 run reports it.

Every wall node moves along one straight line into the flow, and every wall triangle becomes a column of prisms ([`prism_layers.py`](prism_layers.py)). The line of a node is the direction that all its triangles see best. Where walls meet, for example at a fin root, and next to sharp edges, the layers get thinner, so that the cells stay valid; the run says at how many nodes. Gmsh then fills the space outside the layers with tetrahedra ([`layered_mesh.py`](layered_mesh.py)).

> **Why not Gmsh's own layers?** `extrudeBoundaryLayer` of Gmsh 4.15.1 also works on an OpenCASCADE solid, and it meshes a cone-cylinder. With fins it does not: on each of the Harpoon and ALVRJ examples it made 480 prisms with a negative volume already at 2 mm of total height, because it moves a node along the mean normal, and its layers overlap at the fin roots. It also leaves the symmetry plane of a half model.

**Checks on every mesh:** the boundary is watertight (every free face is on exactly one marker), the meshed airframe and base areas are within 5% of the CAD areas, and cells of poor quality are counted and reported.

**Files:** a logged run saves `airframe.su2` with the markers `airframe`, `base`, `farfield` and, for half a model, `symmetry`; `airframe.step` with the vehicle as one solid; a figure of the mesh; and Gmsh's output. The [SU2 decks](../../wind_tunnel/methods/su2/README.md) use these names, and the [STEP slicer](../slicer_methods/README.md) lists the STEP file.

**Limits:**
* The layers need a wall that every node can leave in one straight line. A fin without thickness is refused.
* No wake refinement: the base flow behind the vehicle is resolved only roughly.
* Closed bodies only: inlets, nozzles and control-surface deflections are not modeled.
* Bodies with circular sections only. All parts must touch each other: the run refuses a tail without the boom that carries it. The nose, the transition behind it (`transition_length`) and the tail cone are the only changes of diameter: `max_diameter` and `total_length` have no position in the schema and are left out, and the run says so.

**Gmsh:** see [Installing Gmsh](../slicer_methods/README.md#installing-gmsh).

**Reference:** Geuzaine, C. and Remacle, J.-F., "Gmsh: a three-dimensional finite element mesh generator with built-in pre- and post-processing facilities", *International Journal for Numerical Methods in Engineering* 79(11), 2009.
