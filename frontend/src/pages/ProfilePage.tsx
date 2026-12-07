import { Link } from "react-router";
import { useSession } from "../features/auth/session";
import { AppearanceToggle } from "../features/account/AppearanceToggle";
import { PageHeader } from "../components/ui/page-header";

/**
 * Your account, as this build knows it. The API serves an account id and nothing else about the person: there is no
 * endpoint for a name, an email or an avatar, so this page does not pretend to have them.
 */
export function ProfilePage() {
  const { account_id } = useSession();

  return (
    <section aria-labelledby="profile-h">
      <PageHeader
        title="Profile"
        titleId="profile-h"
        meta="The account this browser is signed in to, and how the product looks on it."
      />

      <div className="mt-5 grid gap-4 lg:grid-cols-2 lg:items-start">
        <section aria-labelledby="account-id-h" className="tx-panel">
          <h2 id="account-id-h" className="border-b border-border px-5 py-4 text-base font-semibold">Account</h2>
          <div className="px-5 py-4">
            <p className="text-xs text-fg-subtle">Account id</p>
            <p className="mt-1 font-mono text-sm text-fg">{account_id}</p>
            <p className="mt-3 text-xs text-fg-muted">
              Quote this when you report a problem. Names, email addresses and avatars are not part of the account the
              API serves yet, so they are not shown here.
            </p>
          </div>
        </section>

        <section aria-labelledby="appearance-h" className="tx-panel">
          <h2 id="appearance-h" className="border-b border-border px-5 py-4 text-base font-semibold">Appearance</h2>
          <div className="px-5 py-4">
            <p className="text-xs text-fg-muted">
              System follows this device's setting. The choice is kept on this device, not on the account.
            </p>
            <AppearanceToggle className="mt-3" />
          </div>
        </section>
      </div>

      <p className="mt-4 text-xs text-fg-subtle">
        Model connections and code sharing live in <Link className="underline hover:text-fg" to="/settings">settings</Link>.
      </p>
    </section>
  );
}
