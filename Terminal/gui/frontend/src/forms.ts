import type { FieldOption, FieldProblem, FormField } from "./api/client";
import { prettyUnit } from "./format";

/** Contents of a form as the user typed them. List fields hold one entry per record. */
export type FormValues = { [name: string]: string | FormValues[] };
export type FormErrors = { [name: string]: string };
export type FormOptions = { [name: string]: FieldOption[] };
type Json = { [key: string]: unknown };

/** Text that stands for a stored value in an input. */
function toText(value: unknown): string {
  if (value === null || value === undefined) return "";
  return Array.isArray(value) ? value.join(", ") : String(value);
}

/** Starting contents of a solver's form. */
export function defaultValues(fields: FormField[], options: FormOptions = {}): FormValues {
  return Object.fromEntries(
    fields.map((field) => {
      const text = toText(field.default);
      const offered = options[field.name] ?? [];
      const listed = offered.some((option) => option.value === text);
      return [field.name, !listed && field.preselect ? (offered[0]?.value ?? text) : text];
    }),
  );
}

/** Keep a form's contents usable after its choices changed with the vehicle. */
export function refreshChoices(fields: FormField[], values: FormValues, options: FormOptions): FormValues {
  const fresh = defaultValues(fields, options);
  return Object.fromEntries(
    fields.map((field) => {
      const current = values[field.name] ?? fresh[field.name]!;
      const offered = options[field.name];
      const stale = offered && current !== "" && !offered.some((option) => option.value === current);
      return [field.name, stale || (field.preselect && current === "") ? fresh[field.name]! : current];
    }),
  );
}

/** What a form changes about the defaults, written out: `Launch Angle 75 deg`. */
export function changedValues(fields: FormField[], values: FormValues, options: FormOptions = {}): { name: string; text: string }[] {
  const defaults = defaultValues(fields, options);
  return fields.flatMap((field) => {
    const value = values[field.name];
    if (typeof value !== "string" || value.trim() === defaults[field.name]) return [];
    return [{ name: field.name, text: `${field.label} ${inWords(field, value.trim(), options[field.name])}` }];
  });
}

function inWords(field: FormField, value: string, offered?: FieldOption[]): string {
  if (value === "") return field.placeholder || "not set";
  if (field.kind === "boolean") return value === "true" ? "yes" : "no";
  const label = (offered ?? field.options ?? []).find((option) => option.value === value)?.label;
  return label ?? `${value} ${prettyUnit(field.unit)}`.trim();
}

/** What is wrong with the text of one input, or null. The server checks again. */
export function checkField(field: FormField, text: string): string | null {
  const value = text.trim();
  if (value === "") {
    if (!field.required || field.kind === "text") return null;
    return field.kind === "choice" ? "Choose one" : "Enter a value";
  }
  if (field.kind === "number" || field.kind === "integer") {
    const number = Number(value);
    if (!Number.isFinite(number)) return "Enter a number";
    if (field.kind === "integer" && !Number.isInteger(number)) return "Enter a whole number";
    return checkBounds(field, number);
  }
  if (field.kind === "numbers") {
    const numbers = value.split(",").filter((part) => part.trim() !== "").map(Number);
    if (numbers.length === 0 || numbers.some((number) => !Number.isFinite(number)))
      return "Enter numbers separated by commas";
    return numbers.map((number) => checkBounds(field, number)).find(Boolean) ?? null;
  }
  return null;
}

function checkBounds(field: FormField, value: number): string | null {
  const { minimum, maximum } = field;
  if (minimum !== null && minimum !== undefined) {
    if (field.exclusive_minimum && value <= minimum) return `Must be more than ${minimum}`;
    if (value < minimum) return `Must be at least ${minimum}`;
  }
  if (maximum !== null && maximum !== undefined && value > maximum) return `Must be at most ${maximum}`;
  return null;
}

/** Problems of a whole form by field name. Records of a list are named `list.0.field`. */
export function checkForm(fields: FormField[], values: FormValues): FormErrors {
  const errors: FormErrors = {};
  for (const field of fields) {
    const value = values[field.name] ?? "";
    if (typeof value !== "string") {
      value.forEach((record, index) => {
        for (const [name, message] of Object.entries(checkForm(field.items ?? [], record)))
          errors[`${field.name}.${index}.${name}`] = message;
      });
      continue;
    }
    if (blankGroup(field, fields, values)) continue;
    const message = checkField(field, value);
    if (message) errors[field.name] = message;
  }
  return errors;
}

/** Whether a nested model, such as a component's mass, was left empty as a whole. */
function blankGroup(field: FormField, fields: FormField[], values: FormValues): boolean {
  const prefix = groupOf(field.name);
  if (prefix === null) return false;
  return fields
    .filter((other) => groupOf(other.name) === prefix && other.kind !== "text")
    .every((other) => values[other.name] === "" || values[other.name] === undefined);
}

function groupOf(name: string): string | null {
  const dot = name.lastIndexOf(".");
  return dot < 0 ? null : name.slice(0, dot);
}

/** Contents of a component's form. */
export function componentToForm(fields: FormField[], component: Json): FormValues {
  return Object.fromEntries(
    fields.map((field) => {
      const value = field.name
        .split(".")
        .reduce<unknown>((node, key) => (node as Json | null | undefined)?.[key], component);
      if (field.kind === "list")
        return [field.name, ((value as Json[] | undefined) ?? []).map((row) => componentToForm(field.items ?? [], row))];
      return [field.name, toText(value)];
    }),
  );
}

/** Component described by a form, on top of what the form does not show. */
export function formToComponent(fields: FormField[], values: FormValues, original: Json): Json {
  const component: Json = structuredClone(original);
  for (const field of fields) {
    const path = field.name.split(".");
    const last = path.pop()!;
    if (path.length > 0 && blankGroup(field, fields, values)) {
      component[path[0]!] = null;
      continue;
    }
    const parent = path.reduce<Json>((node, key) => (node[key] ??= {}) as Json, component);
    const value = values[field.name] ?? "";
    if (typeof value !== "string") {
      parent[last] = value.map((record) => formToComponent(field.items ?? [], record, {}));
    } else if (value.trim() === "" && field.kind !== "text") {
      parent[last] = null;
    } else if (value.trim() === "" && !field.required) {
      parent[last] = field.default ?? null;
    } else {
      parent[last] = parseText(field, value.trim());
    }
  }
  return component;
}

function parseText(field: FormField, text: string): unknown {
  if (field.kind === "number" || field.kind === "integer") return Number(text);
  if (field.kind === "numbers") return text.split(",").filter((part) => part.trim() !== "").map(Number);
  if (field.kind === "boolean") return text === "true";
  return text;
}

/** Problems the server reported below `prefix`, by field name. */
export function serverErrors(problems: FieldProblem[], prefix: (string | number)[]): FormErrors {
  const errors: FormErrors = {};
  for (const { path, message } of problems) {
    // Pydantic adds the component's type to the path, which the form does not show.
    if (prefix.every((part, index) => path[index] === part))
      errors[path.slice(prefix.length).join(".")] = message;
  }
  return errors;
}

/** Move the message of a whole nested model to its first input. One that fits no input gets the name "". */
export function placeErrors(fields: FormField[], errors: FormErrors): FormErrors {
  return Object.fromEntries(
    Object.entries(errors).map(([name, message]) => {
      if (fields.some((field) => name === field.name || name.startsWith(`${field.name}.`))) return [name, message];
      const first = fields.find((field) => name !== "" && field.name.startsWith(`${name}.`));
      return [first?.name ?? "", message];
    }),
  );
}

/** Name for a new entry that is not taken: `fins`, then `fins_2`, `fins_3`, ... */
export function freeName(base: string, taken: Iterable<string>): string {
  const names = new Set(taken);
  if (!names.has(base)) return base;
  let number = 2;
  while (names.has(`${base}_${number}`)) number += 1;
  return `${base}_${number}`;
}
