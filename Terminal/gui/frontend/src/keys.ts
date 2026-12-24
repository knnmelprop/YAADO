import { useEffect, useRef } from "react";

/** Single-key shortcuts, as in the cockpit. They pause while the user types or a dialog is open. */
export function useKeys(actions: Record<string, () => void>): void {
  const current = useRef(actions);
  current.current = actions;
  useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
      const target = event.target as HTMLElement;
      if (target.closest("input:not([type=range]), textarea, dialog, [role=combobox]")) return;
      const action = current.current[event.key];
      if (!action) return;
      const button = target.closest<HTMLElement>("button, summary");
      if (event.key === " " && button) {
        // Space belongs to a button reached by keyboard. After a mouse click the focus is only left over.
        if (button.matches(":focus-visible")) return;
        button.blur();
      }
      event.preventDefault();
      action();
    };
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);
}
