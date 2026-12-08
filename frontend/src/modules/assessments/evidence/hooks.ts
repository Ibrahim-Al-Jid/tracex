import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useApiClient } from "../../../shared/api/useApiClient";
import { useSession } from "../../authentication/session";
import { getEvidence, listEvidence } from "./api";
import { scanKey } from "../../../shared/lib/query-keys";

const evidenceKeys = {
  evidence: (account: string, projectId: string, scanId: string) => [...scanKey(account, projectId, scanId), "evidence"] as const,
  evidenceOne: (account: string, projectId: string, scanId: string, evidenceId: string) =>
    [...scanKey(account, projectId, scanId), "evidence", evidenceId] as const,
};

/** Every evidence row the review stored, one page at a time: locators and digests. The snippet is in the report body. */
export function useEvidenceRows(projectId: string, scanId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useInfiniteQuery({
    queryKey: evidenceKeys.evidence(account_id, projectId, scanId),
    queryFn: ({ pageParam, signal }) => listEvidence(client, projectId, scanId, { cursor: pageParam }, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: projectId !== "" && scanId !== "",
    retry: false,
  });
}

export function useEvidenceRow(projectId: string, scanId: string, evidenceId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: evidenceKeys.evidenceOne(account_id, projectId, scanId, evidenceId),
    queryFn: ({ signal }) => getEvidence(client, projectId, scanId, evidenceId, signal),
    enabled: projectId !== "" && scanId !== "" && evidenceId !== "",
    retry: false,
  });
}
