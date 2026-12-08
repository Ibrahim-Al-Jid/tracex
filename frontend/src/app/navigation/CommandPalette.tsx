import { useMemo, useState } from "react";
import { useMatch, useNavigate } from "react-router";
import { Dialog } from "../../shared/ui/overlays/dialog";
import { Input } from "../../shared/ui/forms/input";
import { cn } from "../../shared/utilities/utils";
import { useSession } from "../../modules/authentication/session";
import { useCommandItems, type CommandItem } from "./useCommandItems";
import { useCommandKeyboard } from "./useCommandKeyboard";

/**
 * Cmd/Ctrl+K. One field for everything a reader looks for in a review tool: the projects, the reviews of the project
 * they are in, and that review's findings, files and checks. Type to narrow, arrows to move, Enter to open, Escape to
 * dismiss.
 *
 * The project groups are read from the screens' own hooks, so the palette and the screens cannot disagree about what a
 * review is called or which review is the newest. Nothing is asked for until the palette opens: a search field that
 * fetches five lists on every page load would slow down the pages it is meant to speed up.
 */
const GROUPS = ["Projects", "Reviews", "Findings", "Files", "Checks"] as const;
/** With nothing typed the palette shows the head of each group; typing is how a reader goes deeper. */
const PER_GROUP = 6;

function filterItems(items: CommandItem[], query: string): CommandItem[] {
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
  const { account_id } = useSession();
  return (
    <Dialog open={open} onClose={() => onOpenChange(false)} labelledBy="palette-h" className="overflow-hidden">
      {open ? <PaletteBody key={account_id} onDone={() => onOpenChange(false)} /> : null}
    </Dialog>
  );
}

function PaletteBody({ onDone }: { onDone: () => void }) {
  const match = useMatch("/projects/:projectId/*");
  const projectId = match?.params.projectId ?? "";
  const navigate = useNavigate();
  const all = useCommandItems(projectId);
  const [query, setQuery] = useState("");
  const shown = useMemo(() => filterItems(all, query), [all, query]);
  const groups = useMemo(
    () => GROUPS.map((group) => [group, shown.filter((item) => item.group === group)] as const).filter(([, items]) => items.length > 0),
    [shown],
  );

  const choose = (item: CommandItem) => {
    onDone();
    navigate(item.to);
  };
  const { active, setActive, inputRef, onKeyDown } = useCommandKeyboard(shown, choose, onDone);
  const current = shown[active];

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
          onKeyDown={onKeyDown}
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

    </>
  );
}
