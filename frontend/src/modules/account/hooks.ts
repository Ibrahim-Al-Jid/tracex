import { accountKey } from "../../shared/lib/query-keys";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { editProfile, getAccount, setAccountModel, type AccountModel } from "./api";
import { useApiClient } from "../../shared/api/useApiClient";
import { useSession } from "../authentication";

const profileKey = (account: string) => accountKey(account, "profile");

export function useAccount() {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({ queryKey: profileKey(account_id), queryFn: ({ signal }) => getAccount(client, signal), retry: false });
}

export function useAccountMutations() {
  const client = useApiClient();
  const { account_id } = useSession();
  const qc = useQueryClient();
  return {
    profile: useMutation({
      mutationFn: (body: { name: string; username: string }) => editProfile(client, body),
      onSuccess: (data) => qc.setQueryData(profileKey(account_id), data),
    }),
    defaultModel: useMutation({
      mutationFn: (preference: AccountModel | null) => setAccountModel(client, preference),
      onSuccess: (data) => qc.setQueryData(profileKey(account_id), data),
    }),
  };
}
