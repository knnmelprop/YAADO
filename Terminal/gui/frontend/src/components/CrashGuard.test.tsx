import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { CrashGuard } from "./CrashGuard";

function Page({ broken }: { broken: boolean }) {
  if (broken) throw new Error("folder is undefined");
  return <p>Results</p>;
}

it("explains an error instead of leaving an empty page, and recovers on the next page", () => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  const { rerender } = render(<CrashGuard resetOn="run_1"><Page broken /></CrashGuard>);
  expect(screen.getByRole("alert").textContent).toContain("folder is undefined");
  expect(screen.getByRole("button", { name: "Reload the page" })).toBeTruthy();
  rerender(<CrashGuard resetOn="run_2"><Page broken={false} /></CrashGuard>);
  expect(screen.getByText("Results")).toBeTruthy();
});
