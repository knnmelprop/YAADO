import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it, vi } from "vitest";
import { useKeys } from "../keys";
import { Select } from "./Select";

const CHOICES = [
  { value: "a", label: "Alpha", group: "Yours" },
  { value: "b", label: "Beta", group: "Yours" },
  { value: "c", label: "Gamma", group: "Examples" },
];

function setup() {
  const change = vi.fn();
  const shortcut = vi.fn();
  function Page() {
    const [value, setValue] = useState("a");
    useKeys({ g: shortcut, Escape: shortcut, Delete: shortcut });
    return (
      <>
        <Select aria-label="Vehicle" choices={CHOICES} value={value} onChange={(next) => { change(next); setValue(next); }} />
        <p>Elsewhere</p>
      </>
    );
  }
  render(<Page />);
  return { user: userEvent.setup(), change, shortcut, box: screen.getByRole("combobox", { name: "Vehicle" }) };
}

it("opens a grouped list and takes a click", async () => {
  const { user, change, box } = setup();
  await user.click(box);
  expect(screen.getByRole("group", { name: "Examples" })).toBeTruthy();
  expect(screen.getByRole("option", { name: "Alpha" }).getAttribute("aria-selected")).toBe("true");
  await user.click(screen.getByRole("option", { name: "Gamma" }));
  expect(change.mock.calls).toEqual([["c"]]);
  expect(box.textContent).toBe("Gamma");
  expect(screen.queryByRole("listbox")).toBeNull();
});

it("works with the keyboard, without setting off the shortcuts of the page", async () => {
  const { user, change, shortcut, box } = setup();
  await user.tab();
  await user.keyboard("{ArrowDown}{ArrowDown}");
  expect(box.getAttribute("aria-activedescendant")).toBe(screen.getByRole("option", { name: "Beta" }).id);
  await user.keyboard("{Enter}");
  await user.keyboard("g{Enter}");
  expect(change.mock.calls).toEqual([["b"], ["c"]]);
  await user.keyboard(" {Home}{Escape}");
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(box.textContent).toBe("Gamma");
  expect(shortcut).not.toHaveBeenCalled();
});

it("closes without a change on a click elsewhere", async () => {
  const { user, change, box } = setup();
  await user.click(box);
  await user.click(screen.getByText("Elsewhere"));
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(change).not.toHaveBeenCalled();
});

it("stays open after a scroll that did not move it, and closes when it moves", async () => {
  const { user, box } = setup();
  await user.click(box);
  fireEvent.scroll(document);
  expect(screen.getByRole("listbox")).toBeTruthy();
  box.getBoundingClientRect = () => new DOMRect(0, -40, 100, 36);
  fireEvent.scroll(document);
  expect(screen.queryByRole("listbox")).toBeNull();
});
