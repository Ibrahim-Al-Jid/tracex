import { describe, expect, it } from "vitest";
import type { RouteObject } from "react-router";
import { AppLayout } from "../layouts/AppLayout";
import { loaders, loadWorkspace, routes } from "./router";
import { testPages, testRoutes } from "./router.eager";
import type { PageName } from "./routes";

/**
 * Two ways to build one tree: the shipped router loads each page as its own chunk, the unit tests build the same tree
 * with the pages already loaded. This is the guard that keeps them the same tree, so a route cannot be added to one and
 * forgotten in the other, and a page cannot be split from a different component than the one the tests read.
 */

type Shape = { path: string; kind: string; children?: Shape[] };

/** What a route renders, reduced to something comparable across both builds. */
function kindOf(route: RouteObject): string {
  if (route.lazy === loadWorkspace) return AppLayout.name;
  if (route.element === undefined) return "layout";
  const element = route.element as { type?: unknown };
  if (typeof element.type === "function") return (element.type as { name?: string }).name ?? "anonymous";
  if (element.type === undefined) return "element";
  return String((element.type as { $$typeof?: unknown }).$$typeof ?? "element");
}

function shapeOf(tree: RouteObject[]): Shape[] {
  return tree.map((r) => ({
    path: r.path ?? "(index)",
    kind: kindOf(r),
    ...(r.children ? { children: shapeOf(r.children) } : {}),
  }));
}

const pathsOf = (nodes: Shape[]): unknown[] =>
  nodes.map((n) => ({ path: n.path, ...(n.children ? { children: pathsOf(n.children) } : {}) }));

describe("the two route trees", () => {
  it("expose the same paths in the same order", () => {
    expect(pathsOf(shapeOf(testRoutes))).toEqual(pathsOf(shapeOf(routes)));
  });

  it("render the same kind of thing at each path", () => {
    expect(shapeOf(testRoutes)).toEqual(shapeOf(routes));
  });

  it("load the same component the tests render, for every page", async () => {
    expect((await loadWorkspace()).Component).toBe(AppLayout);
    const names = Object.keys(loaders) as PageName[];
    expect(names.sort()).toEqual(Object.keys(testPages).sort());
    for (const name of names) {
      const loaded = await loaders[name]();
      expect(loaded.default, `${name} loads a different component than the tests render`).toBe(testPages[name]);
    }
  });
});
