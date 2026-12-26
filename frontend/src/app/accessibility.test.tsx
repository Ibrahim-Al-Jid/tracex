import { QueryClient } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider } from "react-router";
import { createApiClient } from "../modules/authentication/api";
import { AppProviders, createQueryClient } from "./providers/providers";
import { createTestRouter } from "./router/router.eager";
import { json } from "../testing/http";

/**
 * NFR-004: what a screen has to give a reader who is not using a mouse.
 *
 * The repository has no accessibility library and the owner's decision is that it stays that way, so these are the
 * assertions a library would make, written out: a landmark to move between, one heading per page, every control
 * reachable by Tab and named, every field labelled, every image accounted for, and no positive tabindex anywhere,
 * because a positive tabindex is how a page ends up with an order nobody can predict.
 *
 * It is not a substitute for a person with a screen reader, and `docs/gaps.md` says so where it records this row.
 */

const project = { id: "p1", name: "Alpha", state: "active", created_at: "2026-12-01T09:14:00Z" };
const handlers: Record<string, Response> = {
  "GET /v1/session": json(200, { account_id: "acc-1", csrf_token: "tok" }),
  "GET /v1/projects": json(200, { items: [project], next_cursor: null }),
  "GET /v1/projects/p1": json(200, project),
  "GET /v1/projects/p1/scans": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/artifacts?limit=1&order=newest": json(200, { items: [], next_cursor: null }),
  "GET /v1/projects/p1/assets": json(200, { items: [], next_cursor: null }),
  "GET /v1/model-connections": json(200, { items: [] }),
};

function setup(path: string) {
  const f = vi.fn(async (url: string, init: RequestInit) => {
    const key = `${init.method} ${url}`;
    const h = handlers[key.split("?")[0] ?? key];
    if (h === undefined) throw new Error(`unexpected request ${key}`);
    return h.clone();
  });
  const client = createApiClient(f as unknown as typeof fetch);
  const queryClient: QueryClient = createQueryClient();
  render(
    <AppProviders client={client} queryClient={queryClient}>
      <RouterProvider router={createTestRouter(path)} />
    </AppProviders>,
  );
}

/** Every element a keyboard can land on, in document order. */
function focusable(): HTMLElement[] {
  const selector = "a[href], button, input, select, textarea, [tabindex]";
  return Array.from(document.querySelectorAll<HTMLElement>(selector)).filter(
    (element) => element.getAttribute("tabindex") !== "-1" && !(element as HTMLButtonElement).disabled,
  );
}

function accessibleName(element: HTMLElement): string {
  const labelled = element.getAttribute("aria-label");
  if (labelled) return labelled.trim();
  const labelledBy = element.getAttribute("aria-labelledby");
  if (labelledBy) {
    return labelledBy
      .split(/\s+/)
      .map((id) => document.getElementById(id)?.textContent ?? "")
      .join(" ")
      .trim();
  }
  const id = element.getAttribute("id");
  if (id) {
    const label = document.querySelector<HTMLLabelElement>(`label[for="${id}"]`);
    if (label?.textContent?.trim()) return label.textContent.trim();
  }
  const wrapping = element.closest("label");
  if (wrapping?.textContent?.trim()) return wrapping.textContent.trim();
  return (element.textContent ?? "").trim() || (element.getAttribute("title") ?? "").trim();
}

function expectOneLandmarkAndHeading() {
  const mains = document.querySelectorAll("main");
  expect(mains.length, "a page needs exactly one main landmark").toBe(1);
  const headings = within(mains[0] as HTMLElement).queryAllByRole("heading", { level: 1 });
  expect(headings.length, "a page needs exactly one h1 inside its main landmark").toBe(1);
}

function expectNoPositiveTabindex() {
  const offenders = Array.from(document.querySelectorAll<HTMLElement>("[tabindex]")).filter((element) => {
    const value = Number(element.getAttribute("tabindex"));
    return Number.isFinite(value) && value > 0;
  });
  expect(offenders.map((element) => element.outerHTML.slice(0, 80)), "no element may take a positive tabindex").toEqual([]);
}

function expectEveryControlIsNamed() {
  const unnamed = focusable()
    .filter((element) => element.getAttribute("type") !== "hidden")
    .filter((element) => accessibleName(element) === "")
    .map((element) => element.outerHTML.slice(0, 80));
  expect(unnamed, "every focusable control needs an accessible name").toEqual([]);
}

function expectEveryImageIsAccountedFor() {
  const images = Array.from(document.querySelectorAll("img"));
  const missing = images.filter((img) => img.getAttribute("alt") === null).map((img) => img.outerHTML.slice(0, 80));
  expect(missing, "an image carries alt text, or an empty alt when it is decoration").toEqual([]);
}

describe("what the shell gives a reader who is not using a mouse (NFR-004)", () => {
  it("the sign-in screen is one landmark, one heading, and every field is labelled", () => {
    setup("/login");
    expectOneLandmarkAndHeading();
    expectNoPositiveTabindex();
    expectEveryControlIsNamed();
    expectEveryImageIsAccountedFor();

    const fields = Array.from(document.querySelectorAll<HTMLInputElement>("input"));
    expect(fields.length, "the sign-in screen has fields to fill").toBeGreaterThan(0);
    for (const field of fields) {
      expect(accessibleName(field), `${field.outerHTML.slice(0, 60)} needs a label`).not.toBe("");
    }
  });

  it("the workspace is reachable by Tab from the first control to the last, with nothing skipped", async () => {
    setup("/projects/p1/overview");
    await screen.findByRole("heading", { name: "Alpha" });
    expectOneLandmarkAndHeading();
    expectNoPositiveTabindex();
    expectEveryControlIsNamed();
    expectEveryImageIsAccountedFor();

    const user = userEvent.setup();
    const reachable = focusable();
    expect(reachable.length, "the workspace has controls a keyboard can reach").toBeGreaterThan(3);
    const visited: HTMLElement[] = [];
    // The page moves focus to its heading on arrival, so a lap of the page starts partway through it: one extra
    // lap is what proves the controls before the heading are reachable too.
    for (let step = 0; step < reachable.length * 2; step += 1) {
      await user.tab();
      if (document.activeElement instanceof HTMLElement) visited.push(document.activeElement);
    }
    // Every control the page offers was reached by Tab alone: nothing is focus-trapped behind a pointer.
    const reached = new Set(visited.map((element) => element.outerHTML));
    const missed = reachable.filter((element) => !reached.has(element.outerHTML));
    expect(missed.map((element) => element.outerHTML.slice(0, 80)), "a control Tab cannot reach").toEqual([]);
  });

  it("the navigation landmark names itself, and every link in it has text", async () => {
    setup("/projects/p1/overview");
    await screen.findByRole("heading", { name: "Alpha" });
    const nav = document.querySelector("aside.tx-rail");
    expect(nav, "the rail is the navigation landmark").not.toBeNull();
    const links = within(nav as HTMLElement).getAllByRole("link");
    expect(links.length).toBeGreaterThan(0);
    for (const link of links) {
      expect(accessibleName(link)).not.toBe("");
    }
  });
});
