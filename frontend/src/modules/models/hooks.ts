import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createConnection, listConnectionModels, listConnections, listModelProviders, revokeConnection, rotateConnection, verifyConnection, type ConnectionBody, type RotateConnectionBody } from "../../shared/api/client";
import { useApiClient } from "../../shared/api/useApiClient";
import { useSession } from "../authentication/session";

export function useConnections() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: ["account", account_id, "model-connections"], queryFn: () => listConnections(client) });
}

export function useModelCatalogue(connectionId: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: ["account", account_id, "model-connections", connectionId, "models"],
    queryFn: () => listConnectionModels(client, connectionId ?? ""),
    enabled: connectionId !== null,
    retry: false,
    staleTime: 60_000,
  });
}

/** The provider ids the deployment accepts. Nothing is offered until the list arrives, so a form cannot invent one. */
export function useModelProviders() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: ["account", account_id, "model-connections", "providers"],
    queryFn: () => listModelProviders(client),
    // A catalogue read that fails is worth saying once, not retrying behind a form the reader is filling in.
    retry: false,
    staleTime: 5 * 60 * 1000,
  });
}

export function useConnectionMutations() {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: ["account", account_id, "model-connections"] });
  return {
    create: useMutation({ mutationFn: (b: ConnectionBody) => createConnection(client, b), onSuccess: refresh, gcTime: 0 }),
    rotate: useMutation({
      mutationFn: ({ id, body }: { id: string; body: RotateConnectionBody }) => rotateConnection(client, id, body),
      onSuccess: refresh,
      gcTime: 0,
    }),
    verify: useMutation({ mutationFn: (id: string) => verifyConnection(client, id), onSuccess: refresh }),
    revoke: useMutation({ mutationFn: (id: string) => revokeConnection(client, id), onSuccess: refresh }),
  };
}
