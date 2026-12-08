// The restore window a delete opens (ADR-019) cannot be read back from the API: from the moment the delete commits the
// project leaves `active`, and every project-scoped read answers 404, including the one the workspace uses. So the
// delete that opens the window is the only place the app is told about it, and this keeps what it said for the tab:
// which project is in its window, and the name it had, so the restore screen can say what it is bringing back.
export type RestoreWindow = { name: string };

const KEY = "tracex.deleted-projects";

function read(key: string): Record<string, RestoreWindow> {
  try {
    const raw = sessionStorage.getItem(key);
    if (raw === null) return {};
    const parsed: unknown = JSON.parse(raw);
    if (parsed === null || typeof parsed !== "object") return {};
    return parsed as Record<string, RestoreWindow>;
  } catch {
    // A store that cannot be read only costs the restore screen; the delete itself already happened.
    return {};
  }
}

function write(key: string, all: Record<string, RestoreWindow>) {
  try {
    sessionStorage.setItem(key, JSON.stringify(all));
  } catch {
    // A full or blocked store is not worth failing the delete over.
  }
}

export function rememberDelete(projectId: string, name: string) {
  write(KEY, { ...read(KEY), [projectId]: { name } });
}

export function restoreWindowFor(projectId: string): RestoreWindow | null {
  return read(KEY)[projectId] ?? null;
}

export function forgetDelete(projectId: string) {
  const all = read(KEY);
  if (!(projectId in all)) return;
  delete all[projectId];
  write(KEY, all);
}

// A restore refused because the window has closed, or because the project is gone, ends the window: the note above goes,
// so nothing offers a restore that cannot happen. What the API said is kept separately, because the screen that offered
// the restore is also the only one that can say why it is over, and dropping both at once would leave the reader on a
// blank 404 in place of the explanation.
const REFUSAL_KEY = "tracex.restore-refusals";

export function rememberRefusal(projectId: string, message: string) {
  write(REFUSAL_KEY, { ...read(REFUSAL_KEY), [projectId]: { name: message } });
}

export function refusalFor(projectId: string): string | null {
  return read(REFUSAL_KEY)[projectId]?.name ?? null;
}

export function forgetRefusal(projectId: string) {
  const all = read(REFUSAL_KEY);
  if (!(projectId in all)) return;
  delete all[projectId];
  write(REFUSAL_KEY, all);
}
