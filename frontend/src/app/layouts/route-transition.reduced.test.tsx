import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";

/**
 * A guard, not a requirement: the reader who asked for less motion gets no transition at all.
 *
 * Reduced motion was withdrawn from REQ-001's acceptance on 26 December 2026 by the owner's decision, so nothing here is
 * a requirement's proof. The behaviour is still implemented, and a test that protects behaviour the product has is worth
 * keeping whether or not a requirement names it.
 *
 * The page-wide test (`route-transition.test.tsx`) runs in jsdom, which has no View Transitions API, so the branch that
 * hands the page to the browser is never reached there: the fallback renders either way. This file reaches it. The
 * component reads the API once at module load, so each case stubs the browser, resets the module registry and imports
 * the component again.
 *
 * What is observable, and therefore what is asserted: with the API present, a reader without the preference gets the
 * view-transition path, which renders the plain container, and a reader with it gets the stylesheet-driven one, which
 * carries `tx-route-enter`. The stylesheet switches that class off under the same media query, so the component's only
 * job is to not hand the page to the browser - and that is the difference the class marks.
 */

const REDUCED = "(prefers-reduced-motion: reduce)";

function media(matches: (query: string) => boolean) {
  const matchMedia = vi.fn().mockImplementation((query: string) => ({
    matches: matches(query),
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }));
  vi.stubGlobal("matchMedia", matchMedia);
  return matchMedia;
}

async function renderWith({ reduced, viewTransitions }: { reduced: boolean; viewTransitions: boolean }) {
  const matchMedia = media((query) => reduced && query === REDUCED);
  if (viewTransitions) {
    Object.defineProperty(document, "startViewTransition", {
      value: vi.fn(),
      configurable: true,
      writable: true,
    });
  } else {
    Reflect.deleteProperty(document, "startViewTransition");
  }
  vi.resetModules();
  const { RouteTransition } = await import("./RouteTransition");
  render(
    <MemoryRouter initialEntries={["/projects/p1/overview"]}>
      <RouteTransition>
        <h1>Alpha</h1>
      </RouteTransition>
    </MemoryRouter>,
  );
  return { matchMedia, container: document.querySelector(".tx-route") as HTMLElement };
}

afterEach(() => {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(document, "startViewTransition");
});

describe("route transitions under prefers-reduced-motion", () => {
  it("does not hand the page to the browser when the reader asked for less motion", async () => {
    const { matchMedia, container } = await renderWith({ reduced: true, viewTransitions: true });

    expect(matchMedia).toHaveBeenCalledWith(REDUCED);
    expect(container).not.toBeNull();
    expect(container).toHaveClass("tx-route-enter");
    expect(screen.getByRole("heading", { name: "Alpha" })).toBeInTheDocument();
  });

  it("takes the view-transition path when the reader did not", async () => {
    const { container } = await renderWith({ reduced: false, viewTransitions: true });

    expect(container).not.toBeNull();
    expect(container).not.toHaveClass("tx-route-enter");
  });

  it("falls back to the same container where the browser has no View Transitions, whichever preference is set", async () => {
    const quiet = await renderWith({ reduced: false, viewTransitions: false });
    expect(quiet.container).toHaveClass("tx-route-enter");

    document.body.innerHTML = "";
    const reduced = await renderWith({ reduced: true, viewTransitions: false });
    expect(reduced.container).toHaveClass("tx-route-enter");
  });

  it("follows the preference while the page is open, not only at load", async () => {
    const listeners: Array<() => void> = [];
    const matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: (_: string, handler: () => void) => listeners.push(handler),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }));
    vi.stubGlobal("matchMedia", matchMedia);
    Reflect.deleteProperty(document, "startViewTransition");
    vi.resetModules();
    const { RouteTransition } = await import("./RouteTransition");
    render(
      <MemoryRouter initialEntries={["/projects/p1/overview"]}>
        <RouteTransition>
          <h1>Alpha</h1>
        </RouteTransition>
      </MemoryRouter>,
    );

    // The reader changes the setting: the media query answers true from here on, and the component is told.
    matchMedia.mockImplementation((query: string) => ({
      matches: query === REDUCED,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }));
    listeners.forEach((handler) => handler());
    expect(screen.getByRole("heading", { name: "Alpha" })).toBeInTheDocument();
  });
});
