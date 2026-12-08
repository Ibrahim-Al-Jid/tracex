import type { QueryClient } from "@tanstack/react-query";

export const sessionKey = ["session"] as const;

export function clearAccountData(queryClient: QueryClient): void {
  const accounts = { queryKey: ["account"] };
  void queryClient.cancelQueries(accounts, { silent: true });
  queryClient.removeQueries(accounts);
  queryClient.getMutationCache().clear();
}
