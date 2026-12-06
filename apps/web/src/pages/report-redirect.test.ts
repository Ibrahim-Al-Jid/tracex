import { reportRedirectTarget } from "./report-redirect";

describe("report redirect", () => {
  it("lands a saved report link on the review workspace for the same run", () => {
    expect(reportRedirectTarget("p1", "s1", "", "")).toBe("/projects/p1/reviews/s1");
  });

  it("keeps the query the link carried", () => {
    expect(reportRedirectTarget("p1", "s1", "?show=needs_review", "")).toBe("/projects/p1/reviews/s1?show=needs_review");
  });

  it("keeps the fragment the link pointed at", () => {
    expect(reportRedirectTarget("p1", "s1", "", "#coverage")).toBe("/projects/p1/reviews/s1#coverage");
  });

  it("keeps both, in the order a URL needs them", () => {
    expect(reportRedirectTarget("p1", "s1", "?show=needs_review", "#coverage")).toBe(
      "/projects/p1/reviews/s1?show=needs_review#coverage",
    );
  });
});
