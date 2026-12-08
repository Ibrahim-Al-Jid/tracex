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

function accountKey(key: string, accountId: string) {
  return `${key}:${encodeURIComponent(accountId)}`;
}

function write(key: string, all: Record<string, RestoreWindow>) {
  try {
    sessionStorage.setItem(key, JSON.stringify(all));
  } catch {
    // A full or blocked store is not worth failing the delete over.
  }
}

export function rememberDelete(accountId: string, projectId: string, name: string) {
  const key = accountKey(KEY, accountId);
  write(key, { ...read(key), [projectId]: { name } });
}

export function restoreWindowFor(accountId: string, projectId: string): RestoreWindow | null {
  return read(accountKey(KEY, accountId))[projectId] ?? null;
}

export function forgetDelete(accountId: string, projectId: string) {
  const key = accountKey(KEY, accountId);
  const all = read(key);
  if (!(projectId in all)) return;
  delete all[projectId];
  write(key, all);
}

// A restore refused because the window has closed, or because the project is gone, ends the window: the note above goes,
// so nothing offers a restore that cannot happen. Keep the local explanation separately for the account that tried it.
const REFUSAL_KEY = "tracex.restore-refusals";

export function rememberRefusal(accountId: string, projectId: string, status: 404 | 410) {
  const key = accountKey(REFUSAL_KEY, accountId);
  const name = status === 410 ? "The restore window has closed." : "This project is no longer available.";
  write(key, { ...read(key), [projectId]: { name } });
}

export function refusalFor(accountId: string, projectId: string): string | null {
  return read(accountKey(REFUSAL_KEY, accountId))[projectId]?.name ?? null;
}

export function forgetRefusal(accountId: string, projectId: string) {
  const key = accountKey(REFUSAL_KEY, accountId);
  const all = read(key);
  if (!(projectId in all)) return;
  delete all[projectId];
  write(key, all);
}
