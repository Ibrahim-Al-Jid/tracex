/**
 * A `Response` carrying `body` as JSON, for tests that stub `fetch`. A 204 has no body by definition, so the status
 * decides and the caller does not have to remember which of its cases returns nothing.
 */
export const json = (status: number, body: unknown) =>
  new Response(status === 204 ? null : JSON.stringify(body), { status });
