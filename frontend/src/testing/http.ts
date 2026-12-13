/**
 * A `Response` carrying `body` as JSON, for tests that stub `fetch`. A 204 has no body by definition, so the status
 * decides and the caller does not have to remember which of its cases returns nothing.
 */
export const json = (status: number, body: unknown) =>
  new Response(status === 204 ? null : JSON.stringify(body), { status });

/** The archive limit the account response carries, as a byte count. */
export const MIB = 1024 * 1024;

/**
 * The account response, with the archive limit the server enforces spelled out, so a test can serve a limit other than
 * the deployed one and prove the screen reads it rather than holding its own copy.
 */
export const accountBody = (zipMaxCompressedBytes: number = 50 * MIB) => ({
  id: "acc-1",
  name: "Ibrahim",
  email: "i@example.com",
  avatar_url: null,
  username: "ibrahim",
  created_at: "2026-12-01T00:00:00Z",
  default_model: null,
  zip_max_compressed_bytes: zipMaxCompressedBytes,
});
