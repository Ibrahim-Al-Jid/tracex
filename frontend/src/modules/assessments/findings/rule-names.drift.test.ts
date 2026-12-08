import { execFileSync } from "node:child_process";

it("matches the generated catalogue to the authoritative registry", () => {
  expect(() => execFileSync(process.execPath, ["scripts/generate-security-catalog.mjs", "--check"])).not.toThrow();
});
