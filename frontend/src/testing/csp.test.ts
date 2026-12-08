import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";

/**
 * The theme script is inline so the saved theme is on the document before the first paint, and the CSP allows exactly
 * that script by its digest rather than by opening the policy up. That makes index.html and nginx.conf one fact in two
 * files: an edit to the script without the header that matches it means the browser blocks the script and a reader who
 * chose dark gets the light theme. This fails the suite instead.
 */
it("allows the inline theme script by its digest", () => {
  const root = process.cwd();
  const html = readFileSync(join(root, "index.html"), "utf8");
  const inline = html.match(/<script>([\s\S]*?)<\/script>/);
  expect(inline, "index.html carries one inline script").not.toBeNull();

  const body = inline?.[1] ?? "";
  expect(body.length).toBeGreaterThan(0);
  const digest = createHash("sha256").update(body, "utf8").digest("base64");
  const headers = readFileSync(join(root, "nginx.conf"), "utf8");
  expect(headers).toContain(`'sha256-${digest}'`);
});
