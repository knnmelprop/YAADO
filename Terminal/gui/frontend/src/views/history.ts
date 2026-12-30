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
  const [past, setPast] = useState<VehicleConfig[]>([]);
  const [future, setFuture] = useState<VehicleConfig[]>([]);

  /** Save an edit, so that it can be undone. */
  const edit = useCallback(async (config: VehicleConfig) => {
    const { latest, write } = current.current;
    const before = latest();
    await write(config);
    if (JSON.stringify(before) === JSON.stringify(latest())) return;
    setPast((old) => [...old, before].slice(-LENGTH));
    setFuture([]);
  }, []);

  const step = async (from: VehicleConfig[], back: boolean) => {
    const { latest, write, settle, moved, failed } = current.current;
    const goal = from.at(-1);
    if (!goal) return;
    try {
      await settle();
      const now = latest();
      await write(goal);
      const [leave, enter] = back ? [setPast, setFuture] : [setFuture, setPast];
      leave((old) => old.filter((item) => item !== goal));
      enter((old) => [...old, now]);
      moved();
    } catch (error) {
      failed(error as Error);
    }
  };
  const undo = () => step(past, true);
  const redo = () => step(future, false);

  const keys = useRef({ undo, redo });
  keys.current = { undo, redo };
  useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      const key = event.key.toLowerCase();
      if (!(event.ctrlKey || event.metaKey) || event.altKey || (key !== "z" && key !== "y")) return;
      // A field that is being typed in has an undo of its own.
      if ((event.target as HTMLElement).closest("input, textarea, dialog")) return;
      event.preventDefault();
      void (key === "y" || event.shiftKey ? keys.current.redo() : keys.current.undo());
    };
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);

  return { edit, undo, redo, canUndo: past.length > 0, canRedo: future.length > 0 };
}
