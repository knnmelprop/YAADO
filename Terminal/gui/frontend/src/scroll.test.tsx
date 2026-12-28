import { render } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useScrollIntoView } from "./scroll";

afterEach(() => {
  Reflect.deleteProperty(Element.prototype, "scrollIntoView");
});

it("survives leaving the page in browsers where scrolling returns a promise", () => {
  const scroll = vi.fn(() => Promise.resolve());
  Object.assign(Element.prototype, { scrollIntoView: scroll });
  function Page() {
    return <div ref={useScrollIntoView<HTMLDivElement>()} />;
  }
  const { unmount } = render(<Page />);
  expect(scroll).toHaveBeenCalledTimes(1);
  expect(unmount).not.toThrow();
});
