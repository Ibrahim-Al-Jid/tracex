import { sha256 } from "@noble/hashes/sha2.js";

/**
 * SHA-256 of the file's bytes, lowercase hex: the digest the upload intent pins (ADR-028).
 *
 * Read in chunks and fed to an incremental hasher, so peak memory is one chunk rather than the whole archive. The
 * one-shot `crypto.subtle.digest` it replaces had to hold every byte at once, and the API bounds an archive at 50 MiB
 * (`zip_max_compressed_bytes`), so the old shape put a 50 MiB allocation on the upload path for a digest the server
 * checks anyway.
 *
 * `@noble/hashes` is the audited implementation (MIT, no dependencies, Cure53 audit of 1.0.0 in January 2022). It is not
 * the fastest option - `hash-wasm` is - but the WASM build needs `'wasm-unsafe-eval'` in the served policy, and that is a
 * security policy traded for speed on a 50 MiB cap.
 */
export const DIGEST_CHUNK_BYTES = 1024 * 1024;

/** The largest slice the reader will take, whatever it is asked for. The bound is the point: a caller cannot ask for a
 *  slice that defeats the reason this is chunked at all. */
export const MAX_DIGEST_CHUNK_BYTES = 8 * 1024 * 1024;

export async function sha256Hex(blob: Blob, chunkBytes: number = DIGEST_CHUNK_BYTES): Promise<string> {
  const hash = sha256.create();
  const step = Math.min(Math.max(1, chunkBytes), MAX_DIGEST_CHUNK_BYTES);
  for (let offset = 0; offset < blob.size; offset += step) {
    const end = Math.min(offset + step, blob.size);
    hash.update(new Uint8Array(await blob.slice(offset, end).arrayBuffer()));
  }
  return Array.from(hash.digest(), (b) => b.toString(16).padStart(2, "0")).join("");
}
