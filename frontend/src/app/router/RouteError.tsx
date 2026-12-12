// A screen that throws, or a chunk that will not load, used to leave the workspace blank with nothing said. This is the
// route's own answer: what failed, the server's reference when there is one, and the one action that can help. It sits on
// the route rather than inside a page, so the rail and the header stay where they are and the reader is not thrown out
// of the workspace by a single broken screen.
import { useRouteError } from "react-router";
import { describeBoundaryError } from "../../shared/utilities/errors";
import { Button } from "../../shared/ui/forms/button";
import { ErrorNotice } from "../../shared/ui/feedback/error-notice";

/**
 * `shellKept` says whether the workspace around the page survived. Below the layout it did, and the reader can navigate
 * away; at the root, or when the shell itself failed, it did not, and the copy must not promise something that is gone.
 */
export function RouteError({ shellKept = true }: { shellKept?: boolean }) {
  const error = useRouteError();
  // Only a message written to be read, or the server's own. A runtime string such as a failed dynamic import carries a
  // module path and a host, so it is logged here and generalised on the screen.
  const { message, reference } = describeBoundaryError(error);
  if (reference === null) console.error("A route failed to render", error);
  return (
    <section aria-labelledby="route-error-h" className="mx-auto mt-6 max-w-2xl px-4 py-6">
      <h1 id="route-error-h" className="text-lg font-semibold text-fg">
        {shellKept ? "This screen could not be shown" : "TraceX could not open this page"}
      </h1>
      <p className="mt-1 text-sm text-fg-muted">
        {shellKept
          ? "The rest of the workspace is still here, so you can go back or open another screen. Reloading is usually enough."
          : "The page did not load, and the workspace around it did not either. Reloading is the first thing to try."}
      </p>
      <ErrorNotice variant="banner" className="mt-3" message={message} />
      {reference !== null && (
        <p className="mt-2 text-xs text-fg-subtle">Reference <span className="font-mono break-all">{reference}</span></p>
      )}
      <Button className="mt-4" size="sm" variant="outline" onClick={() => window.location.reload()}>
        Reload the page
      </Button>
    </section>
  );
}
