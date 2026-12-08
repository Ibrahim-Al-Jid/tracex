import { useQuery } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import { sessionKey } from "./session-cache";
import { Navigate, Outlet, useLocation } from "react-router";
import { ApiError } from "../../shared/api/errors";
import { getSession, type Session } from "./api";
import { useApiClient } from "../../shared/api/useApiClient";
import { ErrorNotice } from "../../shared/ui/feedback/error-notice";
import { LoadingBlock } from "../../shared/ui/feedback/loading-block";

const SessionContext = createContext<Session | null>(null);

export function useSession(): Session {
  const s = useContext(SessionContext);
  if (s === null) throw new Error("useSession must be used inside RequireSession");
  return s;
}

/** UX guard only. The API enforces authorization on every request. */
export function RequireSession() {
  const client = useApiClient();
  const location = useLocation();
  const q = useQuery({ queryKey: sessionKey, queryFn: ({ signal }) => getSession(client, signal), retry: false });
  if (q.isPending) return <LoadingBlock label="Loading the session…" rows={3} />;
  if (q.error instanceof ApiError && q.error.status === 401)
    return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />;
  if (q.isError) {
    const ref = q.error instanceof ApiError ? ` (ref ${q.error.requestId ?? "n/a"})` : "";
    return <ErrorNotice message={`Something went wrong${ref}.`} />;
  }
  return (
    <SessionContext.Provider value={q.data}>
      <Outlet key={q.data.account_id} />
    </SessionContext.Provider>
  );
}
