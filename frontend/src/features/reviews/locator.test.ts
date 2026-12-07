import { locatorText } from "./locator";

describe("locatorText", () => {
  it("reads a file and its lines the way a person would say them", () => {
    expect(locatorText({ path: "src/server.js", start_line: 9, end_line: 14 })).toBe("src/server.js, lines 9-14");
    expect(locatorText({ path: "src/server.js", start_line: 9, end_line: 9 })).toBe("src/server.js, line 9");
    expect(locatorText({ path: "src/server.js", start_line: 9 })).toBe("src/server.js, line 9");
  });

  it("reads a path without lines as the path", () => {
    expect(locatorText({ path: "package.json" })).toBe("package.json");
  });

  it("keeps keys this build does not know instead of dropping them", () => {
    expect(locatorText({ path: "package.json", package: "lodash" })).toBe("package.json (package: lodash)");
    expect(locatorText({ path: "src/server.js", start_line: 9, end_line: 14, column: 3 })).toBe(
      "src/server.js, lines 9-14 (column: 3)",
    );
    // A locator with no path at all keeps every key, as the record wrote it.
    expect(locatorText({ package: "lodash", version: "4.17.20" })).toBe("package: lodash, version: 4.17.20");
  });
});
