import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useApiClient } from "../../../shared/api/useApiClient";
import { useSession } from "../../authentication/session";
import { getCodeSharing, setCodeSharing } from "./api";
import { accountKey } from "../../../shared/lib/query-keys";

const codeSharingKey = (account: string) => accountKey(account, "code-sharing");

export function useCodeSharing() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: codeSharingKey(account_id), queryFn: ({ signal }) => getCodeSharing(client, signal) });
}

/**
 * The API answers with the value it now holds and changes nothing when the value is the same, so the screen shows
 * the server's answer rather than the checkbox's guess (ADR-037).
 */
export function useCodeSharingMutation() {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (share: boolean) => setCodeSharing(client, share),
    onSuccess: (data) => qc.setQueryData(codeSharingKey(account_id), data),
  });
}
