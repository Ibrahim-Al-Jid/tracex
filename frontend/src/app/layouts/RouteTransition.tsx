import { useEffect, useState, ViewTransition, type ReactNode } from "react";
import { useLocation } from "react-router";

/**
 * A new address is a new page, and the page should say so: 120ms, 8px, ease-out. Nothing here decides the timing - the
 * stylesheet does, so the whole app moves on one scale and reduced motion turns it off in one place.
 *
 * Where the browser has View Transitions, React names the outgoing and incoming snapshots and the browser animates
 * between them, which is the only way the page that is leaving can be seen leaving. Where it does not, the new page
 * animates as it mounts. The API is read once, at module load: it does not appear mid-session.
 */
const browserAnimatesPages = typeof document !== "undefined" && typeof document.startViewTransition === "function";

const REDUCED = "(prefers-reduced-motion: reduce)";

/** Whether the reader asked for less motion. It can change while the page is open, so it is watched, not sampled. */
function useReducedMotion(): boolean {
  const query = () => (typeof window.matchMedia === "function" ? window.matchMedia(REDUCED) : null);
  const [reduced, setReduced] = useState(() => query()?.matches ?? false);

  useEffect(() => {
    const mq = query();
    if (mq === null) return;
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  return reduced;
}

export function RouteTransition({ children }: { children: ReactNode }) {
  const { pathname } = useLocation();
  const reduced = useReducedMotion();

  // A new address is a new page, so reading starts at its top: focus the page's own heading, or the main landmark when a
  // screen has none, so a keyboard or screen-reader reader is not left where the previous page ended. A page that moved
  // focus itself keeps it, which is how the screens that open on a filter field still land there.
  useEffect(() => {
    const main = document.querySelector("main");
    if (main === null) return;
    const active = document.activeElement;
    if (active !== null && active !== document.body && main.contains(active)) return;
    const target = main.querySelector("h1") ?? main;
    if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
    target.focus();
  }, [pathname]);

  // A reader who asked for less motion gets no transition at all: a view transition the browser runs is motion too, and
  // no stylesheet can shorten the one that carries the whole page.
  if (browserAnimatesPages && !reduced) {
    return (
      <ViewTransition key={pathname} enter="tx-route-enter" exit="tx-route-exit" default="none">
        <div className="tx-route">{children}</div>
      </ViewTransition>
    );
  }
  return <div key={pathname} className="tx-route tx-route-enter">{children}</div>;
}
