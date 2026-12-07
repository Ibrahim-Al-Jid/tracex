// Owner 2, B4: the theme choice is per device, so the section says so and offers the same control the menu does.
import { AppearanceToggle } from "../../features/account/AppearanceToggle";

export function AppearanceSection() {
  return (
    <section aria-labelledby="appearance-h">
      <h2 id="appearance-h" className="text-base font-semibold">Appearance</h2>
      <p className="mt-1 text-sm text-fg-muted">
        This choice is kept on this device only. System follows whatever your operating system is set to.
      </p>
      <AppearanceToggle />
    </section>
  );
}
