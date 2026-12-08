import { groupEvidenceByLocation } from "./evidence-groups";

const row = (id: string, locator: Record<string, unknown>, digest = "c") => ({
  id,
  locator,
  content_digest: digest.repeat(64),
  source_kind: "tool_observation",
});

describe("evidence groups", () => {
  it("keeps one group per location, in the order the review stored them", () => {
    const groups = groupEvidenceByLocation([
      row("e1", { path: "server.js", start_line: 6 }),
      row("e2", { path: "app.js", start_line: 4 }),
      row("e3", { path: "server.js", start_line: 6 }),
    ]);

    expect(groups.map((g) => g.location)).toEqual(["server.js, line 6", "app.js, line 4"]);
    expect(groups[0]?.rows.map((r) => r.id)).toEqual(["e1", "e3"]);
    expect(groups[1]?.rows.map((r) => r.id)).toEqual(["e2"]);
  });

  it("never merges two observations at one location into one record", () => {
    const groups = groupEvidenceByLocation([
      row("e1", { path: "server.js", start_line: 6 }, "c"),
      row("e2", { path: "server.js", start_line: 6 }, "d"),
    ]);

    expect(groups).toHaveLength(1);
    expect(groups[0]?.rows).toHaveLength(2);
    // Both digests survive, so the two records stay distinguishable.
    expect(groups[0]?.rows.map((r) => r.content_digest.slice(0, 1))).toEqual(["c", "d"]);
  });

  it("is empty when the finding carries no evidence", () => {
    expect(groupEvidenceByLocation([])).toEqual([]);
  });
});
