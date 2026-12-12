import { useId, useState, type FormEvent } from "react";
import type { Account } from "../api";
import { Button } from "../../../shared/ui/forms/button";
import { Input } from "../../../shared/ui/forms/input";
import { Label } from "../../../shared/ui/forms/label";
import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { useAccount, useAccountMutations } from "../hooks";
import { formatDate } from "../../../shared/utilities/date";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

function EditProfile({ account }: { account: Account }) {
  const id = useId();
  const { profile } = useAccountMutations();
  const [name, setName] = useState(account.name);
  const [username, setUsername] = useState(account.username ?? "");

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    profile.mutate({ name, username }, {
      onSuccess: (updated) => { setName(updated.name); setUsername(updated.username ?? ""); },
    });
  }

  return (
    <form className="tx-panel mt-5 max-w-xl space-y-4 p-5" onSubmit={save}>
      <div>
        <Label htmlFor={`${id}-name`}>Name</Label>
        <Input id={`${id}-name`} value={name} maxLength={100} autoComplete="name" onChange={(event) => setName(event.target.value)} />
      </div>
      <div>
        <Label htmlFor={`${id}-username`}>Username</Label>
        <Input id={`${id}-username`} value={username} required minLength={3} maxLength={32} autoComplete="username"
          autoCapitalize="none" onChange={(event) => setUsername(event.target.value)} />
        <p className="mt-1 text-xs text-fg-muted">Use this username to sign in.</p>
      </div>
      <dl className="grid gap-4 border-t border-border pt-4 text-sm sm:grid-cols-2">
        <div><dt className="text-fg-muted">Email</dt><dd className="break-all">{account.email}</dd></div>
        <div><dt className="text-fg-muted">Member since</dt><dd>{formatDate(account.created_at)}</dd></div>
      </dl>
      {profile.isError && <ErrorNotice className="text-sm" message={describeDisplayError(profile.error)} />}
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={profile.isPending}>Save profile</Button>
        {profile.isSuccess && <span role="status" className="text-sm text-ok">Profile saved.</span>}
      </div>
    </form>
  );
}

export function ProfilePage() {
  const account = useAccount();
  return (
    <section aria-labelledby="profile-h">
      <PageHeader title="Profile" titleId="profile-h" />
      {account.isPending && <p role="status">Loading profile…</p>}
      {account.isError && <ErrorNotice message={describeDisplayError(account.error)} />}
      {account.isSuccess && <EditProfile key={account.data.id} account={account.data} />}
    </section>
  );
}
