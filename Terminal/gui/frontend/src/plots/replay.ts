import { useCallback, useEffect, useRef, useState } from "react";
import type { SeriesMarker } from "../api/client";

/** Flight seconds per second. */
export const SPEEDS = [1, 5, 10];
/** Seconds that the clock counts down before ignition. */
const COUNTDOWN = 5;
/** Real time between two pictures, and the most that one may skip, for example in a hidden tab [ms]. */
const FRAME = 30;
const LONGEST_FRAME = 250;

/** Mission time as `T−00:05` or `T+01:02.3`. */
export function missionTime(seconds: number): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  if (seconds < 0) return `T−00:${pad(Math.ceil(-seconds))}`;
  const tenths = Math.floor(seconds * 10 + 1e-6);
  const minutes = Math.floor(tenths / 600);
  return `T+${pad(minutes)}:${pad(Math.floor(tenths / 10) - 60 * minutes)}.${tenths % 10}`;
}

/** Where a replay starts: before ignition, or at once if the data start later in the flight. */
export function replayStart(first: number): number {
  return first === 0 ? -COUNTDOWN : first;
}

/** How many of the events, sorted by time, have happened. */
export function happened(events: SeriesMarker[], clock: number): number {
  return events.filter((event) => event.x <= clock).length;
}

/**
 * The marked position of a sweep, which can also move on its own.
 *
 * `clock` is below `first` during the countdown.
 */
export function useReplay(first: number, last: number, initial: number) {
  const [clock, setClock] = useState(initial);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  /** Whether the position is still the one that the page chose. */
  const untouched = useRef(true);
  /** Whether the pointer holds the slider or a marked line. */
  const held = useRef(false);

  useEffect(() => {
    if (!playing) return;
    let before = performance.now();
    let frame = 0;
    const step = (now: number) => {
      frame = requestAnimationFrame(step);
      if (now - before < FRAME) return;
      const passed = Math.min(now - before, LONGEST_FRAME) / 1000;
      before = now;
      if (!held.current) setClock((at) => Math.min(last, at + passed * speed));
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [playing, speed, last]);

  const ended = clock >= last;
  useEffect(() => {
    if (ended) setPlaying(false);
  }, [ended]);

  const seek = useCallback((at: number) => {
    untouched.current = false;
    setClock(at);
  }, []);
  const toggle = () => {
    if (!playing && (untouched.current || ended || clock === first)) seek(replayStart(first));
    setPlaying(!playing);
  };
  const hold = useCallback((now: boolean) => {
    held.current = now;
  }, []);
  return { clock, playing, speed, setSpeed, seek, toggle, hold };
}
