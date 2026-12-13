/** Client-side checks are feedback only; the server revalidates the archive and is authoritative. */

/**
 * `maxCompressedBytes` is the account's own limit, served by `/v1/account`. It has no default on purpose: the client
 * used to hold its own copy of the number, so a server configured with any other limit accepted an archive this check
 * had already refused, or refused one it had passed, and the message quoted a size the server did not enforce.
 */
export function validateArchive(file: File, maxCompressedBytes: number): string | null {
  if (!file.name.toLowerCase().endsWith(".zip")) return "Upload a .zip archive. Other file types are not accepted.";
  if (file.size === 0) return "This file is empty.";
  if (file.size > maxCompressedBytes)
    return `This archive is larger than ${mib(maxCompressedBytes)}. Split it or upload a smaller snapshot.`;
  return null;
}

/** A byte count in MiB, the unit the server writes its archive limit in, so a message and a hint agree with it. */
export function mib(bytes: number): string {
  const value = bytes / (1024 * 1024);
  return `${Number.isInteger(value) ? value : value.toFixed(1)} MiB`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
