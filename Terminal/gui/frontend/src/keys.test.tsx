import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { useKeys } from "./keys";

function setup() {
  const [run, space] = [vi.fn(), vi.fn()];
  function Page() {
    useKeys({ " ": space });
    return <button onClick={run}>Run</button>;
  }
  render(<Page />);
  return { user: userEvent.setup(), run, space };
}

it("does not press a button again with Space after a click", async () => {
  const { user, run, space } = setup();
  await user.click(screen.getByRole("button"));
  // jsdom takes every focus for one by keyboard.
  screen.getByRole("button").matches = () => false;
  await user.keyboard(" ");
  expect(run).toHaveBeenCalledTimes(1);
  expect(space).toHaveBeenCalledTimes(1);
});

it("leaves Space to a button that was reached by keyboard", async () => {
  const { user, run, space } = setup();
  await user.tab();
  screen.getByRole("button").matches = () => true;
  await user.keyboard(" ");
  expect(run).toHaveBeenCalledTimes(1);
  expect(space).not.toHaveBeenCalled();
});
