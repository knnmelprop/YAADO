/** Line drawings of components and solvers on a 24 x 24 grid. */

const circle = (x: number, y: number, r: number) => `M${x - r} ${y}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0`;

interface Drawing {
  line: string;
  /** Areas drawn solid. */
  solid?: string;
}

const AXES = "M4 3V20H21";
const BODY = "M2 12C6 8.6 9 8 12 8H21.5V16H12C9 16 6 15.4 2 12Z";
const AIRFOIL = "M2 13C5 7.5 11 7 22 14.5C15 16 5.5 17 2 13Z";
const NOZZLE = "M3 5C9 5 9 9.5 12 9.5S17 7.5 21 4M3 19C9 19 9 14.5 12 14.5S17 16.5 21 20";
const TRAJECTORY = "M3 20C6 10.5 11 5.5 20 4.5M14.8 3L20.5 4.4L16.8 9";
const MARKED_BODY = "M2 12H22M12.5 12L16.5 5L20.5 12";

const DRAWINGS: Record<string, Drawing> = {
  // Components, by type
  axisymmetric_body: { line: BODY },
  solid_motor: { line: "M2.5 7.5H15V16.5H2.5ZM15 10.5L21 7V17L15 13.5M5.5 12H12" },
  ramjet_engine: { line: "M8 5.5H17L21.5 8M8 18.5H17L21.5 16M2 12L11 9V15ZM15 9V15" },
  turbojet_engine: {
    line: `${circle(12, 12, 9)}${circle(12, 12, 2.5)}M12 3V9.5M12 14.5V21M3 12H9.5M14.5 12H21M5.6 5.6L10.2 10.2M13.8 13.8L18.4 18.4M18.4 5.6L13.8 10.2M10.2 13.8L5.6 18.4`,
  },
  electric_propeller: {
    line: `${circle(12, 12, 2)}M12 10C8.5 8 9 3.5 11 2.5C13.5 3.5 14 7 12 10ZM12 14C15.5 16 15 20.5 13 21.5C10.5 20.5 10 17 12 14Z`,
  },
  fins: { line: "M2 18H22M5 18L13.5 5.5H18L19 18" },
  wing: { line: "M12 5L22 14.5V18L12 13.5L2 18V14.5Z" },
  fuel_tank: { line: "M5 7H19C21 7 22 9 22 12S21 17 19 17H5C3 17 2 15 2 12S3 7 5 7ZM10 7V4.5H14V7M2.2 12.5C6 10.8 9 14 12.5 12.6S19 11.5 21.8 12.6" },
  battery: { line: "M2.5 7.5H19V16.5H2.5ZM19 10.5H21.5V13.5H19M6 10V14M9.5 10V14M13 10V14" },
  equipment: { line: "M3.5 8L12 3.5L20.5 8V16.5L12 21L3.5 16.5ZM3.5 8L12 12.5L20.5 8M12 12.5V21" },
  mass: { line: circle(12, 12, 8.5), solid: "M12 3.5A8.5 8.5 0 0 1 20.5 12H12ZM12 20.5A8.5 8.5 0 0 1 3.5 12H12Z" },

  // Solvers, by id
  point_mass_3dof_boost: { line: TRAJECTORY },
  parachute_descent: { line: "M3 11C3 1 21 1 21 11ZM3 11L12 21L21 11M12 11V21" },
  landing_dispersion: { line: "M3 12A9 5 0 1 0 21 12A9 5 0 1 0 3 12ZM12 7V17M7 12H17" },
  launch_angle_optimizer: { line: "M3 20H21M3 20L17.5 4.5M12 20A9 9 0 0 0 9.2 13.5" },
  aircraft_performance: { line: `${AXES}M7.5 16.5C7 10 9.5 5.5 14 5.5S20.5 10 18.5 16.5` },
  heiser_pratt_cycle: { line: `${AXES}M7.5 16.5C7.5 10 10 6.5 18 5.5C18.5 11 15 15 7.5 16.5Z` },
  mattingly_cycle: { line: "M2.5 9L9 6H15L21.5 8.5M2.5 15L9 18H15L21.5 15.5M9 6V18M15 6V18" },
  grzywka_nozzle: { line: `${NOZZLE}M12 9.5V14.5` },
  conical_inlet: { line: "M5 12L21 7V17ZM5 12L15 2.5M5 12L15 21.5" },
  multi_shock_inlet: { line: "M2.5 20L10 17.5L16 13.5L21.5 13M2.5 20L17 4M10 17.5L17 4M16 13.5L17 4H21.5" },
  bates_grain: { line: `${circle(12, 12, 9)}${circle(12, 12, 4)}M12 3V8M12 16V21M3 12H8M16 12H21` },
  xfoil_polar: { line: AIRFOIL },
  drag_buildup: { line: `${AXES}M7 20V15.5H11V20M11 15.5V10.5H15V20M15 10.5V6H19V20` },
  avl_vortex_lattice: { line: "M2.5 18L9 6H21.5L19.5 18ZM4.7 14H20.2M6.8 10H20.8M8.2 18L13.2 6M13.8 18L17.4 6" },
  su2_decks: { line: "M5.5 3H14.5L18.5 7V21H5.5ZM8.5 11H15.5M8.5 14.5H15.5M8.5 18H13" },
  su2: { line: "M2 7.5C7 7.5 8 4 12 4S17 7.5 22 7.5M2 16.5C7 16.5 8 20 12 20S17 16.5 22 16.5M7 12C9.5 9 14.5 9 17 12C14.5 15 9.5 15 7 12Z" },
  gmsh_euler_mesh: { line: "M2.5 19.5L12 3.5L21.5 19.5ZM7.2 11.5H16.8L12 19.5Z" },
  gmsh_step_slicer: { line: `${BODY}M9 4.5V19.5M13.5 4.5V19.5M18 4.5V19.5` },
  openvsp_model: { line: "M12 2.5V21.5M12 8L22 14V16.5L12 13.5L2 16.5V14ZM8 21.5L12 18.5L16 21.5" },
  inertia_buildup: { line: "M3 12C3 7 7 3 12 3S21 7 21 12 17 21 12 21 3 17 3 12ZM12 8V16M8 12H16" },
  barrowman_stability: { line: `${MARKED_BODY}M7 8.5V15.5`, solid: circle(7, 12, 2.6) },
  barrowman_extended: { line: "M2 18H15M4 18L9.5 7H12.5L13.5 18M19 7V18M16.8 9.2L19 7L21.2 9.2M16.8 15.8L19 18L21.2 15.8" },
  datcom_class_stability: { line: `${AXES}M7 16C10.5 16 10 7 12.5 7S16 12.5 20.5 13.5` },
  ackeret_fin_check: { line: "M6 12L12 9.5L18 12L12 14.5ZM6 12L11 3M6 12L11 21M18 12L22 5M18 12L22 19" },

  // Fallbacks for solvers without a drawing of their own, by discipline
  "FLIGHT DYNAMICS": { line: TRAJECTORY },
  PROPULSION: { line: NOZZLE },
  AERODYNAMICS: { line: AIRFOIL },
  AIRFRAME: { line: BODY },
  "STABILITY & CONTROL": { line: MARKED_BODY },
};
const UNKNOWN: Drawing = { line: "M4 4H20V20H4Z" };

/** Drawing of the first name that has one. */
export function Icon({ names }: { names: (string | undefined)[] }) {
  const { line, solid } = names.map((name) => DRAWINGS[name ?? ""]).find(Boolean) ?? UNKNOWN;
  return (
    <svg className="glyph" viewBox="0 0 24 24" aria-hidden="true">
      {solid && <path d={solid} fill="currentColor" stroke="none" />}
      <path d={line} />
    </svg>
  );
}
