import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  getFinding, listFindings, overrideFinding, setDisposition,
  type Disposition, type DispositionBody, type OverrideBody,
} from "./api";
import { useApiClient } from "../../../shared/api/useApiClient";
import { readEveryPage } from "../../../shared/api/pagination";
import { useSession } from "../../authentication";
import { scanKey } from "../../../shared/lib/query-keys";

/** Keys carry the account and the review, so one review's findings can never answer for another's. */
const findingKeys = {
  list: (account: string, projectId: string, scanId: string) => [...scanKey(account, projectId, scanId), "findings"] as const,
  one: (account: string, projectId: string, scanId: string, findingId: string) =>
    [...scanKey(account, projectId, scanId), "findings", findingId] as const,
  decisions: (account: string, projectId: string, scanId: string) =>
    [...scanKey(account, projectId, scanId), "decisions"] as const,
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
    queryFn: ({ pageParam, signal }) => listFindings(client, projectId, scanId, { cursor: pageParam }, signal),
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
    queryFn: ({ signal }) => getFinding(client, projectId, scanId, findingId, signal),
    enabled: projectId !== "" && scanId !== "" && findingId !== "",
    retry: false,
  });
}

/** The priorities an override may set, and null for "no override: the review's own priority stands". */
export type PriorityChoice = "P0" | "P1" | "P2" | "P3" | "excluded" | null;

/**
 * Setting a priority on one finding. Nothing is shown before the answer arrives: the priority the screen prints is the
 * one this review recorded, and an override applies to later reviews rather than editing a stored assessment, so
 * painting it on the row first would show a change that has not happened. The finding and its list are re-read after
 * the answer, and the answer's own `applies_from` is what the screen says next to it.
 */
export function useOverrideFinding(projectId: string, scanId: string, findingId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  const key = findingKeys.one(account_id, projectId, scanId, findingId);
  return useMutation({
    mutationFn: (body: OverrideBody) => overrideFinding(client, projectId, findingId, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
  });
}

/**
 * The owner's decision on one finding, and the re-reads that follow it: the finding answers with the decision in force,
 * and the list is re-read because the same decision is printed on its row.
 */
export function useSetDisposition(projectId: string, scanId: string, findingId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: DispositionBody) => setDisposition(client, projectId, findingId, body),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: findingKeys.one(account_id, projectId, scanId, findingId) });
      await qc.invalidateQueries({ queryKey: findingKeys.list(account_id, projectId, scanId), exact: true });
      return qc.invalidateQueries({ queryKey: findingKeys.decisions(account_id, projectId, scanId) });
    },
  });
}

/**
 * The decision in force on each finding of a review, read from the findings route rather than inferred from the report:
 * the report is the assessment as it was stored, and a decision is a person's, taken after it. The map has an entry for
 * every finding the answer carried, null included.
 */
export function useDecisions(projectId: string, scanId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: findingKeys.decisions(account_id, projectId, scanId),
    queryFn: async ({ signal }) => {
      const items = await readEveryPage((cursor) => listFindings(client, projectId, scanId, { cursor }, signal));
      // Every row the API returned gets an entry, and an explicit null keeps one: `has()` then separates "the answer had
      // no decision for this finding" from "the answer did not cover this finding", which are different claims.
      const out = new Map<string, Disposition | null>();
      for (const item of items) out.set(item.finding_id, item.disposition ?? null);
      return out;
    },
    enabled: projectId !== "" && scanId !== "",
    retry: false,
  });
}
