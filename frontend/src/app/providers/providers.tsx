import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { ApiError } from "../../shared/api/errors";
import { type ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/useApiClient";
import { clearAccountData, sessionKey } from "../../modules/authentication/session-cache";
import { ToastProvider } from "../../shared/ui/feedback/toast";

/**
 * A 401 from any call other than the session check itself means the session ended behind an open screen (expired or
 * revoked). Asking the session guard to check again sends the user to sign-in instead of leaving a signed-in-looking
 * screen that answers every action with "Sign in required".
 */
function sessionEnded(client: () => QueryClient) {
  return (error: unknown, query?: { queryKey: readonly unknown[] }) => {
    if (!(error instanceof ApiError) || error.status !== 401) return;
    if (query?.queryKey[0] === sessionKey[0]) {
      clearAccountData(client());
      return;
    }
    void client().invalidateQueries({ queryKey: sessionKey }, { cancelRefetch: false });
  };
}

export function createQueryClient(): QueryClient {
  const onError = sessionEnded(() => queryClient);
  let lastAccount: string | undefined;
  const queryClient: QueryClient = new QueryClient({
    queryCache: new QueryCache({
      onError,
      onSuccess: (session, query) => {
        if (query.queryKey[0] !== sessionKey[0] || !session || typeof session !== "object"
          || !("account_id" in session) || typeof session.account_id !== "string") return;
        if (lastAccount !== undefined && lastAccount !== session.account_id) clearAccountData(queryClient);
        lastAccount = session.account_id;
      },
    }),
    mutationCache: new MutationCache({ onError: (error) => onError(error) }),
    defaultOptions: {
      // Bounded retries; auth and client errors are never retried (see modules/authentication/session.tsx).
      queries: {
        retry: (count, error) => count < 2 && !(error instanceof Error && error.name === "AbortError")
          && !(error instanceof ApiError && error.status < 500),
        staleTime: 15_000,
      },
    },
  });
  return queryClient;
}

export function AppProviders({ client, queryClient, children }: { client: ApiClient; queryClient: QueryClient; children: ReactNode }) {
  return (
    <ApiClientContext.Provider value={client}>
      <QueryClientProvider client={queryClient}>
        <ToastProvider>{children}</ToastProvider>
      </QueryClientProvider>
    </ApiClientContext.Provider>
  );
}
