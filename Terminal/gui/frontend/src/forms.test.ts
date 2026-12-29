import { describe, expect, it } from "vitest";
import type { FormField } from "./api/client";
import {
  changedValues,
  checkField,
  checkForm,
  componentToForm,
  defaultValues,
  formToComponent,
  freeName,
  placeErrors,
  refreshChoices,
  serverErrors,
} from "./forms";

function field(name: string, changes: Partial<FormField> = {}): FormField {
  return {
    name,
    label: name,
    kind: "number",
    required: false,
    unit: "",
    description: "",
    exclusive_minimum: false,
    preselect: false,
    placeholder: "",
    ...changes,
  } as FormField;
}

const BODY = [
  field("length", { required: true, minimum: 0, exclusive_minimum: true }),
  field("nose_type", { kind: "choice", required: true }),
  field("nose_length"),
  field("mass.total_mass"),
  field("mass.cg_from_nose", { required: true }),
  field("mass.cg_source", { kind: "text", required: true }),
];

describe("checkField", () => {
  it("applies bounds, and knows whether the bound itself is allowed", () => {
    expect(checkField(BODY[0]!, "0")).toBe("Must be more than 0");
    expect(checkField(field("a", { minimum: 0 }), "0")).toBeNull();
    expect(checkField(field("a", { maximum: 90 }), "91")).toBe("Must be at most 90");
  });

  it("rejects text, fractions of whole numbers, and missing required values", () => {
    expect(checkField(field("a"), "fast")).toBe("Enter a number");
    expect(checkField(field("a", { kind: "integer" }), "2.5")).toBe("Enter a whole number");
    expect(checkField(BODY[0]!, " ")).toBe("Enter a value");
    expect(checkField(BODY[1]!, "")).toBe("Choose one");
    expect(checkField(field("a"), "")).toBeNull();
  });

  it("checks every entry of a list of numbers", () => {
    const machs = field("mach", { kind: "numbers", minimum: 0 });
    expect(checkField(machs, "0.8, 1.5, 2")).toBeNull();
    expect(checkField(machs, "0.8, x")).toBe("Enter numbers separated by commas");
    expect(checkField(machs, "0.8, -1")).toBe("Must be at least 0");
  });
});

describe("component forms", () => {
  const body = {
    type: "axisymmetric_body",
    length: 4.57,
    nose_type: "ogive",
    nose_length: null,
    mass: { type: "mass", total_mass: 1020, cg_from_nose: 2.1, cg_source: "Reference" },
  };

  it("returns the same component when nothing was edited", () => {
    expect(formToComponent(BODY, componentToForm(BODY, body), body)).toEqual(body);
  });

  it("changes nested values without losing what the form does not show", () => {
    const values = { ...componentToForm(BODY, body), "mass.total_mass": "990", nose_length: "0.95" };
    expect(formToComponent(BODY, values, body)).toEqual({
      ...body,
      nose_length: 0.95,
      mass: { ...body.mass, total_mass: 990 },
    });
  });

  it("drops a nested model whose numbers are all empty, instead of asking for them", () => {
    const values = { ...componentToForm(BODY, body), "mass.total_mass": "", "mass.cg_from_nose": "" };
    expect(checkForm(BODY, values)).toEqual({});
    expect(formToComponent(BODY, values, body).mass).toBeNull();
    expect(checkForm(BODY, { ...values, "mass.total_mass": "5" })).toEqual({ "mass.cg_from_nose": "Enter a value" });
  });

  describe("with a model nested in a nested model", () => {
    const part = [
      ...BODY,
      field("mass.inertia.ixx", { required: true }),
      field("mass.inertia.iyy", { required: true }),
      field("mass.inertia.ixy", { default: 0 }),
    ];
    const plain = { ...body, mass: { ...body.mass, inertia: null } };

    it("keeps the mass when only the inertia is empty", () => {
      expect(formToComponent(part, componentToForm(part, plain), plain)).toEqual(plain);
    });

    it("asks for the rest of a started inertia, and fills the products with their default", () => {
      const started = { ...componentToForm(part, plain), "mass.inertia.ixx": "2" };
      expect(checkForm(part, started)).toEqual({ "mass.inertia.iyy": "Enter a value" });
      const whole = { ...started, "mass.inertia.iyy": "3" };
      expect(formToComponent(part, whole, plain).mass).toEqual({ ...body.mass, inertia: { ixx: 2, iyy: 3, ixy: 0 } });
    });

    it("asks for the position of a part that has only an inertia", () => {
      const values = { ...componentToForm(part, { ...body, mass: null }), "mass.inertia.ixx": "2", "mass.inertia.iyy": "3" };
      expect(checkForm(part, values)).toEqual({ "mass.cg_from_nose": "Enter a value" });
    });
  });

  it("names the record and field of a problem in a list", () => {
    const fins = [field("control_surfaces", { kind: "list", items: [field("max_deflection", { maximum: 90 })] })];
    const values = componentToForm(fins, { control_surfaces: [{ max_deflection: 30 }, { max_deflection: 95 }] });
    expect(checkForm(fins, values)).toEqual({ "control_surfaces.1.max_deflection": "Must be at most 90" });
  });
});

describe("choices that depend on the vehicle", () => {
  const wing = field("surface", { kind: "choice", preselect: true });
  const offered = { surface: [{ value: "wing", label: "Wing" }, { value: "tail", label: "Tail" }] };

  it("starts with the first choice and keeps a valid one", () => {
    expect(defaultValues([wing], offered)).toEqual({ surface: "wing" });
    expect(refreshChoices([wing], { surface: "tail" }, offered)).toEqual({ surface: "tail" });
  });

  it("replaces a choice that another vehicle does not have", () => {
    expect(refreshChoices([wing], { surface: "canard" }, offered)).toEqual({ surface: "wing" });
  });
});

it("writes out what differs from the defaults", () => {
  const fields = [
    field("mach", { label: "Mach Number", default: 0.3, required: true }),
    field("area", { label: "Reference Area", unit: "m^2", placeholder: "body" }),
    field("body", { label: "Model the Body", kind: "boolean", default: true }),
    field("surface", { label: "Surface", kind: "choice", preselect: true }),
    field("limit", { label: "Speed Limit", default: 10, placeholder: "none" }),
  ];
  const options = { surface: [{ value: "wing", label: "Main wing" }, { value: "tail", label: "Tail fins" }] };
  const texts = (changes: object) =>
    changedValues(fields, { ...defaultValues(fields, options), ...changes }, options).map((change) => change.text);
  expect(texts({})).toEqual([]);
  expect(texts({ mach: "0.5", area: "0.2" })).toEqual(["Mach Number 0.5", "Reference Area 0.2 m²"]);
  expect(texts({ body: "false", surface: "tail", limit: "" })).toEqual(["Model the Body no", "Surface Tail fins", "Speed Limit none"]);
});

it("shows the message of a nested model at its first input", () => {
  const fields = [field("length"), field("inlet.capture_area"), field("inlet.spike_length"), field("flaps", { kind: "list" })];
  const errors = { inlet: "set both", length: "too long", "flaps.0.angle": "too far", other: "unknown" };
  expect(placeErrors(fields, errors)).toEqual({
    "inlet.capture_area": "set both",
    length: "too long",
    "flaps.0.angle": "too far",
    "": "unknown",
  });
});

it("maps the server's problems to fields", () => {
  const problems = [
    { path: ["bodies", "fuselage", "axisymmetric_body", "nose_length"], message: "too long" },
    { path: ["bodies", "other", "axisymmetric_body", "length"], message: "not ours" },
  ];
  expect(serverErrors(problems, ["bodies", "fuselage", "axisymmetric_body"])).toEqual({ nose_length: "too long" });
});

it("finds a free name", () => {
  expect(freeName("fins", [])).toBe("fins");
  expect(freeName("fins", ["fins", "fins_2"])).toBe("fins_3");
});

describe("nested inlet", () => {
  const RAMJET = [
    field("design_mach", { required: true }),
    field("inlet.capture_area"),
    field("inlet.ramp_angles", { kind: "numbers", unit: "deg" }),
  ];

  it("drops an empty inlet as a whole, and keeps a ramp list entered alone", () => {
    const ramjet = { type: "ramjet_engine", design_mach: 2.6, inlet: null };
    const empty = componentToForm(RAMJET, ramjet);
    expect(formToComponent(RAMJET, empty, ramjet).inlet).toBeNull();

    const ramps = { ...empty, "inlet.ramp_angles": "7.6, 8.5" };
    expect(formToComponent(RAMJET, ramps, ramjet).inlet).toEqual({ capture_area: null, ramp_angles: [7.6, 8.5] });
  });
});
