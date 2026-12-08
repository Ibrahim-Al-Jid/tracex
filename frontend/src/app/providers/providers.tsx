import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { ApiError, type ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/useApiClient";
import { ToastProvider } from "../../shared/ui/feedback/toast";

/**
 * A 401 from any call other than the session check itself means the session ended behind an open screen (expired or
 * revoked). Asking the session guard to check again sends the user to sign-in instead of leaving a signed-in-looking
 * screen that answers every action with "Sign in required".
 */
function sessionEnded(client: () => QueryClient) {
  return (error: unknown, query?: { queryKey: readonly unknown[] }) => {
    if (!(error instanceof ApiError) || error.status !== 401) return;
    if (query?.queryKey[0] === "session") return;
    void client().invalidateQueries({ queryKey: ["session"] });
  };
}

export function createQueryClient(): QueryClient {
  const onError = sessionEnded(() => queryClient);
  const queryClient: QueryClient = new QueryClient({
    queryCache: new QueryCache({ onError }),
    mutationCache: new MutationCache({ onError: (error) => onError(error) }),
    defaultOptions: {
      // Bounded retries; auth and client errors are never retried (see modules/authentication/session.tsx).
      queries: { retry: (count, error) => count < 2 && !(error instanceof Error && "status" in error && Number((error as { status: number }).status) < 500), staleTime: 15_000 },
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
