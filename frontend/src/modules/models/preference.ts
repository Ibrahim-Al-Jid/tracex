export function preferredModel(connectionId: string): string | null {
  try {
    return localStorage.getItem(`tracex-model:${connectionId}`);
  } catch {
    return null;
  }
}
