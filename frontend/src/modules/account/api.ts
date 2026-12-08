import type { components } from "../../generated/schema";
import type { ApiClient } from "../../shared/api/client";

export type Account = components["schemas"]["AccountOut"];
export type AccountModel = components["schemas"]["AccountModel"];
export const getAccount = (c: ApiClient, signal?: AbortSignal) => c.get<Account>("/v1/account", signal);
export const editProfile = (c: ApiClient, body: components["schemas"]["ProfileIn"]) => c.request<Account>("PATCH", "/v1/account", body);
export const setAccountModel = (c: ApiClient, preference: AccountModel | null) =>
  c.request<Account>("PUT", "/v1/account/default-model", { preference });
