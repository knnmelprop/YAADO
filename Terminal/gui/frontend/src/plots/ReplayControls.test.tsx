import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { EventLog, Transport } from "./ReplayControls";

const events = [{ label: "Ignition", x: 0 }, { label: "Burnout", x: 2.9 }, { label: "Landing", x: 60.98 }];

it("lights the events that have happened, and goes to one on a click", () => {
  const pick = vi.fn();
  const { rerender } = render(<EventLog events={events} clock={-3} pick={pick} />);
  const lit = () => screen.getAllByRole("button").map((button) => button.className === "lit");
  expect(lit()).toEqual([false, false, false]);
  rerender(<EventLog events={events} clock={2.9} pick={pick} />);
  expect(lit()).toEqual([true, true, false]);
  expect(screen.getByRole("button", { current: "step" }).textContent).toBe("Burnout 2.90 s");
  fireEvent.click(screen.getByText("Landing"));
  expect(pick).toHaveBeenCalledWith(60.98);
});

it("plays and pauses with a click or p, and changes the speed", () => {
  const toggle = vi.fn();
  const speed = vi.fn();
  render(<Transport clock={-3} playing={false} speed={1} onToggle={toggle} onSpeed={speed} />);
  fireEvent.click(screen.getByText("Play"));
  fireEvent.keyDown(document.body, { key: "p" });
  expect(toggle).toHaveBeenCalledTimes(2);
  fireEvent.click(screen.getByText("10×"));
  expect(speed).toHaveBeenCalledWith(10);
  expect(screen.getByRole("timer").textContent).toBe("T−00:03");
});
