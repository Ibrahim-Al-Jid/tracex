import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getFinding, listFindings, overrideFinding, type Finding, type OverrideBody } from "./api";
import { useApiClient } from "../../../shared/api/useApiClient";
import { useSession } from "../../authentication/session";
import { scanKey } from "../../../shared/lib/query-keys";

/** Keys carry the account and the review, so one review's findings can never answer for another's. */
const findingKeys = {
  list: (account: string, projectId: string, scanId: string) => [...scanKey(account, projectId, scanId), "findings"] as const,
  one: (account: string, projectId: string, scanId: string, findingId: string) =>
    [...scanKey(account, projectId, scanId), "findings", findingId] as const,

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
 * Setting a priority on one finding. The screen shows the new priority before the answer arrives, so a reader sees
 * their own decision land; a refusal puts the old one back and says why. The review's findings list is re-read
 * afterwards, because the same priority is printed on its row.
 */
export function useOverrideFinding(projectId: string, scanId: string, findingId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  const key = findingKeys.one(account_id, projectId, scanId, findingId);
  return useMutation({
    mutationFn: (body: OverrideBody) => overrideFinding(client, projectId, findingId, body),
    onMutate: async (body) => {
      await qc.cancelQueries({ queryKey: key });
      const before = qc.getQueryData<Finding>(key);
      // A null priority means the review's own priority stands, and only the answer says what that is, so this one
      // waits for it rather than guessing a value the reader would then see change twice.
      if (before !== undefined && body.priority !== null) qc.setQueryData<Finding>(key, { ...before, priority: body.priority });
      return { before };
    },
    onError: (_error, _body, context) => {
      if (context?.before !== undefined && qc.getQueryData(key) !== undefined) qc.setQueryData<Finding>(key, context.before);
    },
    onSuccess: (result) => {
      const current = qc.getQueryData<Finding>(key);
      if (current !== undefined && result.priority !== null) qc.setQueryData<Finding>(key, { ...current, priority: result.priority });
      if (result.priority === null) void qc.invalidateQueries({ queryKey: key });
      // Exact: the list key is a prefix of this finding's own key, so a prefix match would re-read the finding and
      // replace the priority just set with whatever the older answer says.
      return qc.invalidateQueries({ queryKey: findingKeys.list(account_id, projectId, scanId), exact: true });
    },
  });
}
