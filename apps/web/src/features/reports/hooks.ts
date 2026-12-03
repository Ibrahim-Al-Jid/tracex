import { useQuery } from "@tanstack/react-query";
import { getReport } from "../../api/client";
import { useApiClient } from "../../hooks/useApiClient";
import { useSession } from "../auth/session";

export function useReport(projectId: string, scanId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: ["account", account_id, "projects", projectId, "scans", scanId, "report"],
    queryFn: () => getReport(client, projectId, scanId),
    retry: false,
  });
}
