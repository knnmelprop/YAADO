# YAADO — by MELprop
![Python](https://img.shields.io/badge/python-3.11+-blue.svg) ![License](https://img.shields.io/badge/license-Apache%202.0-green.svg) [![Tests](https://github.com/knnmelprop/YAADO/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/knnmelprop/YAADO/actions/workflows/ci.yml) [![Ask DeepWiki](https://img.shields.io/badge/Ask-DeepWiki-blue)](https://deepwiki.com/knnmelprop/YAADO)

The project aims to be a user-friendly preliminary design and Multidisciplinary Design Optimization (MDO) environment for aerospace vehicles. YAADO's goal is to enable everybody to use variable-fidelity design analysis tools to move your designs from paper and laptop to the sky.

## Features
* **Declarative Design:** Build rockets and UAVs using simple TOML configurations — no Python programming required.
* **Variable-Fidelity Aerodynamics:** Seamlessly swap between empirical handbook formulas (DATCOM), Vortex Lattice Methods (AVL), 2D panel methods (XFOIL), and High-Fidelity CFD (SU2).
* **Propulsion Analysis:** Built-in 1-D thermodynamic engine cycle analysis and custom turbojet performance maps.

## Getting Started

> If you want to join the project please check [`ONBOARDING.md`](ONBOARDING.md). README is for end-users.

### 1. Installation
To use YAADO, clone the repository and install the environment:

```bash
git clone https://github.com/knnmelprop/YAADO.git
cd YAADO
uv sync
uv pip install -e .
```

A clone made before the submodules were removed still holds their checkouts in `external/`. Run `./external/bootstrap_submodules.sh` once to see which ones you can delete.

Some solvers start programs that you install on their own. Install only those you need; the Flight Deck marks a solver **[INAPPLICABLE]** and links to its guide while its program is missing:
* [Gmsh](YAADO_Core/modules/airframe/slicer_methods/README.md#installing-gmsh): the STEP slicer and the Euler mesher (one system library on Linux).
* [SU2](YAADO_Core/modules/wind_tunnel/methods/su2/README.md#installing-su2): the SU2 Euler flow.
* [XFOIL](YAADO_Core/modules/wind_tunnel/methods/xfoil/README.md#installing-xfoil): the XFOIL section polar.
* [OpenRocket](YAADO_Core/modules/flight_dynamics/methods/openrocket/README.md#installing-openrocket): the OpenRocket ascent and stability run (Java 17 and the OpenRocket jar).
* [OpenVSP](YAADO_Core/modules/airframe/generator_methods/README.md#installing-openvsp): building the OpenVSP model (without it, the OpenVSP Model writes only its script).

### 2. Workspace Layout
To make everything work, you only need to interact with two main directories:
```text
├── Hangar/                  # User workspace: Declarative vehicle TOML configs
└── FlightLogs/              # User workspace: Output data, logs, and custom study scripts
```

### 3. Running YAADO
To launch an app you simply type
```bash
yaado
```

To run a solver as a one-liner without the interactive UI (for scripts and batch jobs), use bare mode:
```bash
yaado -b --vehicle Hangar/examples/ALVRJ/ALVRJ.toml --solver point_mass_3dof_boost
```
See [`Terminal/GUIDE.md`](Terminal/GUIDE.md#bare-mode--b) for all bare-mode options.

## Acknowledgments

This framework builds upon and interfaces with several major open-source aerospace tools.

These are Python packages that `uv sync` installs:
* **[pyCycle](https://github.com/OpenMDAO/pyCycle)**: 1-D thermodynamic engine cycle analysis (`om-pycycle`).

This one is not installed now; its submodule is commented out in `.gitmodules`, which says how to bring it back:
* **[SUAVE](http://suave.stanford.edu/)**: Multi-fidelity computational physics engine, for `VehicleFactory`.

These are installed on their own and run as separate programs:
* **[OpenVSP](https://openvsp.org/)**: Parametric aircraft geometry tool (see [Installing OpenVSP](YAADO_Core/modules/airframe/generator_methods/README.md#installing-openvsp)).
* **[SU2](https://github.com/su2code/SU2)**: High-fidelity Computational Fluid Dynamics (CFD) simulation suite (see [Installing SU2](YAADO_Core/modules/wind_tunnel/methods/su2/README.md#installing-su2)).
* **[Gmsh](https://gmsh.info/)**: Geometry kernel and mesh generator, installed by `uv sync` (see [Installing Gmsh](YAADO_Core/modules/airframe/slicer_methods/README.md#installing-gmsh)).
* **[XFOIL](https://web.mit.edu/drela/Public/web/xfoil/)**: Viscous airfoil analysis (see [Installing XFOIL](YAADO_Core/modules/wind_tunnel/methods/xfoil/README.md#installing-xfoil)).
* **[AVL](https://web.mit.edu/drela/Public/web/avl/)**: Vortex-lattice aerodynamics, through the [OptVL](https://github.com/joanibal/optvl) package that `uv sync` installs (see [Installing AVL](YAADO_Core/modules/wind_tunnel/methods/avl/README.md#installing-avl)).

Each tool is used unmodified and is governed by its own open-source license.
