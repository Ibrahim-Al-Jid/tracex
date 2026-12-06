import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { cancelScan, createScan, getScanStatus, listScans, type ScanBody } from "../../api/client";
import { useApiClient } from "../../hooks/useApiClient";
import { readEveryPage } from "../../lib/pages";
import { useSession } from "../auth/session";

export const scanKeys = {
  list: (account: string, projectId: string) => ["account", account, "projects", projectId, "scans"] as const,
  status: (account: string, projectId: string, scanId: string) => ["account", account, "projects", projectId, "scans", scanId] as const,
};

const LIVE = new Set(["queued", "running"]);

/**
 * Every review of the project, newest first. The API pages them oldest first, so the pages are read to the end and put
 * in the order the screens read: a default review, or the latest review on the overview, is the newest one, not the
 * first one the API happens to answer with.
 */
export function useScans(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: scanKeys.list(account_id, projectId),
    queryFn: async () => {
      const items = await readEveryPage((cursor) => listScans(client, projectId, { cursor }));
      return { items: items.reverse(), next_cursor: null };
    },
  });
}

/** Polls only while the run can still change, so a finished scan stops costing requests (and reload parity is the same query). */
export function useScanStatus(projectId: string, scanId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: scanKeys.status(account_id, projectId, scanId),
    queryFn: () => getScanStatus(client, projectId, scanId),
    // Same guard as the report: a screen that has not got a review yet asks for nothing rather than for `/scans//`.
    enabled: projectId !== "" && scanId !== "",
    refetchInterval: (query) => (query.state.data && LIVE.has(query.state.data.state) ? 2000 : false),
  });
}

export function useCreateScan(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ScanBody) => createScan(client, projectId, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: scanKeys.list(account_id, projectId) }),
  });
}

export function useCancelScan(projectId: string, scanId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => cancelScan(client, projectId, scanId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: scanKeys.status(account_id, projectId, scanId) });
      void qc.invalidateQueries({ queryKey: scanKeys.list(account_id, projectId) });
    },
  });
}
