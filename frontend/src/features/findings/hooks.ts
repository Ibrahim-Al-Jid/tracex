import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { getEvidence, getFinding, listEvidence, listFindings } from "../../api/client";
import { useApiClient } from "../../hooks/useApiClient";
import { useSession } from "../auth/session";

/** Keys carry the account and the review, so one review's findings can never answer for another's. */
export const findingKeys = {
  list: (account: string, projectId: string, scanId: string) =>
    ["account", account, "projects", projectId, "scans", scanId, "findings"] as const,
  one: (account: string, projectId: string, scanId: string, findingId: string) =>
    ["account", account, "projects", projectId, "scans", scanId, "findings", findingId] as const,
  evidence: (account: string, projectId: string, scanId: string) =>
    ["account", account, "projects", projectId, "scans", scanId, "evidence"] as const,
  evidenceOne: (account: string, projectId: string, scanId: string, evidenceId: string) =>
    ["account", account, "projects", projectId, "scans", scanId, "evidence", evidenceId] as const,
};

/**
 * The review's findings, one page at a time. The cursor is the API's own (ADR-022), so a second page is asked for with
 * the cursor the first one answered and nothing is re-counted or re-sorted here.
 */
export function useFindings(projectId: string, scanId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useInfiniteQuery({
    queryKey: findingKeys.list(account_id, projectId, scanId),
    queryFn: ({ pageParam }) => listFindings(client, projectId, scanId, { cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: projectId !== "" && scanId !== "",
    retry: false,
  });
}

export function useFinding(projectId: string, scanId: string, findingId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: findingKeys.one(account_id, projectId, scanId, findingId),
    queryFn: () => getFinding(client, projectId, scanId, findingId),
    enabled: projectId !== "" && scanId !== "" && findingId !== "",
    retry: false,
  });
}

/** Every evidence row the review stored, one page at a time: locators and digests. The snippet is in the report body. */
export function useEvidenceRows(projectId: string, scanId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useInfiniteQuery({
    queryKey: findingKeys.evidence(account_id, projectId, scanId),
    queryFn: ({ pageParam }) => listEvidence(client, projectId, scanId, { cursor: pageParam }),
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
    queryKey: findingKeys.evidenceOne(account_id, projectId, scanId, evidenceId),
    queryFn: () => getEvidence(client, projectId, scanId, evidenceId),
    enabled: projectId !== "" && scanId !== "" && evidenceId !== "",
    retry: false,
  });
}
