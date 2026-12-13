import { useAccount } from "../../account";

/**
 * The archive size the server accepts, read from the account response rather than held here. It is undefined until that
 * response arrives; the screens say the limit is still loading rather than showing one of their own, because a limit
 * the client invents is a limit the server may not enforce.
 */
export function useArchiveLimit(): number | undefined {
  return useAccount().data?.zip_max_compressed_bytes;
}
