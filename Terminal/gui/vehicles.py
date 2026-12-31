"""Vehicle files in the Hangar: list, load, save, create, copy, rename and delete."""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from Terminal.Assembly import starting_airplane
from Terminal.gui.errors import (
    ConflictError,
    FieldError,
    GuiError,
    NotFoundError,
    ReadOnlyError,
)
from Terminal.gui.models import VehicleSummary, VehicleTemplate
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

_TEMPLATES: dict[VehicleTemplate, Callable[..., BaseVehicleConfig]] = {
    "empty": BaseVehicleConfig,
    "airplane": starting_airplane,
}


class VehicleLibrary:
    """Vehicle TOML files below one Hangar folder.

    A vehicle's id is the path of its file relative to the Hangar. Files below
    ``examples/`` are reference vehicles and are never changed.

    Args:
        root: The Hangar folder.
    """

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.examples = self.root / "examples"

    def summaries(self) -> list[VehicleSummary]:
        """Every vehicle file: the user's own first, then the reference examples."""
        summaries = [self._summary(path) for path in sorted(self.root.rglob("*.toml"))]
        return sorted(summaries, key=lambda item: item.read_only)

    def load(self, vehicle_id: str) -> BaseVehicleConfig:
        """Load a vehicle.

        Args:
            vehicle_id: Path of the vehicle file relative to the Hangar.

        Returns:
            The validated vehicle.

        Raises:
            NotFoundError: If there is no such file.
            GuiError: If the file is not a valid vehicle.
        """
        path = self.path(vehicle_id)
        try:
            return BaseVehicleConfig.from_toml(path)
        except ValueError as exc:
            raise GuiError(f"{vehicle_id} is not a valid vehicle: {_first_problem(exc)}") from exc

    def is_read_only(self, vehicle_id: str) -> bool:
        """Whether a vehicle is a reference example."""
        return self.path(vehicle_id).is_relative_to(self.examples)

    def save(self, vehicle_id: str, config: BaseVehicleConfig) -> None:
        """Overwrite a vehicle file.

        Raises:
            ReadOnlyError: If the vehicle is a reference example.
            FieldError: If the change makes control surfaces overlap. A file that already has
                some can be saved, so that they can be repaired one at a time.
        """
        path = self._writable_path(vehicle_id)
        problems = config.control_problems()
        known = self.load(vehicle_id).control_problems() if problems else ()
        if len(problems) > len(known):
            problem = next(item for item in problems if item not in known)
            component = config.aero_surfaces[problem.surface]
            place = ("aero_surfaces", problem.surface, component.type, "control_surfaces")
            raise FieldError(("body", *place, problem.index, problem.field), problem.message)
        config.to_toml(path)

    def create(
        self, name: str, copy_of: str | None = None, template: VehicleTemplate = "empty"
    ) -> str:
        """Create a vehicle in its own folder, from a template or as a copy.

        A copy also gets the other files of the source folder, such as airfoil
        coordinates.

        Args:
            name: Name of the new vehicle. Characters a folder cannot hold become ``_``.
            copy_of: Id of the vehicle to copy.
            template: What to start from without a vehicle to copy.

        Returns:
            Id of the new vehicle.

        Raises:
            ConflictError: If the Hangar already has a folder with that name.
        """
        source = self.path(copy_of) if copy_of is not None else None
        if copy_of is not None:
            config = self.load(copy_of)
        else:
            config = _TEMPLATES[template](name=name)
        folder = self._new_folder(name)
        folder.mkdir(parents=True)
        if source is not None and source.parent not in (self.root, self.examples):
            for item in source.parent.iterdir():
                if item.is_file() and item != source:
                    shutil.copy2(item, folder / item.name)
        path = folder / f"{folder.name}.toml"
        config.model_copy(update={"name": folder.name}).to_toml(path)
        return self._id(path)

    def rename(self, vehicle_id: str, name: str) -> str:
        """Rename a vehicle, its file, and its folder if the folder carries its name.

        Returns:
            New id of the vehicle.

        Raises:
            ReadOnlyError: If the vehicle is a reference example.
            ConflictError: If the new name is taken.
        """
        path = self._writable_path(vehicle_id)
        config = self.load(vehicle_id)
        folder = self._new_folder(name)
        if self._owns_folder(path):
            path.parent.rename(folder)
            path = (folder / path.name).rename(folder / f"{folder.name}.toml")
        else:
            target = path.with_name(f"{folder.name}.toml")
            if target.exists():
                raise ConflictError(f"{target.name} already exists.")
            path = path.rename(target)
        config.model_copy(update={"name": folder.name}).to_toml(path)
        return self._id(path)

    def delete(self, vehicle_id: str) -> None:
        """Delete a vehicle file, and its folder if the folder carries its name.

        Raises:
            ReadOnlyError: If the vehicle is a reference example.
        """
        path = self._writable_path(vehicle_id)
        if self._owns_folder(path):
            shutil.rmtree(path.parent)
        else:
            path.unlink()

    def _summary(self, path: Path) -> VehicleSummary:
        """List entry of a file, with the reason if it does not load."""
        error = None
        try:
            BaseVehicleConfig.from_toml(path)
        except (OSError, ValueError) as exc:
            error = _first_problem(exc)
        return VehicleSummary(
            id=self._id(path),
            name=path.stem,
            read_only=path.is_relative_to(self.examples),
            error=error,
        )

    def _id(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def path(self, vehicle_id: str) -> Path:
        """Resolve an id, refusing anything outside the Hangar."""
        path = (self.root / vehicle_id).resolve()
        if not path.is_relative_to(self.root) or path.suffix != ".toml" or not path.is_file():
            raise NotFoundError(f"There is no vehicle {vehicle_id} in the Hangar.")
        return path

    def _writable_path(self, vehicle_id: str) -> Path:
        path = self.path(vehicle_id)
        if path.is_relative_to(self.examples):
            raise ReadOnlyError("Reference examples are read-only. Make a copy to change it.")
        return path

    def _owns_folder(self, path: Path) -> bool:
        """Whether a vehicle sits in a folder of its own, as :meth:`create` makes it."""
        return path.parent != self.root and path.parent.name == path.stem

    def _new_folder(self, name: str) -> Path:
        """Folder for a new name, which must be usable and free."""
        clean = re.sub(r"[^\w\-.]", "_", name.strip()).strip(".")
        if not clean:
            raise GuiError("Enter a name with letters or digits.")
        folder = self.root / clean
        if folder.exists():
            raise ConflictError(f"The Hangar already has a folder named {clean}.")
        return folder


def _first_problem(exc: Exception) -> str:
    """One-line reason why a vehicle file does not load."""
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        return f"{'.'.join(str(part) for part in first['loc'])}: {first['msg']}"
    return str(exc)
