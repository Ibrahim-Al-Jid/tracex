import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { useSession } from "../../authentication";
import {
  isAccessRevoked,
  githubKeys,
  useAvailableGitHubInstallations,
  useGitHubInstallations,
  useGitHubRefs,
  useGitHubRepositories,
  useResolvedGitHubRef,
  useImportRepository,
} from "./hooks";

export function useGitHubIntake(projectId: string) {
  const qc = useQueryClient();
  const { account_id } = useSession();
  const available = useAvailableGitHubInstallations();
  const installations = useGitHubInstallations();
  const [params] = useSearchParams();
  const returnedConnection = params.get("github_connection");
  const returnError = params.get("github_error");
  const [connectionId, setConnectionId] = useState<string | null>(returnedConnection);
  const [repository, setRepository] = useState("");
  const [ref, setRef] = useState("");
  const [revokedNotice, setRevokedNotice] = useState<string | null>(null);

  const connected = installations.data?.items ?? [];
  const active = connected.filter((i) => i.state === "active");
  const accounts = available.data?.items ?? [];
  const loginFor = (installationId: string) =>
    accounts.find((a) => a.installation_id === installationId)?.account_login ?? null;
  const nameFor = (installationId: string) => loginFor(installationId) ?? `Installation ${installationId}`;
  const chosen = active.find((i) => i.id === connectionId) ?? null;
  const repositoryList = useGitHubRepositories(chosen?.id ?? null);
  const importRepository = useImportRepository(projectId);
  const selectedRepository = repositoryList.data?.items.find((r) => r.full_name === repository) ?? null;
  // The branches and tags the repository offers, and the commit the chosen one names right now. Reading the commit is
  // what lets the screen name an immutable snapshot before anything is imported.
  const refs = useGitHubRefs(chosen?.id ?? null, selectedRepository?.full_name ?? null);
  const resolved = useResolvedGitHubRef(chosen?.id ?? null, selectedRepository?.full_name ?? null, ref === "" ? null : ref);

  // The first active installation is the one an owner almost always means; a single one needs no choice at all.
  // A choice that is no longer active (revoked since) falls back to the first one that still is.
  useEffect(() => {
    if (chosen === null && active.length > 0) setConnectionId(active[0]?.id ?? null);
  }, [chosen, active]);

  // GitHub withdrew access: the server marked the installation revoked, so read the list again and keep the reason.
  const listError = repositoryList.error;
  useEffect(() => {
    if (isAccessRevoked(listError)) {
      setRevokedNotice(describeDisplayError(listError));
      void qc.invalidateQueries({ queryKey: githubKeys.installations(account_id) });
    }
  }, [listError, qc, account_id]);
  const repositoryProblem = repositoryList.isError ? describeDisplayError(repositoryList.error) : revokedNotice;

  async function submitImport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (chosen === null || selectedRepository === null) return;
    try {
      await importRepository.mutateAsync({
        github_connection_id: chosen.id,
        repository: selectedRepository.full_name,
        ref: ref.trim() === "" ? null : ref.trim(),
      });
    } catch {
      /* the mutation error is rendered below */
    }
  }

  return {
    available, active, accounts, connected, returnedConnection, returnError, nameFor, chosen,
    connectionId, repository, ref, repositoryList, refs, resolved, repositoryProblem,
    selectedRepository, importRepository, submitImport, setRef,
    selectConnection: (id: string) => {
      setConnectionId(id);
      setRepository("");
      setRef("");
      setRevokedNotice(null);
    },
    selectRepository: (name: string) => {
      setRepository(name);
      setRef("");
    },
  };
}
