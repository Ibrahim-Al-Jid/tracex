// The restore window a delete opens (ADR-019) cannot be read back from the API: from the moment the delete commits the
// project leaves `active`, and every project-scoped read answers 404, including the one the workspace uses. So the
// delete that opens the window is the only place the app is told about it, and this keeps what it said for the tab:
// which project is in its window, and the name it had, so the restore screen can say what it is bringing back.
export type RestoreWindow = { name: string };

const KEY = "tracex.deleted-projects";

function read(): Record<string, RestoreWindow> {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (raw === null) return {};
    const parsed: unknown = JSON.parse(raw);
    if (parsed === null || typeof parsed !== "object") return {};
    return parsed as Record<string, RestoreWindow>;
  } catch {
    // A store that cannot be read only costs the restore screen; the delete itself already happened.
    return {};
  }
}

function write(all: Record<string, RestoreWindow>) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(all));
  } catch {
    // A full or blocked store is not worth failing the delete over.
  }
}

export function rememberDelete(projectId: string, name: string) {
  write({ ...read(), [projectId]: { name } });
}

export function restoreWindowFor(projectId: string): RestoreWindow | null {
  return read()[projectId] ?? null;
}

export function forgetDelete(projectId: string) {
  const all = read();
  if (!(projectId in all)) return;
  delete all[projectId];
  write(all);
}
