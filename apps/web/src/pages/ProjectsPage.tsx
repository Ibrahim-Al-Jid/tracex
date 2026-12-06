// Owner 2, B1 (TRX-01, TRX-02): shell, project list, create, switch.
import { ArrowUpRight, FolderPlus, ShieldQuestion } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { Badge, type BadgeTone } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { GitHubReturnNotice } from "../features/github/GitHubReturnNotice";
import { ProjectForm } from "../features/projects/ProjectForm";
import { useProjects } from "../features/projects/hooks";
import { describeError } from "../lib/errors";
import { formatDate } from "../lib/date";

const stateTone: Record<string, BadgeTone> = {
  active: "ok",
  deleting: "warn",
  purged: "neutral",
};

function ProjectCard({ id, name, state, createdAt }: { id: string; name: string; state: string; createdAt: string }) {
  return (
    <li className="group relative rounded-lg border border-border bg-surface p-4 transition-colors hover:border-border-strong hover:bg-surface-raised">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          {/* The link carries only the project name, so its accessible name stays exactly the project name. */}
          <Link
            to={`/projects/${id}/overview`}
            className="truncate text-sm font-medium text-fg after:absolute after:inset-0 after:rounded-lg focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-accent"
          >
            {name}
          </Link>
          <p className="mt-1 font-mono text-[0.6875rem] text-fg-subtle">Created {formatDate(createdAt)}</p>
        </div>
        <Badge tone={stateTone[state] ?? "neutral"}>{state}</Badge>
      </div>
      {/* The card is a name, when it was created and its state. Its id is in the address it opens, not on the card. */}
      <div className="mt-4 flex items-center justify-end text-xs text-fg-subtle">
        <span className="flex items-center gap-1 text-fg-muted opacity-0 transition-opacity group-hover:opacity-100">
          Open <ArrowUpRight size={13} aria-hidden="true" />
        </span>
      </div>
    </li>
  );
}

function LoadingCards() {
  return (
    <ul className="grid gap-3 sm:grid-cols-2" aria-hidden="true">
      {[0, 1, 2, 3].map((i) => (
        <li key={i} className="h-[6.25rem] animate-pulse rounded-lg border border-border bg-surface" />
      ))}
    </ul>
  );
}

export function ProjectsPage() {
  const q = useProjects();
  const [params, setParams] = useSearchParams();
  const wantsNew = params.get("new") === "1";
  // GitHub's return carries the installation id in the address. It is taken out of the address at once and kept here,
  // so the notice survives its own cleanup and a reload does not register the same installation twice.
  const [returned, setReturned] = useState<string | null>(null);
  const installationId = params.get("installation_id");
  useEffect(() => {
    if (installationId === null) return;
    setReturned(installationId);
    const next = new URLSearchParams(params);
    next.delete("installation_id");
    setParams(next, { replace: true });
  }, [installationId, params, setParams]);
  const items = q.data?.items ?? [];
  const active = items.filter((p) => p.state === "active").length;
  // The list is the destination; naming a project is something a person asks for. With no projects at all the form is
  // the only thing to do, so it is already open.
  const showForm = wantsNew || items.length === 0;
  const openForm = () => {
    const next = new URLSearchParams(params);
    next.set("new", "1");
    setParams(next);
  };
  const closeForm = () => {
    const next = new URLSearchParams(params);
    next.delete("new");
    setParams(next, { replace: true });
  };

  return (
    <section aria-labelledby="projects-h">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-[0.6875rem] font-medium tracking-wider text-fg-subtle uppercase">Workspace</p>
          <h1 id="projects-h" className="mt-1 text-2xl font-semibold tracking-tight">Projects</h1>
          <p className="mt-1 text-sm text-fg-muted">
            {q.isSuccess ? `${items.length} project${items.length === 1 ? "" : "s"} · ${active} active` : "One project per codebase you review."}
          </p>
        </div>
        <p className="hidden text-xs text-fg-subtle sm:block">
          Press <kbd className="rounded border border-border bg-surface-raised px-1.5 py-0.5 font-mono text-[10px]">⌘K</kbd> to switch
        </p>
      </div>

      {returned !== null && (
        <GitHubReturnNotice installationId={returned} projects={items} onDismiss={() => setReturned(null)} />
      )}

      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem] lg:items-start">
        <div>
          {q.isPending && <LoadingCards />}

          {q.isError && (
            <div role="alert" className="rounded-lg border border-danger/40 bg-danger-soft p-4 text-sm text-danger">
              <p>{describeError(q.error)}</p>
              <Button variant="outline" size="sm" className="mt-3" onClick={() => void q.refetch()}>Try again</Button>
            </div>
          )}

          {q.isSuccess && items.length === 0 && (
            <div className="rounded-lg border border-dashed border-border-strong bg-surface/60 p-8 text-center">
              <ShieldQuestion size={22} aria-hidden="true" className="mx-auto text-fg-subtle" />
              <p className="mt-3 text-sm font-medium">No projects yet</p>
              <p className="mx-auto mt-1 max-w-sm text-sm text-fg-muted">
                Create a project to upload a codebase, run a review, and keep its evidence and reports together.
              </p>
            </div>
          )}

          {q.isSuccess && items.length > 0 && (
            <ul className="grid gap-3 sm:grid-cols-2">
              {items.map((p) => (
                <ProjectCard key={p.id} id={p.id} name={p.name} state={p.state} createdAt={p.created_at} />
              ))}
            </ul>
          )}
        </div>

        <aside className="rounded-lg border border-border bg-surface p-4" aria-labelledby="create-project-h">
          <h2 id="create-project-h" className="flex items-center gap-2 text-sm font-semibold">
            <FolderPlus size={15} aria-hidden="true" className="text-accent" /> New project
          </h2>
          {showForm ? (
            <>
              <p className="mt-1 text-xs text-fg-muted">Uploads, scans and reports live under one project.</p>
              <ProjectForm autoFocus={wantsNew} />
              {items.length > 0 && (
                <Button variant="ghost" size="sm" className="mt-2 w-full" onClick={closeForm}>Cancel</Button>
              )}
            </>
          ) : (
            <>
              <p className="mt-1 text-xs text-fg-muted">One project per codebase you review. Its uploads, reviews and evidence live under it.</p>
              <Button className="mt-3 w-full" onClick={openForm}>
                <FolderPlus size={14} aria-hidden="true" /> Create a project
              </Button>
            </>
          )}
        </aside>
      </div>
    </section>
  );
}
