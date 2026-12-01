import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import type { ApiClient } from "../api/client";
import { ApiClientContext } from "../hooks/useApiClient";

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      // Bounded retries; auth and client errors are never retried (see features/auth/session.tsx).
      queries: { retry: (count, error) => count < 2 && !(error instanceof Error && "status" in error && Number((error as { status: number }).status) < 500), staleTime: 15_000 },
    },
  });
}

export function AppProviders({ client, queryClient, children }: { client: ApiClient; queryClient: QueryClient; children: ReactNode }) {
  return (
    <ApiClientContext.Provider value={client}>
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    </ApiClientContext.Provider>
  );
}
