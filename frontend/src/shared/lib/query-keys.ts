/**
 * Query keys are built here so that the account is the first thing every key names. A switched identity must never read
 * another account's cache, and that only holds if every key is put together the same way.
 */
export const accountRoot = ["account"] as const;

export const accountKey = (account: string, ...rest: readonly string[]) => ["account", account, ...rest] as const;

/** Everything about one project, and everything about one review of it, hangs off these two scopes. */
export const projectKey = (account: string, projectId: string) => accountKey(account, "projects", projectId);

export const scanKey = (account: string, projectId: string, scanId: string) =>
  [...projectKey(account, projectId), "scans", scanId] as const;
