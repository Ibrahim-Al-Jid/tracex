import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getCodeSharing, setCodeSharing } from "../../api/client";
import { useApiClient } from "../../hooks/useApiClient";
import { useSession } from "../auth/session";

export const codeSharingKey = (account: string) => ["account", account, "code-sharing"] as const;

export function useCodeSharing() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: codeSharingKey(account_id), queryFn: () => getCodeSharing(client) });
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
