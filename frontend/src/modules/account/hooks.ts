import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { editProfile, getAccount, getCodeSharing, setAccountModel, setCodeSharing, type AccountModel } from "../../shared/api/client";
import { useApiClient } from "../../shared/api/useApiClient";
import { useSession } from "../authentication/session";

export const codeSharingKey = (account: string) => ["account", account, "code-sharing"] as const;
const accountKey = (account: string) => ["account", account, "profile"] as const;

export function useAccount() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: accountKey(account_id), queryFn: () => getAccount(client), retry: false });
}

export function useAccountMutations() {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return {
    profile: useMutation({
      mutationFn: (body: { name: string; username: string }) => editProfile(client, body),
      onSuccess: (data) => qc.setQueryData(accountKey(account_id), data),
    }),
    defaultModel: useMutation({
      mutationFn: (preference: AccountModel | null) => setAccountModel(client, preference),
      onSuccess: (data) => qc.setQueryData(accountKey(account_id), data),
    }),
  };
}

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
