/** How to show a quantity: divide the SI value by `scale` and write `unit` after it. */
export interface Scale {
  scale: number;
  unit: string;
}

/** Units for quantities that get unwieldy in SI base units: [from, scale, unit]. */
const READABLE: Record<string, [number, number, string][]> = {
  m: [[5000, 1000, "km"]],
  Pa: [
    [1e6, 1e6, "MPa"],
    [1e3, 1e3, "kPa"],
  ],
  N: [
    [1e6, 1e6, "MN"],
    [1e4, 1e3, "kN"],
  ],
  "N*s": [[1e4, 1e3, "kN·s"]],
  // Fuel consumption is a few hundred-thousandths of the base unit.
  "kg/(N*s)": [[0, 1e-6, "mg/(N·s)"]],
};

/** Pick a readable unit for values up to `largest`. */
export function scaleFor(unit: string, largest: number): Scale {
  const fit = READABLE[unit]?.find(([from]) => Math.abs(largest) >= from);
  return fit ? { scale: fit[1], unit: fit[2] } : { scale: 1, unit: prettyUnit(unit) };
}

/** `m^2` and `kg/(N*s)` as an engineer writes them. */
export function prettyUnit(unit: string): string {
  return unit.replace("^2", "²").replace("^3", "³").replace(/\*/g, "·");
}

/** A number with a sensible count of digits for its size. */
export function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "n/a";
  const size = Math.abs(value);
  if (size !== 0 && (size < 1e-3 || size >= 1e7)) return value.toExponential(2).replace("e+", "e");
  if (Number.isInteger(value)) return grouped(value, 0, false);
  const digits = size >= 1000 ? 0 : size >= 100 ? 1 : size >= 10 ? 2 : size >= 0.1 ? 3 : 4;
  return grouped(value, digits, true);
}

/** Digits after the point that keep a live readout from jumping in width. */
export function readoutDigits(largest: number): number {
  const size = Math.abs(largest);
  return size >= 200 ? 0 : size >= 50 ? 1 : size >= 1 ? 2 : 4;
}

/** A live readout with a fixed count of digits. Rounding must not leave a "-0". */
export function readout(value: number | null | undefined, digits: number): string {
  if (value === null || value === undefined) return "n/a";
  const text = value.toFixed(digits);
  return Number(text) === 0 ? text.replace("-", "") : text;
}

/** A label inside a sentence: `Dynamic pressure` becomes `dynamic pressure`, Mach stays. */
export function midSentence(label: string): string {
  return /^(Mach|Reynolds|[A-Z]{2})/.test(label) ? label : label.charAt(0).toLowerCase() + label.slice(1);
}

function grouped(value: number, digits: number, trim: boolean): string {
  const fixed = value.toFixed(digits);
  const text = trim && digits > 0 ? fixed.replace(/\.?0+$/, "") : fixed;
  if (Math.abs(value) < 10_000) return text;
  // A thin space groups thousands without looking like a decimal comma.
  return text.replace(/\B(?=(\d{3})+(?!\d))(?<!\.\d*)/g, "\u2009");
}

/** The time of a run as `12-24 10:04`. */
export function formatRunTime(iso: string | null | undefined): string {
  return iso ? `${iso.slice(5, 10)} ${iso.slice(11, 16)}` : "";
}

export function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const minutes = Math.floor(seconds / 60);
  return `${minutes} min ${Math.floor(seconds - 60 * minutes)} s`;
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(0)} kB`;
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
}
