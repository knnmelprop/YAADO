import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

// jsdom draws nothing, so the plots and the 3D view are left out of the tests.
vi.mock("../plots/Plot", () => ({ default: () => null }));
vi.mock("../scene/Viewer", () => ({ default: () => null }));

// jsdom knows <dialog> but not how to open it.
HTMLDialogElement.prototype.showModal = function showModal() {
  this.open = true;
};

afterEach(() => {
  cleanup();
  window.location.hash = "";
});
