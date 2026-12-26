import { Suspense, type ComponentType } from "react";
import { Navigate, Outlet, useLocation, useParams, type RouteObject } from "react-router";
import { RequireSession } from "../../modules/authentication";
import { SettingsLayout } from "../layouts/SettingsLayout";
import { RouteTransition } from "../layouts/RouteTransition";
import { PublicTitle } from "./PageTitle";
import { RouteError } from "./RouteError";

/**
 * The route tree, defined once. It is built from a map of pages rather than from imports, so the same tree can be
 * built two ways: with the pages loaded on demand (what ships) and with them already loaded (what the unit tests use,
 * where a screen has to be readable the moment it is rendered). One tree means a route cannot exist in one build and
 * not the other.
 */
export type PageName =
  | "home"
  | "login"
  | "reset"
  | "notFound"
  | "workspaceHome"
  | "workspaceProjects"
  | "models"
  | "projectOverview"
  | "projectSettings"
  | "intake"
  | "contract"
  | "reviews"
  | "reviewWorkspace"
  | "findingsRedirect"
  | "resultsRedirect"
  | "findingDetail"
  | "evidence"
  | "coverage"
  | "coverageRedirect"
  | "scanDetail"
  | "report"
  | "profile"
  | "settingsModels"
  | "settingsGitHub"
  | "settingsCodeSharing"
  | "settingsAppearance";

export type Pages = Record<PageName, ComponentType>;

/**
 * A page waits behind its own boundary, so the rail and the header stay put while a screen arrives. Inside that
 * boundary sits the route transition: the page moves when the page arrives, not when the address changes, so a screen
 * that has to be fetched first does not animate a placeholder and then sit still.
 */
function page(Component: ComponentType, { transition = false }: { transition?: boolean } = {}) {
  return (
    <Suspense fallback={<div className="p-6" aria-busy="true" />}>
      {transition ? (
        <RouteTransition>
          <Component />
        </RouteTransition>
      ) : (
        <Component />
      )}
    </Suspense>
  );
}

/**
 * The title every address gets before the session gate: the public pages, and the not-found page. The screens behind
 * the gate name themselves, because a project screen's title carries the project's name.
 */
function PublicTitleBoundary() {
  return (
    <>
      <PublicTitle />
      <Outlet />
    </>
  );
}

function LegacyProjects() {
  const { search } = useLocation();
  return <Navigate to={`/home${search}`} replace />;
}

/**
 * The archive uploader's old address. `/input` was one of two live addresses for the intake page, and the page shows a
 * different screen on each: the uploader at this one, the GitHub importer at `/intake`. The uploader now has its own
 * address under the page, and this one redirects to it.
 *
 * In production the redirect is the host's: `frontend/nginx.conf` answers 301 for this path, so a bookmark, a crawler or
 * a link checker is moved permanently without loading the bundle. This component is the same move for the dev server
 * and for in-app history, where no host rule runs. The search string travels with it either way: the screen reads it
 * (`github_error`, `github_connection`), so dropping it would land a connection callback on a page that cannot say what
 * happened.
 */
function LegacyIntake() {
  const { search } = useLocation();
  const { projectId } = useParams();
  // The address is built from the parameter rather than as a relative target: this route's path is absolute, so a
  // relative one resolves against the layout above it and lands on `/intake`, which is not a project screen at all.
  return <Navigate to={`/projects/${projectId}/intake/source${search}`} replace />;
}

export function buildRoutes(pages: Pages, workspace: Pick<RouteObject, "element" | "lazy">): RouteObject[] {
  return [
    {
      element: <PublicTitleBoundary />,
      children: [
    // The public pages are chunks of their own: a landing page whose script never arrives is a blank screen unless the
    // route has somewhere to fail to.
    { path: "/", element: page(pages.home), errorElement: <RouteError shellKept={false} /> },
    { path: "/login", element: page(pages.login), errorElement: <RouteError shellKept={false} /> },
    { path: "/reset/confirm", element: page(pages.reset), errorElement: <RouteError shellKept={false} /> },
    {
      element: <RequireSession />,
      // The last resort: this one catches a failure in the session gate or in the layout itself, where there is no shell
      // left to keep, so its copy says so rather than promising a workspace that is not there.
      errorElement: <RouteError shellKept={false} />,
      hydrateFallbackElement: <p role="status">Loading…</p>,
      children: [
        {
          ...workspace,
          // A page error is caught below the layout, so the rail, the header and the way back survive it.
          children: [
            {
              errorElement: <RouteError />,
              children: [
                { path: "/home", element: page(pages.workspaceHome, { transition: true }) },
                { path: "/home/projects", element: page(pages.workspaceProjects, { transition: true }) },
                { path: "/models", element: page(pages.models, { transition: true }) },
                { path: "/projects", element: <LegacyProjects /> },
                { path: "/projects/:projectId", element: <Navigate to="overview" replace /> },
                { path: "/projects/:projectId/overview", element: page(pages.projectOverview, { transition: true }) },
                { path: "/projects/:projectId/settings", element: page(pages.projectSettings, { transition: true }) },
                { path: "/projects/:projectId/intake", element: page(pages.intake, { transition: true }) },
                { path: "/projects/:projectId/intake/source", element: page(pages.intake, { transition: true }) },
                // The contract importer and the three intake statements, each its own tab beside the source uploader and
                // the GitHub importer. Same page component: the tab is chosen from the address, so no second page
                // entry is needed.
                { path: "/projects/:projectId/intake/contract", element: page(pages.intake, { transition: true }) },
                { path: "/projects/:projectId/intake/observations", element: page(pages.intake, { transition: true }) },
                { path: "/projects/:projectId/intake/policies", element: page(pages.intake, { transition: true }) },
                { path: "/projects/:projectId/intake/links", element: page(pages.intake, { transition: true }) },
                { path: "/projects/:projectId/input", element: <LegacyIntake /> },
                { path: "/projects/:projectId/assets/:assetId/contract", element: page(pages.contract, { transition: true }) },
                // Canonical result addresses: the review workspace at /reviews/:scanId holds the findings, the
                // evidence, the coverage and the exports; /evidence, /coverage, /findings/:findingId and
                // /scans/:scanId are pages in their own right.
                //
                // Compatibility addresses, each a redirect component in ./compatibility and kept only so an old link
                // lands somewhere true: /findings and /results go to the newest review (or the review a link names),
                // /scans/:scanId/report goes to the review workspace, and /inventory goes to /coverage.
                { path: "/projects/:projectId/reviews", element: page(pages.reviews, { transition: true }) },
                { path: "/projects/:projectId/reviews/:scanId", element: page(pages.reviewWorkspace, { transition: true }) },
                { path: "/projects/:projectId/findings", element: page(pages.findingsRedirect, { transition: true }) },
                { path: "/projects/:projectId/results", element: page(pages.resultsRedirect, { transition: true }) },
                { path: "/projects/:projectId/findings/:findingId", element: page(pages.findingDetail, { transition: true }) },
                { path: "/projects/:projectId/evidence", element: page(pages.evidence, { transition: true }) },
                { path: "/projects/:projectId/coverage", element: page(pages.coverage, { transition: true }) },
                // The old name, kept so a link or a bookmark still lands somewhere true.
                { path: "/projects/:projectId/inventory", element: page(pages.coverageRedirect, { transition: true }) },
                { path: "/projects/:projectId/scans/:scanId", element: page(pages.scanDetail, { transition: true }) },
                { path: "/projects/:projectId/scans/:scanId/report", element: page(pages.report, { transition: true }) },
                { path: "/profile", element: page(pages.profile, { transition: true }) },
                {
                  path: "/settings",
                  element: <SettingsLayout />,
                  errorElement: <RouteError />,
                  children: [
                    { index: true, element: <Navigate to="models" replace /> },
                    { path: "models", element: page(pages.settingsModels, { transition: true }) },
                    { path: "github", element: page(pages.settingsGitHub, { transition: true }) },
                    { path: "code-sharing", element: page(pages.settingsCodeSharing, { transition: true }) },
                    { path: "appearance", element: page(pages.settingsAppearance, { transition: true }) },
                  ],
                },
              ],
            },
          ],
        },
      ],
    },
    { path: "*", element: page(pages.notFound), errorElement: <RouteError shellKept={false} /> },
      ],
    },
  ];
}
