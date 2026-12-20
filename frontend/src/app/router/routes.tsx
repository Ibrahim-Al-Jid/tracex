import { Suspense, type ComponentType } from "react";
import { Navigate, useLocation, type RouteObject } from "react-router";
import { RequireSession } from "../../modules/authentication";
import { SettingsLayout } from "../layouts/SettingsLayout";
import { RouteTransition } from "../layouts/RouteTransition";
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

function LegacyProjects() {
  const { search } = useLocation();
  return <Navigate to={`/home${search}`} replace />;
}

export function buildRoutes(pages: Pages, workspace: Pick<RouteObject, "element" | "lazy">): RouteObject[] {
  return [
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
                // The old name, kept so a link or a bookmark still lands somewhere true: one screen, one address.
                { path: "/projects/:projectId/input", element: <Navigate to="../intake" replace /> },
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
  ];
}
