import { projectKey } from "../../../shared/lib/query-keys";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useApiClient } from "../../../shared/api/useApiClient";
import { useSession } from "../../authentication";
import { importObservations, listObservations, type ObservationBody } from "./api";

export function observationKeys(account: string, projectId: string, assetId: string) {
  return [...projectKey(account, projectId), "observations", assetId] as const;
}

/** The page for one asset. Disabled without an asset, because the route is per asset and there is nothing to ask for. */
export function useObservations(projectId: string, assetId: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: observationKeys(account_id, projectId, assetId ?? ""),
    queryFn: ({ signal }) => listObservations(client, projectId, assetId ?? "", null, signal),
    enabled: assetId !== null && assetId !== "",
  });
}

/** The import re-reads the list afterwards: what the server stored is the record, not what the screen sent. */
export function useImportObservations(projectId: string, assetId: string | null) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (records: ObservationBody[]) => importObservations(client, projectId, assetId ?? "", records),
    onSuccess: () => qc.invalidateQueries({ queryKey: observationKeys(account_id, projectId, assetId ?? "") }),
  });
}
