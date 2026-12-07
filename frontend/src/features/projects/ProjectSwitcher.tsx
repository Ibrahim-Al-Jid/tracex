import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { Dialog } from "../../components/ui/dialog";
import { Input } from "../../components/ui/input";
import { cn } from "../../lib/utils";
import { useProjects } from "./hooks";

/** Cmd/Ctrl+K project switch: type to filter, arrows to move, Enter to open, Escape to dismiss. */
export function ProjectSwitcher({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const projects = useProjects();
  const navigate = useNavigate();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const items = useMemo(() => {
    const all = projects.data?.items ?? [];
    const q = query.trim().toLowerCase();
    return q === "" ? all : all.filter((p) => p.name.toLowerCase().includes(q));
  }, [projects.data, query]);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActive(0);
    const id = window.setTimeout(() => inputRef.current?.focus(), 0);
    return () => window.clearTimeout(id);
  }, [open]);

  const choose = (id: string) => {
    onOpenChange(false);
    navigate(`/projects/${id}/overview`);
  };

  const current = items[active];

  return (
    <Dialog open={open} onClose={() => onOpenChange(false)} labelledBy="switcher-h" className="overflow-hidden">
      <div className="border-b border-border p-3">
        <h2 id="switcher-h" className="sr-only">Switch project</h2>
        <Input
          ref={inputRef}
          value={query}
          placeholder="Find a project..."
          aria-label="Find a project"
          role="combobox"
          aria-expanded
          aria-autocomplete="list"
          aria-controls="switcher-list"
          aria-activedescendant={current ? `switcher-${current.id}` : undefined}
          onChange={(e) => { setQuery(e.target.value); setActive(0); }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setActive((i) => Math.min(i + 1, items.length - 1)); }
            if (e.key === "ArrowUp") { e.preventDefault(); setActive((i) => Math.max(i - 1, 0)); }
            if (e.key === "Enter" && current) { e.preventDefault(); choose(current.id); }
          }}
        />
      </div>
      <ul id="switcher-list" role="listbox" aria-label="Projects" className="max-h-72 overflow-y-auto p-1.5">
        {items.map((p, i) => (
          <li
            key={p.id}
            id={`switcher-${p.id}`}
            role="option"
            aria-selected={i === active}
            onMouseEnter={() => setActive(i)}
            onClick={() => choose(p.id)}
            className={cn("flex cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-sm", i === active ? "bg-surface-raised text-fg" : "text-fg-muted")}
          >
            <span className="truncate">{p.name}</span>
            <span className="ml-auto text-[0.6875rem] tracking-wide text-fg-subtle uppercase">{p.state}</span>
          </li>
        ))}
        {items.length === 0 && <li className="px-2 py-3 text-sm text-fg-subtle">No project matches that name.</li>}
      </ul>
    </Dialog>
  );
}
