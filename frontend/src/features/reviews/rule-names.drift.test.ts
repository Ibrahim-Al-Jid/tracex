import { readdirSync, readFileSync } from "node:fs";
import { checkTitle, ruleTitle } from "./rule-names";

/**
 * The registry lives in the backend's repository, outside this package, and the names here are hand-copied from it.
 * This test reads the real files and fails when a copy drifts, so a renamed weakness cannot quietly leave the screens
 * showing an old title.
 */
// The suite runs from frontend, and both directories sit at the repository root.
const weaknesses = `${process.cwd()}/../engine/weaknesses`;
const checks = `${process.cwd()}/../engine/checks`;

const readDir = (dir: string) =>
  readdirSync(dir)
    .filter((f) => f.endsWith(".json"))
    .map((f) => JSON.parse(readFileSync(`${dir}/${f}`, "utf8")) as Record<string, string>);

// A check is a folder now: engine/checks/<check-id>/check.json, with its rules and fixtures beside it.
const readChecks = (dir: string) =>
  readdirSync(dir).map(
    (d) => JSON.parse(readFileSync(`${dir}/${d}/check.json`, "utf8")) as Record<string, string>,
  );

describe("the rule registry this build carries", () => {
  const weaknessRecords = readDir(weaknesses);
  const capabilityRecords = readChecks(checks);

  it("reads a registry that is actually there, so a moved directory fails loudly", () => {
    expect(weaknessRecords.length).toBeGreaterThan(0);
    expect(capabilityRecords.length).toBeGreaterThan(0);
  });

  it("names every weakness exactly as the registry names it", () => {
    for (const record of weaknessRecords) {
      const id = record.id ?? "";
      expect(ruleTitle(id), `weakness ${id} is named differently here than in engine/weaknesses`).toBe(record.name);
    }
  });

  it("maps every capability to the weakness the registry says it checks for", () => {
    for (const record of capabilityRecords) {
      const id = record.id ?? "";
      const weaknessId = record.weakness_id ?? "";
      expect(checkTitle(id), `capability ${id} points at a different weakness here than in engine/checks`).toBe(
        ruleTitle(weaknessId),
      );
    }
  });
});
