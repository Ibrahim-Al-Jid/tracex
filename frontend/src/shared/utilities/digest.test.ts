import { describe, expect, it, vi } from "vitest";
import { DIGEST_CHUNK_BYTES, MAX_DIGEST_CHUNK_BYTES, sha256Hex } from "./digest";

/**
 * The digest the upload intent pins, held to the digest the server checks.
 *
 * The upload route compares the client's declared digest with the digest it computes over the bytes it received, so the
 * question is never "does this hash" but "does it produce the same digest as the implementation it replaced". The
 * reference here is SHA-256 over the whole buffer, computed by `node:crypto`, which is what `crypto.subtle.digest` gave
 * before: equality with it is the assertion.
 */
const bytes = (length: number) => {
  const out = new Uint8Array(length);
  for (let i = 0; i < length; i += 1) out[i] = (i * 31 + 7) % 256;
  return out;
};
// The implementation this replaced: one shot over the whole buffer, which is what `digest.ts` did before.
const reference = async (data: Uint8Array) => {
  // A fresh buffer, so the type is a plain ArrayBuffer rather than a possibly shared one.
  const digest = await crypto.subtle.digest("SHA-256", new Uint8Array(data).buffer);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
};

// The SHA-256 block and padding edges: 55 bytes is the last message that fits before the length field pushes a block,
// 56 and 64 are where the extra block starts, 65 is one past it.
const EDGES = [0, 1, 55, 56, 64, 65];
// Every chunking a carry error can hide in: byte at a time, a prime, a page plus a remainder, the shipped chunk, and the
// whole file in one go.
const CHUNKINGS = [1, 7, 4096 + 7, DIGEST_CHUNK_BYTES, Number.MAX_SAFE_INTEGER];

describe("the upload digest", () => {
  for (const length of EDGES) {
    it(`matches the one-shot digest at ${length} bytes, at every chunking`, async () => {
      const data = bytes(length);
      const expected = await reference(data);
      for (const chunkBytes of CHUNKINGS) {
        const actual = await sha256Hex(new Blob([data]), chunkBytes);
        expect(actual, `${length} bytes in ${chunkBytes}-byte chunks`).toBe(expected);
        expect(actual).toMatch(/^[0-9a-f]{64}$/);
      }
    });
  }

  it("matches the one-shot digest on a file that is not a multiple of any chunk", async () => {
    const data = bytes(3 * 1024 * 1024 + 7);
    const expected = await reference(data);
    for (const chunkBytes of [DIGEST_CHUNK_BYTES, 4096 + 7, 1 << 19]) {
      expect(await sha256Hex(new Blob([data]), chunkBytes), `${chunkBytes}-byte chunks`).toBe(expected);
    }
  });

  it("changes when one byte changes, so a constant cannot pass", async () => {
    const data = bytes(1024);
    const flipped = new Uint8Array(data);
    flipped[512] = (flipped[512]! + 1) % 256;
    const a = await sha256Hex(new Blob([data]));
    const b = await sha256Hex(new Blob([flipped]));
    expect(a).not.toBe(b);
    expect(a).toBe(await reference(data));
    expect(b).toBe(await reference(flipped));
  });

  it("hashes the largest archive the API accepts, in the shipped chunk size", async () => {
    // 50 MiB is the API's `zip_max_compressed_bytes` bound, so this is the real worst case rather than a comfortable one.
    const chunk = bytes(1024 * 1024);
    const all = new Uint8Array(50 * 1024 * 1024);
    for (let i = 0; i < 50; i += 1) all.set(chunk, i * chunk.length);
    const blob = new Blob([all]);
    expect(blob.size).toBe(50 * 1024 * 1024);
    expect(await sha256Hex(blob)).toBe(await reference(all));
  }, 60_000);

  it("never takes a slice larger than the bound, whatever the caller asks for", async () => {
    const data = bytes(3 * 1024 * 1024 + 7);
    const slice = vi.spyOn(Blob.prototype, "slice");
    // Asked for far more than the bound: the reader must clamp rather than take one 50 MiB bite.
    const digest = await sha256Hex(new Blob([data]), 64 * 1024 * 1024);
    const sizes = slice.mock.calls.map(([start, end]) => Number(end) - Number(start));
    slice.mockRestore();
    expect(Math.max(...sizes)).toBeLessThanOrEqual(MAX_DIGEST_CHUNK_BYTES);
    expect(digest).toBe(await reference(data));
  });
});
