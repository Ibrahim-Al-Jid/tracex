import { accountKey } from "../../shared/lib/query-keys";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createConnection, listConnectionHistory, listConnectionModels, listConnections, listModelProviders, revokeConnection, rotateConnection, verifyConnection, type ConnectionBody, type RotateConnectionBody } from "./api";
import { useApiClient } from "../../shared/api/useApiClient";
import { useSession } from "../authentication";

export function useConnections() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: accountKey(account_id, "model-connections"), queryFn: ({ signal }) => listConnections(client, signal) });
}

export function useModelCatalogue(connectionId: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: [...accountKey(account_id, "model-connections"), connectionId, "models"],
    queryFn: ({ signal }) => listConnectionModels(client, connectionId ?? "", signal),
    enabled: connectionId !== null,
    retry: false,
    staleTime: 60_000,
  });
}

/** The verification history of one connection, read only when its section is opened. */
export function useConnectionHistory(connectionId: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: [...accountKey(account_id, "model-connections"), connectionId, "history"],
    queryFn: ({ signal }) => listConnectionHistory(client, connectionId ?? "", signal),
    enabled: connectionId !== null,
    retry: false,
    staleTime: 30_000,
  });
}

/** The provider ids the deployment accepts. Nothing is offered until the list arrives, so a form cannot invent one. */
export function useModelProviders() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: [...accountKey(account_id, "model-connections"), "providers"],
    queryFn: ({ signal }) => listModelProviders(client, signal),
    // A catalogue read that fails is worth saying once, not retrying behind a form the reader is filling in.
    retry: false,
    staleTime: 5 * 60 * 1000,
  });
}

export function useConnectionMutations() {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: accountKey(account_id, "model-connections") });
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
