import { useCallback, useEffect, useRef, useState } from "react";
import type { VehicleConfig } from "../api/client";

const LENGTH = 100;

/**
 * Undo and redo for the edits of a vehicle. `latest` gives the vehicle as it is, `write` saves
 * one, and `settle` first saves what is still being typed. `moved` is called after a step.
 */
export function useHistory(props: {
  latest: () => VehicleConfig;
  write: (config: VehicleConfig) => Promise<unknown>;
  settle: () => Promise<unknown>;
  moved: () => void;
  failed: (error: Error) => void;
}) {
  const current = useRef(props);
  current.current = props;
  const stacks = useRef<{ past: VehicleConfig[]; future: VehicleConfig[] }>({ past: [], future: [] });
  const [, redraw] = useState(0);
  const keep = useCallback((past: VehicleConfig[], future: VehicleConfig[]) => {
    stacks.current = { past: past.slice(-LENGTH), future };
    redraw((old) => old + 1);
  }, []);

  /** Save an edit, so that it can be undone. */
  const edit = useCallback(async (config: VehicleConfig) => {
    const { latest, write } = current.current;
    const before = latest();
    await write(config);
    if (JSON.stringify(before) === JSON.stringify(latest())) return;
    keep([...stacks.current.past, before], []);
  }, [keep]);

  const step = async (back: boolean) => {
    const { latest, write, settle, moved, failed } = current.current;
    try {
      await settle();
      const { past, future } = stacks.current;
      const goal = (back ? past : future).at(-1);
      if (!goal) return;
      const now = latest();
      await write(goal);
      if (back) keep(past.slice(0, -1), [...future, now]);
      else keep([...past, now], future.slice(0, -1));
      moved();
    } catch (error) {
      failed(error as Error);
    }
  };
  // Each step starts from where the one before it ended, however fast the keys are pressed.
  const queue = useRef(Promise.resolve());
  const undo = () => { queue.current = queue.current.then(() => step(true)); };
  const redo = () => { queue.current = queue.current.then(() => step(false)); };

  const keys = useRef({ undo, redo });
  keys.current = { undo, redo };
  useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      const key = event.key.toLowerCase();
      if (!(event.ctrlKey || event.metaKey) || event.altKey || (key !== "z" && key !== "y")) return;
      // A field that is being typed in has an undo of its own.
      if ((event.target as HTMLElement).closest("input, textarea, dialog")) return;
      event.preventDefault();
      if (key === "y" || event.shiftKey) keys.current.redo();
      else keys.current.undo();
    };
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);

  return { edit, undo, redo, canUndo: stacks.current.past.length > 0, canRedo: stacks.current.future.length > 0 };
}
