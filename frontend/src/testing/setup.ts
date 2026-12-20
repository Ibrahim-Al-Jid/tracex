import { beforeEach } from "vitest";
import "@testing-library/jest-dom/vitest";
import { resetTestViewportWidth, testViewportMatches } from "./viewport";

// jsdom has no top-layer dialogs. Keep their open state observable for form and focus assertions.
if (typeof HTMLDialogElement.prototype.showModal !== "function") {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
}

// jsdom answers media queries against its own 1024px window. A unit test names the reader's device instead: a wide
// screen by default, so a component that adapts to width is tested against a width the test states. A test that needs
// another width calls `setTestViewportWidth` from `testing/viewport` rather than replacing this stub, and the width goes
// back to the default before every test so one test's choice does not reach the next.
beforeEach(resetTestViewportWidth);

window.matchMedia = ((query: string) => {
  const matches = testViewportMatches(query);
  return {
    matches, media: query, onchange: null,
    addListener: () => {}, removeListener: () => {},
    addEventListener: () => {}, removeEventListener: () => {}, dispatchEvent: () => false,
  } as unknown as MediaQueryList;
}) as typeof window.matchMedia;
