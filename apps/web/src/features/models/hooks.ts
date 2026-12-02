import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createConnection, listConnections, revokeConnection, rotateConnection, verifyConnection, type ConnectionBody, type RotateConnectionBody } from "../../api/client";
import { useApiClient } from "../../hooks/useApiClient";
import { useSession } from "../auth/session";

export function useConnections() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: ["account", account_id, "model-connections"], queryFn: () => listConnections(client) });
}

export function useConnectionMutations() {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: ["account", account_id, "model-connections"] });
  return {
    create: useMutation({ mutationFn: (b: ConnectionBody) => createConnection(client, b), onSuccess: refresh }),
    rotate: useMutation({
      mutationFn: ({ id, body }: { id: string; body: RotateConnectionBody }) => rotateConnection(client, id, body),
      onSuccess: refresh,
      gcTime: 0,
    }),
    verify: useMutation({ mutationFn: (id: string) => verifyConnection(client, id), onSuccess: refresh }),
    revoke: useMutation({ mutationFn: (id: string) => revokeConnection(client, id), onSuccess: refresh }),
  };
}
