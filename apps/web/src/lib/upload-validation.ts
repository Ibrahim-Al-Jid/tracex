/** Client-side checks are feedback only; the server revalidates the archive and is authoritative. */
export const MAX_ARCHIVE_BYTES = 200 * 1024 * 1024;

export function validateArchive(file: File): string | null {
  if (!file.name.toLowerCase().endsWith(".zip")) return "Upload a .zip archive. Other file types are not accepted.";
  if (file.size === 0) return "This file is empty.";
  if (file.size > MAX_ARCHIVE_BYTES) return "This archive is larger than 200 MB. Split it or upload a smaller snapshot.";
  return null;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
