import "@testing-library/jest-dom/vitest";

// jsdom has no top-layer dialogs. Keep their open state observable for form and focus assertions.
if (typeof HTMLDialogElement.prototype.showModal !== "function") {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
}

// jsdom answers media queries against its own 1024px window. A unit test names the reader's device instead: a wide
// screen, so a component that adapts to width is tested against a width the test states. A test that needs a narrower
// reader overrides window.matchMedia itself.
const TEST_VIEWPORT_WIDTH = 1440;

window.matchMedia = ((query: string) => {
  const max = /^\(max-width:\s*(\d+)px\)$/.exec(query);
  const min = /^\(min-width:\s*(\d+)px\)$/.exec(query);
  const matches = max ? TEST_VIEWPORT_WIDTH <= Number(max[1]) : min ? TEST_VIEWPORT_WIDTH >= Number(min[1]) : false;
  return {
    matches, media: query, onchange: null,
    addListener: () => {}, removeListener: () => {},
    addEventListener: () => {}, removeEventListener: () => {}, dispatchEvent: () => false,
  } as unknown as MediaQueryList;
}) as typeof window.matchMedia;
