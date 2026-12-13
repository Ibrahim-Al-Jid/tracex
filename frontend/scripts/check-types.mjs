/**
 * Fail when the generated types do not match the committed contract.
 *
 * This was a shell one-liner that wrote to a fixed `/tmp/schema.check.d.ts`. That path is the defect: `/tmp` is not a
 * path every machine has in the same place, `diff` is not a program every machine has, and on Windows the whole command
 * is a syntax error - so the check that guards the contract was the one check a Windows contributor could not run. It
 * is a Node script now, using the same generator the committed file comes from and a temporary directory the platform
 * names, so it runs anywhere the rest of the frontend toolchain runs.
 */
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import openapiTS, { astToString, COMMENT_HEADER } from "openapi-typescript";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..");
const contract = join(root, "..", "contracts", "openapi", "tracex.openapi.json");
const committedPath = join(root, "src", "generated", "schema.d.ts");

// The CLI writes the banner before the types; without it every run would report a difference at line 1.
const generated = COMMENT_HEADER + astToString(await openapiTS(new URL(`file://${contract}`)));

// The committed file is read after the generator runs, so a failure to generate is not reported as a stale file.
const committed = readFileSync(committedPath, "utf8");
const scratch = mkdtempSync(join(tmpdir(), "tracex-types-"));
const scratchPath = join(scratch, "schema.generated.d.ts");
writeFileSync(scratchPath, generated);

if (generated !== committed) {
  const generatedLines = generated.split("\n");
  const committedLines = committed.split("\n");
  const first = generatedLines.findIndex((line, index) => line !== committedLines[index]);
  const where =
    first === -1
      ? `the committed file has ${committedLines.length - generatedLines.length} line(s) the contract does not generate; the first is line ${generatedLines.length + 1}`
      : `first difference at line ${first + 1}`;
  console.error(
    `src/generated/schema.d.ts does not match ${contract}: ${where}\n` +
      (first === -1
        ? `  committed: ${committedLines[generatedLines.length]}\n`
        : `  generated: ${generatedLines[first]}\n  committed: ${committedLines[first]}\n`) +
      `The generated file is at ${scratchPath}; run \`npm run gen:types\` and commit the result.`,
  );
  process.exit(1);
}

rmSync(scratch, { recursive: true, force: true });
console.log(`src/generated/schema.d.ts matches ${contract}`);
