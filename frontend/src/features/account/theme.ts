/**
 * Light, dark, or whatever the machine asks for. The choice is per device and kept in localStorage, because a
 * person who wants dark on the laptop at night has not asked for dark on the phone in the sun.
 */
export type Theme = "system" | "dark" | "light";

const KEY = "tracex-theme";

export function readTheme(): Theme {
  try {
    const stored = localStorage.getItem(KEY);
    return stored === "dark" || stored === "light" ? stored : "system";
  } catch {
    return "system";
  }
}

/** Writes the choice to the document, which is what the token file reads. */
export function applyTheme(theme: Theme): void {
  const root = document.documentElement;
  if (theme === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", theme);
  try {
    localStorage.setItem(KEY, theme);
  } catch {
    // A browser with storage turned off still gets the theme for this visit.
  }
}

/** Called once at startup, before the first paint the user sees. */
export function startTheme(): void {
  applyTheme(readTheme());
}
