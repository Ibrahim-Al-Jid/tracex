// The width the unit suite's media queries answer as, and a way for one test to choose its own.
//
// jsdom answers a media query against its own 1024px window, so a component that adapts to width was being tested
// against a width nobody chose. The harness answers as a wide reader instead, and a test that needs another width says
// so here rather than replacing `window.matchMedia` itself: one stub, one width, and a test's intent written down.

export const DEFAULT_TEST_VIEWPORT_WIDTH = 1440;

let width = DEFAULT_TEST_VIEWPORT_WIDTH;

/** Answer width queries as a reader of this width for the rest of the test. */
export function setTestViewportWidth(next: number): void {
  width = next;
}

/** Back to the default. The harness calls this before every test, so one test's width does not reach the next. */
export function resetTestViewportWidth(): void {
  width = DEFAULT_TEST_VIEWPORT_WIDTH;
}

/** Whether `query` matches at the current width: `(max-width: Npx)` and `(min-width: Npx)`, nothing else. */
export function testViewportMatches(query: string): boolean {
  const max = /^\(max-width:\s*(\d+)px\)$/.exec(query);
  const min = /^\(min-width:\s*(\d+)px\)$/.exec(query);
  if (max) return width <= Number(max[1]);
  if (min) return width >= Number(min[1]);
  return false;
}
