import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMatch, useNavigate } from "react-router";
import { Dialog } from "../../shared/ui/overlays/dialog";
import { Input } from "../../shared/ui/forms/input";
import { cn } from "../../shared/utilities/utils";
import { newestReview, reviewLabel } from "../../modules/assessments/history/ReviewSelector";
import { useFindings } from "../../modules/assessments/findings/hooks";
import { useProjects } from "../../modules/projects/hooks";
import { useReport } from "../../modules/assessments/reports/hooks";
import { checkLabel, ruleTitle } from "../../modules/assessments/findings/rule-names";
import { useScans } from "../../modules/assessments/execution/hooks";
import { deriveCheckCoverage } from "../../modules/assessments/coverage/inventory-extras";
import { useInventory } from "../../modules/intake/archive/hooks";

/**
 * Cmd/Ctrl+K. One field for everything a reader looks for in a review tool: the projects, the reviews of the project
 * they are in, and that review's findings, files and checks. Type to narrow, arrows to move, Enter to open, Escape to
 * dismiss.
 *
 * The project groups are read from the screens' own hooks, so the palette and the screens cannot disagree about what a
 * review is called or which review is the newest. Nothing is asked for until the palette opens: a search field that
 * fetches five lists on every page load would slow down the pages it is meant to speed up.
 */
type Item = { id: string; group: string; label: string; hint: string; to: string };

const GROUPS = ["Projects", "Reviews", "Findings", "Files", "Checks"] as const;
/** With nothing typed the palette shows the head of each group; typing is how a reader goes deeper. */
const PER_GROUP = 6;

function filterItems(items: Item[], query: string): Item[] {
  const q = query.trim().toLowerCase();
  if (q === "") {
    const seen = new Map<string, number>();
    return items.filter((item) => {
      const n = seen.get(item.group) ?? 0;
      if (n >= PER_GROUP) return false;
      seen.set(item.group, n + 1);
      return true;
    });
  }
  return items.filter((item) => `${item.group} ${item.label} ${item.hint}`.toLowerCase().includes(q));
}

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onClose={() => onOpenChange(false)} labelledBy="palette-h" className="overflow-hidden">
      {open ? <PaletteBody onDone={() => onOpenChange(false)} /> : null}
    </Dialog>
  );
}

function PaletteBody({ onDone }: { onDone: () => void }) {
  const match = useMatch("/projects/:projectId/*");
  const projectId = match?.params.projectId ?? "";
  const navigate = useNavigate();
  const projects = useProjects();
  const [scoped, setScoped] = useState<Item[]>([]);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const remember = useCallback((items: Item[]) => setScoped(items), []);

  useEffect(() => {
    const id = window.setTimeout(() => inputRef.current?.focus(), 0);
    return () => window.clearTimeout(id);
  }, []);

  const all = useMemo(() => {
    const projectItems: Item[] = (projects.data?.items ?? []).map((p) => ({
      id: `project-${p.id}`,
      group: "Projects",
      label: p.name,
      hint: p.state,
      to: `/projects/${p.id}/overview`,
    }));
    return [...projectItems, ...scoped];
  }, [projects.data, scoped]);

  const shown = useMemo(() => filterItems(all, query), [all, query]);
  const groups = useMemo(
    () => GROUPS.map((group) => [group, shown.filter((item) => item.group === group)] as const).filter(([, items]) => items.length > 0),
    [shown],
  );
  const current = shown[active];

  const choose = (item: Item) => {
    onDone();
    navigate(item.to);
  };

  return (
    <>
      <div className="border-b border-border p-3">
        <h2 id="palette-h" className="sr-only">Search</h2>
        <Input
          ref={inputRef}
          value={query}
          placeholder="Search projects, reviews, findings, files and checks"
          aria-label="Search TraceX"
          role="combobox"
          aria-expanded
          aria-autocomplete="list"
          aria-controls="palette-list"
          aria-activedescendant={current ? `palette-${current.id}` : undefined}
          onChange={(e) => { setQuery(e.target.value); setActive(0); }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setActive((i) => Math.min(i + 1, shown.length - 1)); }
            if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
            if (e.key === "Enter" && current) { e.preventDefault(); choose(current); }
            if (e.key === "Escape") { e.preventDefault(); onDone(); }
          }}
        />
      </div>

      <div id="palette-list" role="listbox" aria-label="Results" className="max-h-80 overflow-y-auto p-1.5">
        {groups.map(([group, items]) => (
          <div key={group} role="group" aria-label={group}>
            <p aria-hidden="true" className="px-2 pt-2 pb-1 text-xs font-medium tracking-wider text-fg-subtle uppercase">{group}</p>
            {items.map((item) => {
              const i = shown.indexOf(item);
              return (
                <div
                  key={item.id}
                  id={`palette-${item.id}`}
                  role="option"
                  aria-selected={i === active}
                  onMouseEnter={() => setActive(i)}
                  onClick={() => choose(item)}
                  className={cn(
                    "flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm",
                    i === active ? "bg-surface-raised text-fg" : "text-fg-muted",
                  )}
                >
                  <span className="truncate">{item.label}</span>
                  {item.hint !== "" && <span className="ml-auto shrink-0 text-xs tracking-wide text-fg-subtle uppercase">{item.hint}</span>}
                </div>
              );
            })}
          </div>
        ))}
        {shown.length === 0 && <p className="px-2 py-3 text-sm text-fg-subtle">Nothing matches that.</p>}
      </div>

      <p aria-hidden="true" className="border-t border-border px-3 py-2 text-xs text-fg-subtle">↑↓ to move · Enter to open · Esc to close</p>

      {/* Inside a project, its reviews and the newest review's findings, files and checks are searched too. */}
      {projectId !== "" && <ProjectSources projectId={projectId} onItems={remember} />}
    </>
  );
}

/**
 * The project's own material. It lives in its own component so the hooks that read it only run when there is a project
 * to read, and so the palette's list can stay one flat list across every group.
 */
function ProjectSources({ projectId, onItems }: { projectId: string; onItems: (items: Item[]) => void }) {
  const scans = useScans(projectId);
  const scanId = newestReview(scans.data?.items ?? [])?.scan_id ?? "";
  const findings = useFindings(projectId, scanId);
  const report = useReport(projectId, scanId);
  const inventory = useInventory(projectId, report.data?.artifact_version_id ?? "");

  const items = useMemo(() => {
    const reviews: Item[] = (scans.data?.items ?? []).map((scan, i) => ({
      id: `review-${scan.scan_id}`,
      group: "Reviews",
      label: reviewLabel(scan, i),
      hint: "",
      to: `/projects/${projectId}/reviews/${scan.scan_id}`,
    }));
    const found: Item[] = (findings.data?.pages.flatMap((page) => page.items) ?? []).map((f) => ({
      id: `finding-${f.finding_id}`,
      group: "Findings",
      label: ruleTitle(f.weakness_id) ?? f.weakness_id,
      hint: `${f.priority} · ${f.severity}`,
      to: `/projects/${projectId}/findings/${f.finding_id}?review=${scanId}`,
    }));
    // Files and checks have no screen of their own: both are read on the coverage screen of the review that read them.
    const coverage = `/projects/${projectId}/coverage?review=${scanId}`;
    const files = inventory.data?.pages.flatMap((page) => page.items) ?? [];
    const fileItems: Item[] = files.map((f) => ({
      id: `file-${f.path}`,
      group: "Files",
      label: f.path,
      hint: f.language ?? "",
      to: coverage,
    }));
    const checks: Item[] = deriveCheckCoverage(files).map((c) => ({
      id: `check-${c.checkId}`,
      group: "Checks",
      label: checkLabel(c.checkId),
      hint: c.paths.length === 1 ? "1 file" : `${c.paths.length} files`,
      to: coverage,
    }));
    return [...reviews, ...found, ...fileItems, ...checks];
  }, [scans.data, findings.data, inventory.data, projectId, scanId]);

  useEffect(() => {
    onItems(items);
  }, [items, onItems]);
  // Leaving the project takes its groups with it: the next palette opens on the projects alone.
  useEffect(() => () => onItems([]), [onItems]);

  return null;
}
