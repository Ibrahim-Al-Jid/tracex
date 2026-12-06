import { readdirSync, readFileSync } from "node:fs";
import { checkTitle, ruleTitle } from "./rule-names";

/**
 * The registry lives in the backend's repository, outside this package, and the names here are hand-copied from it.
 * This test reads the real files and fails when a copy drifts, so a renamed weakness cannot quietly leave the screens
 * showing an old title.
 */
// The suite runs from apps/web, and both directories sit at the repository root.
const weaknesses = `${process.cwd()}/../../knowledge/weaknesses`;
const capabilities = `${process.cwd()}/../../capabilities`;

const readDir = (dir: string) =>
  readdirSync(dir)
    .filter((f) => f.endsWith(".json"))
    .map((f) => JSON.parse(readFileSync(`${dir}/${f}`, "utf8")) as Record<string, string>);

describe("the rule registry this build carries", () => {
  const weaknessRecords = readDir(weaknesses);
  const capabilityRecords = readDir(capabilities);

  it("reads a registry that is actually there, so a moved directory fails loudly", () => {
    expect(weaknessRecords.length).toBeGreaterThan(0);
    expect(capabilityRecords.length).toBeGreaterThan(0);
  });

  it("names every weakness exactly as the registry names it", () => {
    for (const record of weaknessRecords) {
      const id = record.id ?? "";
      expect(ruleTitle(id), `weakness ${id} is named differently here than in knowledge/weaknesses`).toBe(record.name);
    }
  });

  it("maps every capability to the weakness the registry says it checks for", () => {
    for (const record of capabilityRecords) {
      const id = record.id ?? "";
      const weaknessId = record.weakness_id ?? "";
      expect(checkTitle(id), `capability ${id} points at a different weakness here than in capabilities/`).toBe(
        ruleTitle(weaknessId),
      );
    }
  });
});
