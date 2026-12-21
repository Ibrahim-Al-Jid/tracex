import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

/**
 * The web image serves the SPA with nginx, and the intake page's old address is a permanent redirect from there.
 *
 * A redirect inside the bundle is not the same thing: a bookmark, a crawler or a link checker asks the host, and a
 * client-side `replace` only moves a browser that has already loaded and run the app. So the rule is asserted where it
 * lives, and the SPA's own redirect (for the dev server, which does not run this file) is asserted in the browser suite.
 */
// vitest runs from the frontend package, where the config the web image copies sits.
const conf = readFileSync(`${process.cwd()}/nginx.conf`, "utf8");

describe("the web image's permanent redirect for the old input address", () => {
  it("answers the uploader's old address with a 301 to its address under the intake page", () => {
    expect(conf).toContain("location ~ ^/projects/(?<project_id>[^/]+)/input$ {");
    expect(conf).toContain("return 301 /projects/$project_id/intake/source$is_args$args;");
  });

  it("keeps the query string, and keeps the rule ahead of the SPA fallback", () => {
    // `$is_args$args` is what carries `?github_connection=1` through: without it a callback lands without its answer.
    expect(conf).toMatch(/return 301 \/projects\/\$project_id\/intake\/source\$is_args\$args;/);
    expect(conf.indexOf("return 301")).toBeLessThan(conf.indexOf("location / { try_files"));
  });

  it("claims no other project address, so the redirect is the only rule for that path", () => {
    const rules = (conf.match(/location[^\n]*/g) ?? []).filter((rule) => rule.includes("/projects"));
    expect(rules).toEqual(["location ~ ^/projects/(?<project_id>[^/]+)/input$ {"]);
  });
});
