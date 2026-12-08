import { useQuery } from "@tanstack/react-query";
import { getReport } from "../../../shared/api/client";
import { useApiClient } from "../../../shared/api/useApiClient";
import { useSession } from "../../authentication/session";

/**
 * The stored report of one review. Without a review there is nothing to ask for: an empty id would build
 * `/scans//report` and take a 404 on every load of a screen that has no review selected yet, which reads as a data
 * problem rather than as "nothing to show".
 */
export function useReport(projectId: string, scanId: string) {
  const client = useApiClient();
  const { account_id } = useSession();
  return useQuery({
    queryKey: ["account", account_id, "projects", projectId, "scans", scanId, "report"],
    queryFn: () => getReport(client, projectId, scanId),
    enabled: projectId !== "" && scanId !== "",
    retry: false,
  });
}
