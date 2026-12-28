import { useEffect, useRef } from "react";

/** Scroll the element that gets the returned ref into view when it first appears. */
export function useScrollIntoView<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  useEffect(() => {
    // Not returned: newer browsers return a promise, which React would call as the cleanup.
    ref.current?.scrollIntoView?.();
  }, []);
  return ref;
}
