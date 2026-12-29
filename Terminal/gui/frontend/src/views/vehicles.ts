import type { ComponentInfo, VehicleConfig, VehicleDetail } from "../api/client";
import { formatNumber, prettyUnit } from "../format";
import { CG, type Travel } from "../scene/drag";

export type Store = ComponentInfo["store"];
export interface Installed {
  store: Store;
  name: string;
  component: Record<string, unknown> & { type?: string };
}

/** Components of a vehicle in the order the Hangar lists them. */
export function installedComponents(config: VehicleConfig): Installed[] {
  const groups = (["bodies", "aero_surfaces", "propulsion", "equipment"] as const).flatMap((store) =>
    Object.entries(config[store] ?? {}).map(([name, component]) => ({ store, name, component: { ...component } })),
  );
  const mass = config.mass_properties;
  return mass ? [...groups, { store: "mass_properties", name: "mass_properties", component: { ...mass } }] : groups;
}

/** Copy of a vehicle with one component replaced, or removed if it is null. */
export function withComponent(
  config: VehicleConfig,
  store: Store,
  name: string,
  component: Record<string, unknown> | null,
): VehicleConfig {
  if (store === "mass_properties") return { ...config, mass_properties: component as VehicleConfig["mass_properties"] };
  const others = Object.entries(config[store] ?? {});
  const kept = component
    ? others.some(([key]) => key === name)
      ? others.map(([key, value]) => [key, key === name ? component : value])
      : [...others, [name, component]]
    : others.filter(([key]) => key !== name);
  return { ...config, [store]: Object.fromEntries(kept) };
}

/** Copy of a vehicle with a component under another name, in the same place. */
export function withRenamed(config: VehicleConfig, store: Store, from: string, to: string): VehicleConfig {
  if (store === "mass_properties") return config;
  const entries = Object.entries(config[store] ?? {}).map(([key, value]) => [key === from ? to : key, value]);
  return { ...config, [store]: Object.fromEntries(entries) };
}

/** Field that places a component along the body, if its type has one. */
export function positionField(info: ComponentInfo | undefined): string | undefined {
  return info?.fields.map((field) => field.name).find((name) => name === "root_le_from_nose" || name === "x_from_nose" || name === "cg_from_nose");
}

/** Where on the body the components can be dragged to. */
export function travels(vehicle: VehicleDetail, catalog: ComponentInfo[]): Record<string, Travel> {
  const { shape, config } = vehicle;
  const all: Record<string, Travel> = {};
  for (const { name, component } of installedComponents(config)) {
    if (!positionField(catalog.find((info) => info.type === component.type))) continue;
    const position = name === CG ? shape.cg : shape.parts.find((part) => part.name === name)?.position;
    if (typeof position !== "number") continue;
    const root = typeof component.chord_root === "number" ? component.chord_root : 0;
    all[name] = { position, low: 0, high: Math.max(position, (shape.length ?? 0) - root) };
  }
  return all;
}

/** One line of facts below the vehicle's name. */
export function vehicleFacts(vehicle: VehicleDetail): string {
  const { shape, config } = vehicle;
  const bodies = Object.values(config.bodies ?? {});
  const body = bodies.find((item) => !item.x_from_nose && !item.y && !item.z) ?? bodies[0];
  const mass = config.mass_properties?.total_mass;
  const facts = [];
  if (body) facts.push(`${formatNumber(shape.length || body.length)} m long`, `${formatNumber(body.diameter)} m in diameter`);
  if (mass) facts.push(`${formatNumber(mass)} kg at launch`);
  return facts.join(", ") || "No body or mass yet";
}

/** The first few set values of a component, for its row in a list. */
export function componentFacts(info: ComponentInfo | undefined, component: Installed["component"]): string {
  return (info?.fields ?? [])
    .filter((field) => (field.kind === "number" || field.kind === "integer") && typeof component[field.name] === "number")
    .slice(0, 3)
    .map((field) => `${field.label} ${formatNumber(component[field.name] as number)} ${prettyUnit(field.unit ?? "")}`.trim())
    .join(", ");
}
