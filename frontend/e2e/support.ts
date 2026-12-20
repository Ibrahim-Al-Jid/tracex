/**
 * What every browser spec needs and none of them should restate: the shape Playwright fulfils a route with.
 *
 * It lived as a copy in each spec file, which is how one of them ends up answering 204 with the body "null" and
 * another answering it with an empty string - the difference between a test that proves a no-content route and one
 * that quietly proves nothing. A 204 carries no body by definition, so the status decides here.
 */
export const json = (status: number, body: unknown) => ({
  status,
  contentType: "application/json",
  body: status === 204 ? "" : JSON.stringify(body),
});

/**
 * The project's artifact list, whatever query it carries.
 *
 * The intake screen asks for `?limit=1&order=newest`, and a glob that ends at `/artifacts` does not match a URL with a
 * query string, so a spec using one would answer the request with nothing and the screen would sit loading. Testing the
 * path answers the list in any query shape and still tells it apart from `/artifacts/:id/inventory`.
 */
export const artifactsList = (url: URL) => url.pathname.endsWith("/artifacts");
