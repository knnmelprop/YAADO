"""Universal declarative vehicle configuration schema and component query manager.

This module provides :class:`BaseVehicleConfig`, the universal blueprint for all
vehicles analyzed in YAADO. It validates vehicle definitions loaded from declarative
TOML files in ``Hangar/`` and exposes generic composition query APIs for solvers.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import TypeVar, overload

import toml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from YAADO_Core.ComponentStore import (
    BODY_COMPONENTS,
    WING_COMPONENTS,
    AnyAeroComponent,
    AnyBodyComponent,
    AnyComponent,
    AnyEquipmentComponent,
    AnyPropulsionComponent,
    AnyWingComponent,
    MassProperties,
)
from YAADO_Core.ComponentStore.aero_surfaces import ControlProblem, control_problems

T = TypeVar("T")


class ComponentNotFoundError(KeyError, ValueError):
    """Raised when a requested component is not found on the vehicle."""


class BaseVehicleConfig(BaseModel):
    """The universal declarative blueprint for all YAADO vehicles.

    Attributes:
        name: Unique vehicle name.
        description: Free-text description.
        propulsion: Dictionary of engines, motors, and propulsive networks.
        aero_surfaces: Dictionary of wings, fins, and control surfaces.
        bodies: Dictionary of airframes and fuselages.
        equipment: Dictionary of fuel tanks, batteries, payload and other loads.
        mass_properties: Optional global mass properties (overrides distributed component masses).
    """

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str = Field(default="not provided")

    propulsion: dict[str, AnyPropulsionComponent] = Field(default_factory=dict)
    aero_surfaces: dict[str, AnyAeroComponent] = Field(default_factory=dict)
    bodies: dict[str, AnyBodyComponent] = Field(default_factory=dict)
    equipment: dict[str, AnyEquipmentComponent] = Field(default_factory=dict)
    mass_properties: MassProperties | None = Field(default=None)

    @model_validator(mode="after")
    def _validate_unique_component_names(self) -> BaseVehicleConfig:
        """Ensure component names are globally unique across all stores."""
        names = [*self.propulsion, *self.aero_surfaces, *self.bodies, *self.equipment]
        overlaps = {name for name in names if names.count(name) > 1}
        if overlaps:
            raise ValueError(
                f"Duplicate component names found across categories: {sorted(overlaps)}. "
                "Component names must be globally unique within the vehicle."
            )
        return self

    @model_validator(mode="after")
    def _validate_one_reference_wing(self) -> BaseVehicleConfig:
        """Allow at most one wing to be the reference of the coefficients."""
        names = [name for name, _ in self._reference_wings()]
        if len(names) > 1:
            raise ValueError(f"Only one wing can have is_reference = true, not {', '.join(names)}.")
        return self

    def _reference_wings(self) -> list[tuple[str, AnyWingComponent]]:
        """Wings marked as the reference; a valid vehicle has at most one."""
        wings = self.get_components_by_type(WING_COMPONENTS)
        return [(name, wing) for name, wing in wings.items() if wing.is_reference]

    @property
    def reference_wing(self) -> tuple[str, AnyWingComponent] | None:
        """Name and wing whose area, chord and span are the reference, or None without one."""
        return next(iter(self._reference_wings()), None)

    @property
    def total_mass(self) -> float | None:
        """Total vehicle mass in kilograms if defined in mass_properties."""
        if self.mass_properties is not None and self.mass_properties.total_mass is not None:
            return self.mass_properties.total_mass
        return None

    def control_problems(self) -> tuple[ControlProblem, ...]:
        """Control surfaces that overlap or end before they start, on every wing and fin set."""
        return tuple(
            problem
            for name, component in self.aero_surfaces.items()
            for problem in control_problems(name, component.control_surfaces)
        )

    def all_components(self) -> dict[str, AnyComponent]:
        """Return a unified dictionary of the named components of every store.

        Returns:
            Dictionary mapping component names to their validated component instances.
        """
        merged: dict[str, AnyComponent] = {}
        merged.update(self.bodies)
        merged.update(self.aero_surfaces)
        merged.update(self.propulsion)
        merged.update(self.equipment)
        return merged

    def get_components_by_type(
        self, component_types: type[T] | tuple[type[T], ...]
    ) -> dict[str, T]:
        """Filter components by type across all categories.

        Args:
            component_types: A single component type or tuple of types (e.g. ``AERO_COMPONENTS``).

        Returns:
            Dictionary of matching component names to instances.
        """
        return {
            name: comp
            for name, comp in self.all_components().items()
            if isinstance(comp, component_types)
        }

    @overload
    def get_component(self, name: str, expected_type: None = None) -> AnyComponent: ...

    @overload
    def get_component(self, name: str, expected_type: type[T] | tuple[type[T], ...]) -> T: ...

    def get_component(
        self, name: str, expected_type: type[T] | tuple[type[T], ...] | None = None
    ) -> AnyComponent | T:
        """Retrieve a component by name, optionally verifying its type.

        Args:
            name: Identifier of the component.
            expected_type: Optional component type or tuple of types to enforce.

        Returns:
            The resolved component instance.

        Raises:
            KeyError: If the component name is not found on the vehicle.
            TypeError: If the component does not match ``expected_type``.
        """
        all_comps = self.all_components()
        if name not in all_comps:
            available = sorted(all_comps.keys())
            raise ComponentNotFoundError(
                f"Component '{name}' not found on vehicle '{self.name}'. "
                f"Available components: {available}"
            )
        comp = all_comps[name]
        if expected_type is not None and not isinstance(comp, expected_type):
            expected_names = (
                tuple(t.__name__ for t in expected_type)
                if isinstance(expected_type, tuple)
                else expected_type.__name__
            )
            raise TypeError(
                f"Component '{name}' on vehicle '{self.name}' is {type(comp).__name__}, "
                f"expected {expected_names}."
            )
        return comp

    def find_single_component(
        self,
        component_types: type[T] | tuple[type[T], ...],
        name: str | None = None,
    ) -> T:
        """Resolve a single component by type, with optional explicit name override.

        If ``name`` is provided, retrieves that specific component and verifies its type.
        If ``name`` is omitted, auto-resolves if exactly one matching component exists.

        Args:
            component_types: Single component type or tuple of candidate types.
            name: Optional explicit component name.

        Returns:
            The resolved component instance.

        Raises:
            KeyError: If ``name`` is specified but not found on the vehicle.
            TypeError: If ``name`` is specified but does not match ``component_types``.
            ValueError: If ``name`` is omitted and either no matching components exist
                or multiple matching components exist.
        """
        if name is not None:
            return self.get_component(name, expected_type=component_types)

        candidates = self.get_components_by_type(component_types)
        expected_names = (
            tuple(t.__name__ for t in component_types)
            if isinstance(component_types, tuple)
            else component_types.__name__
        )
        if not candidates:
            raise ValueError(
                f"Vehicle '{self.name}' has no component matching {expected_names}."
            )
        if len(candidates) > 1:
            candidate_keys = sorted(candidates.keys())
            raise ValueError(
                f"Vehicle '{self.name}' has multiple components matching {expected_names}: {candidate_keys}. "
                "Please specify an explicit component name."
            )
        return next(iter(candidates.values()))

    def main_body(self, name: str | None = None) -> tuple[str, AnyBodyComponent]:
        """Find the body whose nose tip is the origin of the vehicle.

        Args:
            name: Body to use if several start at the origin.

        Returns:
            Its name and the body.

        Raises:
            KeyError: If ``name`` is not on the vehicle.
            TypeError: If ``name`` is not a body.
            ValueError: If there is no such body, or several and no ``name``.
        """
        at_origin = {
            key: body
            for key, body in self.get_components_by_type(BODY_COMPONENTS).items()
            if body.is_at_origin and name in (None, key)
        }
        if len(at_origin) == 1:
            return next(iter(at_origin.items()))
        if at_origin or not self.bodies or name is not None:
            # Raises for an ambiguous, a missing or a wrong body.
            self.find_single_component(BODY_COMPONENTS, name)
        raise ValueError(
            f"Vehicle '{self.name}' has no main body{f' {name!r}' if name else ''}: the nose tip of "
            "the main body is the origin, so its x_from_nose, y and z are 0."
        )

    @classmethod
    def from_toml(cls, path: str | Path) -> BaseVehicleConfig:
        """Load and validate a vehicle config from a TOML file.

        Args:
            path: Path to the TOML file.

        Returns:
            A validated config instance.

        Raises:
            FileNotFoundError: If the specified file does not exist.
            ValueError: If the TOML root is not a mapping or syntax is invalid.
            pydantic.ValidationError: If the data violates the schema.
        """
        target_path = Path(path)
        if not target_path.is_file():
            raise FileNotFoundError(f"Vehicle TOML configuration not found: {target_path}")

        try:
            with open(target_path, "rb") as f:
                raw = tomllib.load(f)
        except tomllib.TOMLDecodeError as err:
            raise ValueError(f"Failed to parse TOML from {target_path}: {err}") from err

        if not isinstance(raw, dict):
            raise ValueError(f"TOML root of {target_path} must be a mapping")  # noqa: TRY004

        return cls.model_validate(raw)

    def to_toml(self, path: str | Path) -> None:
        """Serialize the config to a TOML file.

        Args:
            path: Destination file path (parent directory will be created if needed).
        """
        target_path = Path(path)
        target_path.parent.mkdir(parents=True, exist_ok=True)
        data = self.model_dump(mode="json", exclude_none=True)
        target_path.write_text(
            toml.dumps(data),
            encoding="utf-8",
        )