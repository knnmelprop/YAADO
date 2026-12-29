"""Forms for solvers and components, built from their Python definitions."""

from __future__ import annotations

import inspect
import re
import types
import typing
from typing import Any, Literal

from annotated_types import Ge, Gt, Le, Lt
from pydantic import BaseModel
from pydantic.fields import FieldInfo

from Terminal.Assembly.template_generator import VehicleTemplateGenerator
from Terminal.gui.models import (
    ComponentInfo,
    ComponentStoreName,
    FieldKind,
    FieldOption,
    FieldValue,
    FormField,
    HeadlineOutput,
    SolverInfo,
    SolverReadiness,
)
from Terminal.solvers import (
    REPAIRED_SOLVERS,
    SolverDescriptor,
    SolverParam,
    check_solver_compatibility,
)
from YAADO_Core.ComponentStore import (
    AERO_COMPONENTS,
    ALL_COMPONENTS,
    BODY_COMPONENTS,
    EQUIPMENT_COMPONENTS,
    PROPULSION_COMPONENTS,
    AnyComponent,
)
from YAADO_Core.Foundation.vehicle_base import BaseVehicleConfig

SOLVERS_BY_ID: dict[str, SolverDescriptor] = {d.solver_id: d for d in REPAIRED_SOLVERS}

_STORES: tuple[tuple[tuple[type[BaseModel], ...], ComponentStoreName, str], ...] = (
    (BODY_COMPONENTS, "bodies", "Airframe"),
    (PROPULSION_COMPONENTS, "propulsion", "Propulsion"),
    (AERO_COMPONENTS, "aero_surfaces", "Aerodynamics"),
    (EQUIPMENT_COMPONENTS, "equipment", "Equipment"),
)
_ABBREVIATIONS = {
    "cg": "CG", "isp": "Isp", "sfc": "SFC", "egt": "EGT", "rpm": "RPM",
    "le": "leading edge", "mach": "Mach", "sl": "at sea level",
}
_KINDS: dict[type, FieldKind] = {
    float: "number", int: "integer", bool: "boolean", str: "text", tuple: "numbers",
}


# ----------------------------------------------------------------------------- solvers


def solver_catalog() -> list[SolverInfo]:
    """Every solver with its form, in the order of the registry."""
    return [
        SolverInfo(
            id=d.solver_id,
            name=d.name,
            discipline=d.discipline,
            fidelity=d.fidelity.value,
            description=d.description,
            required_components=d.required_components_desc,
            headline=[HeadlineOutput(name=n, unit=u, label=t) for n, u, t in d.headline_outputs],
            parameters=[_parameter_field(p) for p in d.parameters],
        )
        for d in REPAIRED_SOLVERS
    ]


def solver_readiness(vehicle: BaseVehicleConfig) -> list[SolverReadiness]:
    """Whether each solver can run on a vehicle, with its choice lists for that vehicle."""
    readiness = []
    for descriptor in REPAIRED_SOLVERS:
        ready, message = check_solver_compatibility(descriptor, vehicle)
        options = {
            param.name: [FieldOption(value=c.value, label=c.label) for c in param.choices(vehicle)]
            for param in descriptor.parameters
            if param.choices is not None
        }
        readiness.append(
            SolverReadiness(
                solver_id=descriptor.solver_id, ready=ready, message=message, options=options
            )
        )
    return readiness


def _parameter_field(param: SolverParam) -> FormField:
    """Form input of a solver parameter."""
    default = list(param.default) if isinstance(param.default, tuple) else param.default
    return FormField(
        name=param.name,
        label=param.label,
        symbol=param.symbol,
        unit="" if param.unit in ("-", "bool") else param.unit,
        kind="choice" if param.choices is not None else _KINDS[param.param_type],
        required=param.required or param.default is not None,
        default=default,
        description=param.description,
        minimum=param.min_value,
        maximum=param.max_value,
        placeholder=param.placeholder,
        preselect=param.preselect,
    )


# -------------------------------------------------------------------------- components


def component_catalog() -> list[ComponentInfo]:
    """Every component type a vehicle can hold, with its form and an example."""
    catalog = []
    for component in ALL_COMPONENTS:
        store, group = _store_of(component)
        catalog.append(
            ComponentInfo(
                type=component.model_fields["type"].default,
                label=re.sub(r"(?<!^)(?=[A-Z])", " ", component.__name__),
                group=group,
                description=_summary(component),
                store=store,
                fields=schema_fields(component),
                example=typing.cast(AnyComponent, VehicleTemplateGenerator.prefill_component_values(component)),
            )
        )
    order = [group for _, _, group in _STORES]
    return sorted(catalog, key=lambda c: order.index(c.group) if c.group in order else len(order))


def _summary(model: type[BaseModel]) -> str:
    """What a class says about itself, above the sections of its docstring."""
    text = re.split(r"\n\s*\w+:\s*\n", inspect.getdoc(model) or "")[0]
    return " ".join(text.replace("`", "").split())


def _store_of(component: type[BaseModel]) -> tuple[ComponentStoreName, str]:
    """Vehicle field that holds a component type, and its heading in the store."""
    for members, store, group in _STORES:
        if issubclass(component, members):
            return store, group
    return "mass_properties", "Mass and inertia"


def schema_fields(model: type[BaseModel], prefix: str = "") -> list[FormField]:
    """Form inputs of a Pydantic model, with nested models flattened into dotted names.

    Args:
        model: Model to describe.
        prefix: Dotted path of the model inside the form.

    Returns:
        One input per field, except the ``type`` discriminator.
    """
    units: dict[str, str] = getattr(model, "UNITS", {})
    fields: list[FormField] = []
    for name, info in model.model_fields.items():
        if name == "type":
            continue
        annotation, optional = _unwrap_optional(info.annotation)
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            nested = schema_fields(annotation, f"{prefix}{name}.")
            heading = _label(name)
            fields += [
                field.model_copy(update={"label": f"{heading}: {_mid_sentence(field.label)}"})
                for field in nested
            ]
            continue
        fields.append(_schema_field(f"{prefix}{name}", info, annotation, optional, units.get(name, "").removesuffix("-")))
    return fields


def _schema_field(
    path: str, info: FieldInfo, annotation: Any, optional: bool, unit: str
) -> FormField:
    """Form input of one non-nested model field."""
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    options: list[FieldOption] | None = None
    items: list[FormField] | None = None
    kind: FieldKind
    if origin is Literal:
        kind = "choice"
        options = [FieldOption(value=str(a), label=str(a).replace("_", " ")) for a in args]
    elif origin is list and isinstance(args[0], type) and issubclass(args[0], BaseModel):
        kind, items = "list", schema_fields(args[0])
    else:
        kind = _KINDS[origin or annotation]

    default: FieldValue = None
    if not info.is_required() and isinstance(info.default, (bool, int, float, str)):
        default = info.default
    minimum, maximum, exclusive = _bounds(info)
    name = path.rsplit(".", 1)[-1]
    return FormField(
        name=path,
        label=_label(name),
        unit=unit,
        kind=kind,
        required=info.is_required() or not (optional or default is not None or kind == "list"),
        default=default,
        description=re.sub(r"\s*\((?:Range:|[<>]=?)[^)]*\)\s*$", "", info.description or ""),
        minimum=minimum,
        maximum=maximum,
        exclusive_minimum=exclusive,
        options=options,
        items=items,
    )


def _bounds(info: FieldInfo) -> tuple[float | None, float | None, bool]:
    """Lower bound, upper bound, and whether the lower one is excluded."""
    minimum: float | None = None
    maximum: float | None = None
    exclusive = False
    for constraint in info.metadata:
        if isinstance(constraint, Ge):
            minimum = typing.cast(float, constraint.ge)
        elif isinstance(constraint, Gt):
            minimum, exclusive = typing.cast(float, constraint.gt), True
        elif isinstance(constraint, Le):
            maximum = typing.cast(float, constraint.le)
        elif isinstance(constraint, Lt):
            maximum = typing.cast(float, constraint.lt)
    return minimum, maximum, exclusive


def _unwrap_optional(annotation: Any) -> tuple[Any, bool]:
    """Split ``X | None`` into ``X`` and True."""
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        members = [a for a in typing.get_args(annotation) if a is not type(None)]
        if len(members) == 1:
            return members[0], True
    return annotation, False


def _label(name: str) -> str:
    """Human-readable form of a snake_case field name."""
    words = name.replace("_", " ")
    for short, full in _ABBREVIATIONS.items():
        words = re.sub(rf"\b{short}\b", full, words)
    return words[0].upper() + words[1:]


def _mid_sentence(label: str) -> str:
    """Label without its capital, unless it starts with an abbreviation or a name."""
    first = label.split(" ", 1)[0]
    return label if first in _ABBREVIATIONS.values() else label[0].lower() + label[1:]
