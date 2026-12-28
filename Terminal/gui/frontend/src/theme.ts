import { useSyncExternalStore } from "react";

/** Colors of one mode. CSS reads them as `--name`; plots and the 3D view read them here. */
const PALETTES = {
  dark: {
    bg: "#0A0C11",
    panel: "#11141A",
    line: "#2A2F38",
    text: "#F2F3F5",
    muted: "#A4A9B2",
    grid: "#1E222A",
    track: "#343A45",
    stage: "#191D25",
    playhead: "#FF5CFF",
    focus: "#25C5C9",
    problem: "#FF8A7A",
    hull: "#8E5A93",
  },
  light: {
    bg: "#F7F7F9",
    panel: "#FFFFFF",
    line: "#D4D6DC",
    text: "#0A0C11",
    muted: "#565A64",
    grid: "#E4E6EA",
    track: "#CFD2D9",
    stage: "#E9EAEE",
    playhead: "#B800B8",
    focus: "#0B7C80",
    problem: "#B3261E",
    hull: "#EBD3EC",
  },
} as const;

/** The logo's magenta, the same in both modes. */
export const ACCENT = "#FF00FF";

export type Mode = keyof typeof PALETTES;
export type Palette = Record<keyof (typeof PALETTES)["dark"], string>;

const STORAGE_KEY = "yaado-mode";
const systemDark = window.matchMedia?.("(prefers-color-scheme: dark)");
const listeners = new Set<() => void>();
let mode: Mode = storedMode() ?? (systemDark?.matches === false ? "light" : "dark");

function storedMode(): Mode | null {
  const stored = window.localStorage.getItem(STORAGE_KEY);
  return stored === "dark" || stored === "light" ? stored : null;
}

/** Write the colors of the current mode to the page. */
export function applyTheme(): void {
  const root = document.documentElement;
  root.style.colorScheme = mode;
  root.style.setProperty("--accent", ACCENT);
  for (const [name, color] of Object.entries(PALETTES[mode])) root.style.setProperty(`--${name}`, color);
}

function setMode(next: Mode): void {
  mode = next;
  applyTheme();
  for (const listener of listeners) listener();
}

// Follow the system until the user picks a mode here.
systemDark?.addEventListener("change", (event) => {
  if (storedMode() === null) setMode(event.matches ? "dark" : "light");
});

export function toggleMode(): void {
  const next = mode === "dark" ? "light" : "dark";
  window.localStorage.setItem(STORAGE_KEY, next);
  setMode(next);
}

export function useMode(): Mode {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => mode,
  );
}

export function usePalette(): Palette {
  return PALETTES[useMode()];
}
