import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { happened, missionTime, useReplay } from "./replay";

it("writes the mission time before and after ignition", () => {
  expect(missionTime(-5)).toBe("T−00:05");
  expect(missionTime(-0.2)).toBe("T−00:01");
  expect(missionTime(0)).toBe("T+00:00.0");
  expect(missionTime(2.9)).toBe("T+00:02.9");
  expect(missionTime(59.99)).toBe("T+00:59.9");
  expect(missionTime(612.34)).toBe("T+10:12.3");
});

it("counts the events that have happened", () => {
  const events = [{ label: "Ignition", x: 0 }, { label: "Burnout", x: 2.9 }, { label: "Landing", x: 60 }];
  expect([-1, 0, 2.89, 2.9, 60].map((clock) => happened(events, clock))).toEqual([0, 1, 1, 2, 3]);
});

describe("useReplay", () => {
  beforeEach(() => void vi.useFakeTimers({ toFake: ["requestAnimationFrame", "cancelAnimationFrame", "performance"] }));
  afterEach(() => void vi.useRealTimers());
  const wait = (seconds: number) => act(() => void vi.advanceTimersByTime(1000 * seconds));

  it("counts down, plays at the chosen speed, pauses and stops at the end", () => {
    const { result } = renderHook(() => useReplay(0, 60, 30));
    act(() => result.current.toggle());
    expect(result.current.clock).toBe(-5);
    wait(6);
    expect(result.current.clock).toBeCloseTo(1, 0);
    act(() => result.current.setSpeed(10));
    wait(2);
    expect(result.current.clock).toBeCloseTo(21, 0);
    act(() => result.current.toggle());
    const paused = result.current.clock;
    wait(2);
    expect(result.current.clock).toBe(paused);
    act(() => result.current.toggle());
    wait(5);
    expect(result.current.clock).toBe(60);
    expect(result.current.playing).toBe(false);
  });

  it("goes on from a chosen position, and waits while the slider is held", () => {
    const { result } = renderHook(() => useReplay(0, 60, 30));
    act(() => result.current.seek(12));
    act(() => result.current.toggle());
    expect(result.current.clock).toBe(12);
    act(() => result.current.hold(true));
    wait(2);
    expect(result.current.clock).toBe(12);
    act(() => result.current.hold(false));
    wait(1);
    expect(result.current.clock).toBeCloseTo(13, 0);
  });

  it("starts data from later in a flight without a countdown", () => {
    const { result } = renderHook(() => useReplay(30, 90, 80));
    act(() => result.current.toggle());
    expect(result.current.clock).toBe(30);
  });
});
