# Mass and Inertia Buildup

* **Method class**: `InertiaBuildupAnalysis` in [`inertia_buildup.py`](inertia_buildup.py)
* **Fidelity**: Level 0 (simple shapes, instant)
* **Status**: Implemented and verified.

Builds the mass, center of gravity and inertia tensor of the vehicle from its parts, with all, half and none of its fuel, and without its payload. 6-DOF flight and dynamic stability need these numbers.

![Mass breakdown of the AGM-84 Harpoon example](images/mass_breakdown.png)

The same run in the Flight Deck:

![Results of the run in the Flight Deck](images/inertia_flight_deck.png)

## Position and Inertia in the Vehicle File

The `mass` of each part, and the `mass_properties` of the vehicle, can hold a position beside the axis and an inertia tensor. Both are optional:

```toml
[propulsion.sustainer.mass]
type = "mass"
total_mass = 46.0
cg_from_nose = 3.25
cg_z = -0.05            # m, positive up; cg_y is positive to starboard

[propulsion.sustainer.mass.inertia]
ixx = 0.7               # kg*m^2, about the part's own center of gravity
iyy = 2.6
izz = 2.6
```

In the Hangar, these are the "Mass" values of a part. An inertia that no body can have is refused:

<img src="images/hangar_inertia.png" alt="Mass values of a part in the Hangar" width="316">

The axes are x aft from the nose tip, y to starboard and z up. The products `ixy`, `ixz` and `iyz` are 0 unless given. They are the integrals over the mass, such as $`I_{xy} = \int x y \, dm`$, so the tensor holds them with a minus sign. Check the sign convention of your CAD program before you copy its products.

## Inertia of Each Part

An `inertia` table always wins. Otherwise the part gets a simple shape of uniform density:

| Part | Shape |
| :--- | :--- |
| Bodies | The nose, cylinder and tail cone that the mesher uses, as a solid (`body_fill = solid`) or as a thin shell with a flat base (`body_fill = shell`). A rising tail lifts the center of gravity and adds a product `ixz`. The mass of a mirrored pair is shared by both |
| Fuel in a tank | Cylinder `length` x `diameter` at the tank's `cg_from_nose`, `cg_y` and `cg_z`; the `mass` of the tank is that of the empty one |
| Solid motor | Cylinder `casing_length` x `casing_diameter` |
| Turbojet | Cylinder `length` x `diameter` |
| Fins and wings | Thin flat plates, with the mass shared by area |
| Equipment and batteries | Point mass |
| Ramjet, or a motor without a size | Point mass, listed in the run |

The parts are combined about the total center of gravity with the parallel-axis rule:

```math
\mathbf{I} = \sum_i \left[ \mathbf{I}_i + m_i \left( |\mathbf{d}_i|^2 \, \mathbf{1} - \mathbf{d}_i \mathbf{d}_i^T \right) \right]
```

where $`\mathbf{d}_i`$ is the distance of the part's center of gravity from the total one.

## Mass of the Body

The launch mass and its center of gravity come from `mass_properties`. The body closes the balance:

1. If the body has its own mass, and all masses add up to the total within 1 %, the body keeps its own mass, position and inertia.
2. Otherwise the body takes the mass that the parts leave. Its center of gravity moves to where the total one is the given one. If that point is outside the body, the body keeps the center of its shape, and the run lists the total that this gives. Beside the axis, the body moves only if `mass_properties` gives `cg_y` or `cg_z`.
3. If the parts leave no mass, the run stops.
4. Without a total, the masses are summed.

Both examples in the Hangar use rule 2, because their `fuselage` holds the mass of the whole vehicle.

## Loading Cases

The results give the mass, center of gravity and inertia with all, half and none of the fuel. The propellant of solid motors counts as fuel. If a part has `is_payload = true`, each case is also given without the payload. The masses in `mass_properties` are those with full fuel and payload.

With a reference wing, the center of gravity is also given behind the leading edge of its mean aerodynamic chord, as a share of that chord. To check the stability over the whole flight, run AVL with the `cg_from_nose` of the foremost and the aftmost case.

## Options

* **`components`**: names of the parts to include, separated by commas. Blank takes every part that the outer shape places. A wing without `root_le_from_nose` is left out, such as `planar_equivalent` in the Harpoon example, which duplicates the fins.
* **`body_fill`**: `solid` (default) or `shell`.
* **`body_name`**: only if several bodies are at the origin.

## Saved Files

* `mass_properties.toml`: a `[mass_properties]` table with the inertia, to paste into the vehicle file.
* `parts.csv`: mass, center of gravity and inertia of each part.
* `mass_breakdown.png`: side view with one marker per part. The marker area is proportional to the mass.
* `loading_cases.csv` and `cg_travel.png`: the loading cases, for a vehicle with fuel, propellant or payload.

## Limits

* **Uneven mass in the body:** by rule 2, the body's center of gravity can be far from the center of its shape, but its own inertia is still that of the uniform shape. In the Harpoon example, the two are 1.3 m apart. The pitch inertia is then only a rough estimate. For a better one, give the body its own mass, position and inertia.
* **Fuel and propellant** are used at one point: the center of gravity of the motor or of the full tank. The inertia shrinks with the mass. All tanks empty together.
* **Thin plates:** fins and wings have no thickness.
* **Outer shape:** `max_diameter` and `total_length` of the body have no position, so they are not used.
