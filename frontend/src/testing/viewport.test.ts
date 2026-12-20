import { describe, expect, it } from "vitest";
import { DEFAULT_TEST_VIEWPORT_WIDTH, setTestViewportWidth, testViewportMatches } from "./viewport";

describe("the test viewport", () => {
  it("answers as a wide reader by default", () => {
    expect(DEFAULT_TEST_VIEWPORT_WIDTH).toBe(1440);
    expect(testViewportMatches("(max-width: 1023px)")).toBe(false);
    expect(testViewportMatches("(min-width: 1440px)")).toBe(true);
  });

  it("takes a width the test chooses, through the stub as well as the helper", () => {
    setTestViewportWidth(390);
    expect(testViewportMatches("(max-width: 767px)")).toBe(true);
    expect(window.matchMedia("(max-width: 767px)").matches).toBe(true);
    expect(window.matchMedia("(min-width: 1440px)").matches).toBe(false);
  });

  it("is back to the default before the next test, because the harness resets it", () => {
    // The test above set 390px. The reset runs before each test, so this one reads the default width.
    expect(window.matchMedia("(min-width: 1440px)").matches).toBe(true);
  });

  it("answers no to a query it does not parse, such as a reduced-motion preference", () => {
    expect(testViewportMatches("(prefers-reduced-motion: reduce)")).toBe(false);
  });
});
