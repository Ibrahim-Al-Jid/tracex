// Set the saved theme before the stylesheet paints. System falls through to CSS.
try {
  const theme = localStorage.getItem("tracex-theme");
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
} catch {
  // The system preference works when browser storage is unavailable.
}
