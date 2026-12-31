# ComponentStore

This directory contains the Pydantic v2 schemas used to validate incoming declarative TOML configurations before they are passed to the physics solvers.

## Why We Use ComponentStore
ComponentStore provides "front-door" validation for the `YAADO_Core` framework. 
If a user accidentally types a string (`"five"`) instead of a float (`5.0`), or specifies a negative mass (`-10 kg`) in their configuration, these Pydantic schemas catch the error instantly. Without this layer, bad data might flow deep into the core framework and cause a mystical failure somewhere down the road.

---

## 🧱 The Lego Brick Architecture

Instead of rigid vehicle templates, YAADO uses a pure **Composition** architecture. This folder provides generic physical building blocks that can be snapped together in their TOML files to build any vehicle imaginable (Rockets, UAVs, Airships, etc.).

### Current Component Categories:

**1. `propulsion.py`**
* `SolidMotor`
* `RamjetEngine`
* `TurbojetEngine`
* `ElectricPropeller` (electric motor with its propeller)
* `InletGeometry` (nested inside `RamjetEngine` as `inlet`, not a vehicle component)

**2. `aero_surfaces.py`**
* `Fins` (radial rocket fins)
* `Wings` (wings, tailplanes, V-tails and single vertical fins)
* `ControlSurface` (nested inside fins/wings)
* `WingBreak` (nested inside `Wings` as `breaks`)

**3. `body.py`**
* `AxisymmetricBody` (fuselages, rocket casings, pods, booms)

**4. `mass.py`**
* `MassProperties` (used for distributed mass inside components, or as a global vehicle point-mass)
* `InertiaTensor` (optional, nested inside `MassProperties` as `inertia`; `cg_y` and `cg_z` place a part beside the axis)

**5. `equipment.py`**
* `FuelTank`, `Battery`
* `Equipment` (payload, landing gear and anything else on board)

**6. `fuels.py`**
* `FUELS` and `find_fuel`: the fuel table with lower heating values, used by the ramjet cycle solvers

### Describing an Aircraft

[`VELIS_ELECTRO.toml`](../../Hangar/examples/VELIS_ELECTRO/VELIS_ELECTRO.toml) is a complete example:

![The Velis Electro example in the Hangar](../../Terminal/gui/images/hangar-aircraft.png)

All positions are from the nose tip of the main body: `x` aft, `y` to starboard, `z` up.

| Part | How |
| :--- | :--- |
| Main wing | `Wings` with `is_reference = true`: its area, mean chord and span become the reference of the coefficients |
| Cranked wing, swept tip | `Wings` with a `WingBreak` in `breaks` where the shape changes |
| Winglet | `WingBreak` near the tip with a `dihedral` such as 80 |
| Vertical fin | `Wings` with `mirrored = false` and `dihedral = 90` |
| Two vertical fins | `Wings` with `dihedral = 90` and `root_y`; `span` is twice the height of one fin |
| V-tail | `Wings` with a `dihedral` such as 35 |
| Nose narrower or wider than the body | `AxisymmetricBody` with `nose_diameter`, and `transition_length` for the cone behind the nose |
| Smooth tail without a corner | `AxisymmetricBody` with `tail_length`, `tail_diameter` and `tail_type = "smooth"` |
| Tail that rises for takeoff | `tail_rise` of the body; half of `diameter - tail_diameter` keeps its top level |
| Trim tab | `ControlSurface` with `function = "tab"`, within the span of the surface that carries it and with a smaller `chord_fraction` |
| Twin booms, nacelle pair | `AxisymmetricBody` with `x_from_nose`, `y` and `mirrored = true` |
| Fuel | `FuelTank`: its fuel is separate from the mass of the empty tank |
| Landing gear, antenna | `Equipment` with a `drag_area` |
| Payload | `Equipment` with `is_payload = true` |

A break holds its place along the wing, its chord over the root chord, and the sweep and dihedral outboard of it. `sweep` and `dihedral` of the wing itself hold up to the first break. The wing area stays `span` squared over `aspect_ratio`, whatever the breaks:

```toml
[aero_surfaces.wing]
type = "wing"
span = 11.0
aspect_ratio = 7.36
taper_ratio = 0.69
sweep = 0.0
airfoil_root = "NACA2412"
airfoil_tip = "NACA2412"
is_reference = true
root_le_from_nose = 1.95

[[aero_surfaces.wing.breaks]]
span_fraction = 0.47
chord_ratio = 1.0
sweep = 1.0
```

Without a wing marked as the reference, the frontal area and the diameter of the body are the reference, as for a rocket.

### Adding New Components
When adding a new component (e.g. `Rotors`):
1. **Create the Schema:** Define a new Pydantic `BaseModel` in the appropriate category file with `model_config = ConfigDict(extra="forbid")`.
2. **Discriminator:** Assign a unique type discriminator (e.g. `type: Literal["rotor"] = Field(default="rotor", frozen=True)`).
3. **Canonical SI Units (`UNITS`):** Declare `UNITS: ClassVar[dict[str, str]]` mapping every dimensional numeric field to its canonical SI unit symbol (e.g. `{"diameter": "m", "thrust": "N"}`). Field names must NEVER contain unit suffixes (`thrust` not `thrust_n`, `span` not `span_m`).
4. **Curated Headline Fields (`HEADLINE_FIELDS`):** Declare `HEADLINE_FIELDS: ClassVar[tuple[str, ...]] = ("diameter", "thrust")` listing the 2–3 most defining parameters, for short summaries of the component.
5. **Mandatory Baseline Examples:** Every parameter field (except `type`) **MUST** define realistic baseline examples via `Field(..., examples=[...])`. YAADO's template generation (`Terminal/Assembly`), CLI prompt fallbacks, and test suites enforce that all component fields define examples.
6. **Distributed Mass Property:** If the component has physical mass, include an optional `mass: MassProperties | None = Field(default=None, ...)` with a realistic prefilled example.
7. **Registry & Unions:** Add the model to the appropriate subsystem registry tuple (e.g. `AERO_COMPONENTS`) and union (e.g. `AnyAeroComponent`) in `YAADO_Core/ComponentStore/__init__.py`.
8. **Unit Tests:** Add validation tests in `tests/YAADO_Core/ComponentStore/`. Schema example validity, typing, units, and headline fields are automatically enforced by `tests/YAADO_Core/ComponentStore/test_examples.py`.
