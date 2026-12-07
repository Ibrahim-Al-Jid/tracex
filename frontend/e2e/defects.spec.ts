import { expect, test, type Locator, type Page } from "@playwright/test";

/**
 * Three defects the pixel baselines caught, or could not catch, written as assertions on what the browser computed.
 * A baseline comparison sees a whole page and has a tolerance; these see one element and have none, so a failure says
 * which defect came back. Each test is named for the defect.
 */
const json = (status: number, body: unknown) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const connection = { id: "c1c1c1c1-0000", provider: "openrouter", status: "ready", created_at: "2026-12-01T09:14:00Z" };

async function answered(page: Page) {
  await page.route("**/v1/**", (r) => r.fulfill(json(200, { items: [], next_cursor: null })));
  await page.route("**/v1/session", (r) => r.fulfill(json(200, { account_id: "acc-1", csrf_token: "csrf" })));
  await page.route("**/v1/projects", (r) => r.fulfill(json(200, { items: [project], next_cursor: null })));
  await page.route("**/v1/projects/p1", (r) => r.fulfill(json(200, project)));
  await page.route("**/v1/model-connections", (r) => r.fulfill(json(200, { items: [connection] })));
  await page.route("**/v1/model-connections/providers", (r) => r.fulfill(json(200, { items: ["openrouter"] })));
  await page.route("**/v1/account/code-sharing", (r) => r.fulfill(json(200, { share_code_with_models: false })));
}

type Style = { color: string; background: string; opacity: string; borderBottomWidth: string; borderBottomColor: string };

/** What the page actually painted for one element, with every colour resolved to red, green, blue and alpha. */
async function painted(target: Locator) {
  return target.evaluate((el) => {
    const ctx = document.createElement("canvas").getContext("2d")!;
    const rgba = (css: string) => {
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillStyle = "#000";
      ctx.fillStyle = css;
      ctx.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = ctx.getImageData(0, 0, 1, 1).data;
      return [r, g, b, a / 255] as const;
    };
    const s = getComputedStyle(el);
    return {
      color: rgba(s.color),
      background: rgba(s.backgroundColor),
      opacity: s.opacity,
      borderBottomWidth: s.borderBottomWidth,
      borderBottomColor: rgba(s.borderBottomColor),
    };
  });
}

function contrast(a: readonly number[], b: readonly number[]) {
  const lum = ([r, g, bl]: readonly number[]) => {
    const f = (v: number) => { const c = v / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
    return 0.2126 * f(r!) + 0.7152 * f(g!) + 0.0722 * f(bl!);
  };
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
}

for (const theme of ["light", "dark"] as const) {
  test.describe(`${theme} theme`, () => {
    test.use({ viewport: { width: 1366, height: 900 }, colorScheme: theme });

    test("outline button keeps its own label colour, not the primary button's", async ({ page }) => {
      await answered(page);
      // One outline button and one outline link: the link is the one that inherits a colour from its parent. Renaming is
      // the project's own setting, so the button is on the settings screen and the link is in the workspace's header.
      await page.goto("/projects/p1/settings");
      const button = page.getByRole("button", { name: "Rename" });
      await expect(button).toBeVisible();
      const onButton = await painted(button);
      expect(onButton.background[3], "the control has a surface behind its label").toBeGreaterThan(0);
      expect(contrast(onButton.color, onButton.background), "outline label against its own surface").toBeGreaterThanOrEqual(4.5);

      await page.goto("/projects/p1/overview");
      const link = page.getByRole("link", { name: "Import from GitHub" });
      await expect(link).toBeVisible();
      const onLink = await painted(link);
      expect(onLink.background[3], "the control has a surface behind its label").toBeGreaterThan(0);
      expect(contrast(onLink.color, onLink.background), "outline label against its own surface").toBeGreaterThanOrEqual(4.5);
    });

    test("a disabled button's label stays readable and is not just the enabled one faded", async ({ page }) => {
      await answered(page);
      await page.goto("/projects/p1/overview");
      const disabled = page.getByRole("button", { name: "Upload archive" });
      await expect(disabled).toBeDisabled();
      const p = await painted(disabled);
      expect(p.opacity, "disabled does not halve the opacity of the enabled colours").toBe("1");
      expect(contrast(p.color, p.background), "disabled label against its fill").toBeGreaterThanOrEqual(4.5);
    });

    test("the active project tab shows exactly one indicator", async ({ page }) => {
      await answered(page);
      await page.goto("/projects/p1/overview");
      const tabs = page.getByRole("navigation", { name: "Project sections" }).getByRole("link");
      await expect(tabs.first()).toBeVisible();
      const current = page.getByRole("navigation", { name: "Project sections" }).locator('a[aria-current="page"]');
      await expect(current).toHaveCount(1);
      const p = await painted(current);
      const pill = p.background[3] > 0 ? 1 : 0;
      const underline = parseFloat(p.borderBottomWidth) > 0 && p.borderBottomColor[3] > 0 ? 1 : 0;
      expect(pill + underline, `indicators on the active tab (pill ${pill}, underline ${underline})`).toBe(1);
    });
  });
}
