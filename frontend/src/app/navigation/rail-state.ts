/**
 * How wide the rail is on this device. A reader who works on a laptop screen does not want the same rail as one on a
 * wide monitor, and the choice is theirs: it is remembered here, so the next visit opens the way they left it.
 *
 * The stored answer wins. With nothing stored the window decides, and a screen narrower than 1280px starts collapsed:
 * the rail is navigation, not content, and the content is what a narrow screen has least of.
 */
const KEY = "tracex.rail.collapsed";

export const RAIL_BREAKPOINT = 1280;

export function readRailCollapsed(): boolean {
  try {
    const stored = window.localStorage.getItem(KEY);
    if (stored === "true") return true;
    if (stored === "false") return false;
  } catch {
    // Storage can be denied outright (private modes, embedded views). The window is still a good answer.
  }
  if (typeof window.matchMedia !== "function") return false;
  return window.matchMedia(`(max-width: ${RAIL_BREAKPOINT - 1}px)`).matches;
}

export function writeRailCollapsed(collapsed: boolean): void {
  try {
    window.localStorage.setItem(KEY, String(collapsed));
  } catch {
    // Nothing to remember; the rail still works for this visit.
  }
}
