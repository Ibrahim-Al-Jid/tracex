import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { cancelScan, createScan, getScanStatus, getToolOutput, listScans, listToolRuns, type ScanBody, type ScanList } from "./api";
import { newIdempotencyKey } from "../../../shared/api/client";
import { useApiClient } from "../../../shared/api/useApiClient";
import { readUpTo } from "../../../shared/api/pagination";
import { useSession } from "../../authentication";
import { projectKey, scanKey } from "../../../shared/lib/query-keys";

const scanKeys = {
  list: (account: string, projectId: string) => [...projectKey(account, projectId), "scans"] as const,
  status: (account: string, projectId: string, scanId: string) => scanKey(account, projectId, scanId),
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
    enabled: projectId !== "",
    queryFn: async ({ signal }) => {
      // Newest first, from a bounded read: a project with a thousand reviews should not cost a thousand requests to
      // open its history, and the page says when it stopped early.
      const { items, truncated } = await readUpTo((cursor) => listScans(client, projectId, { cursor }, signal));
      return { items: items.reverse(), next_cursor: null, truncated };
    },
  });
}

/** Polls only while the run can still change, so a finished scan stops costing requests (and reload parity is the same query). */
export function useScanStatus(projectId: string, scanId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: scanKeys.status(account_id, projectId, scanId),
    queryFn: ({ signal }) => getScanStatus(client, projectId, scanId, signal),
    // Same guard as the report: a screen that has not got a review yet asks for nothing rather than for `/scans//`.
    enabled: projectId !== "" && scanId !== "",
    refetchInterval: (query) => (query.state.data && LIVE.has(query.state.data.state) ? 2000 : false),
  });
  const scan = status.data;

  useEffect(() => {
    if (!scan || LIVE.has(scan.state)) return;
    // Results and evidence often open before the scan list's cache expires.
    const key = scanKeys.list(account_id, projectId);
    const list = qc.getQueryData<ScanList>(key);
    if (!list?.items.some((item) => item.scan_id === scan.scan_id && LIVE.has(item.state))) return;
    qc.setQueryData<ScanList>(key, {
      ...list,
      items: list.items.map((item) => item.scan_id === scan.scan_id
        ? { ...item, state: scan.state, ended_at: scan.ended_at, message: scan.message }
        : item),
    });
  }, [account_id, projectId, qc, scan]);

  return status;
}

export function useCreateScan(projectId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  // The key belongs to the intent: a submit that failed may be sent again, and the API can then answer with the scan it
  // already started instead of starting a second one. A submit that succeeded starts a new intent.
  const key = useRef(newIdempotencyKey());
  return useMutation({
    mutationFn: (body: ScanBody) => createScan(client, projectId, body, key.current),
    onSuccess: () => {
      key.current = newIdempotencyKey();
      return qc.invalidateQueries({ queryKey: scanKeys.list(account_id, projectId) });
    },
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

/**
 * The tools this review ran, with the state each ended in and whether it kept raw output. Only the status route polls, so
 * this one would sit on an empty list for a review that had not started when the page opened: it polls while the run can
 * still change, and the last poll after the run ends is the one that shows what it did.
 */
export function useToolRuns(projectId: string, scanId: string, live: boolean) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: [...scanKey(account_id, projectId, scanId), "tools"] as const,
    queryFn: ({ signal }) => listToolRuns(client, projectId, scanId, signal),
    enabled: projectId !== "" && scanId !== "",
    refetchInterval: live ? 2000 : false,
    retry: false,
  });
}

/**
 * One run's raw output, asked for only when a reader opens it and only when the run says it is still kept. A run whose
 * retention has passed is never requested: the screen says the output is gone instead of asking for it and showing an
 * error for something that is not an error.
 */
export function useToolOutput(projectId: string, scanId: string, toolRunId: string, open: boolean) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: [...scanKey(account_id, projectId, scanId), "tools", toolRunId, "output"] as const,
    queryFn: () => getToolOutput(client, projectId, scanId, toolRunId),
    enabled: open && projectId !== "" && scanId !== "" && toolRunId !== "",
    retry: false,
  });
}
