import { Suspense, type ComponentType } from "react";
import { Navigate, type RouteObject } from "react-router";
import { RequireSession } from "../features/auth/session";
import { AppLayout } from "../layouts/AppLayout";
import { SettingsLayout } from "../pages/SettingsLayout";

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
  | "projects"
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
  | "settingsCodeSharing"
  | "settingsAppearance";

export type Pages = Record<PageName, ComponentType>;

/** A page waits behind its own boundary, so the rail and the header stay put while a screen arrives. */
function page(Component: ComponentType) {
  return (
    <Suspense fallback={<div className="p-6" aria-busy="true" />}>
      <Component />
    </Suspense>
  );
}

export function buildRoutes(pages: Pages): RouteObject[] {
  return [
    { path: "/", element: page(pages.home) },
    { path: "/login", element: page(pages.login) },
    { path: "/reset/confirm", element: page(pages.reset) },
    {
      element: <RequireSession />,
      children: [
        {
          element: <AppLayout />,
          children: [
            { path: "/projects", element: page(pages.projects) },
            { path: "/projects/:projectId", element: <Navigate to="overview" replace /> },
            { path: "/projects/:projectId/overview", element: page(pages.projectOverview) },
            { path: "/projects/:projectId/settings", element: page(pages.projectSettings) },
            { path: "/projects/:projectId/intake", element: page(pages.intake) },
            { path: "/projects/:projectId/reviews", element: page(pages.reviews) },
            { path: "/projects/:projectId/reviews/:scanId", element: page(pages.reviewWorkspace) },
            { path: "/projects/:projectId/findings", element: page(pages.findingsRedirect) },
            { path: "/projects/:projectId/results", element: page(pages.resultsRedirect) },
            { path: "/projects/:projectId/findings/:findingId", element: page(pages.findingDetail) },
            { path: "/projects/:projectId/evidence", element: page(pages.evidence) },
            { path: "/projects/:projectId/coverage", element: page(pages.coverage) },
            // The old name, kept so a link or a bookmark still lands somewhere true.
            { path: "/projects/:projectId/inventory", element: page(pages.coverageRedirect) },
            { path: "/projects/:projectId/scans/:scanId", element: page(pages.scanDetail) },
            { path: "/projects/:projectId/scans/:scanId/report", element: page(pages.report) },
            { path: "/profile", element: page(pages.profile) },
            {
              path: "/settings",
              element: <SettingsLayout />,
              children: [
                { index: true, element: <Navigate to="models" replace /> },
                { path: "models", element: page(pages.settingsModels) },
                { path: "code-sharing", element: page(pages.settingsCodeSharing) },
                { path: "appearance", element: page(pages.settingsAppearance) },
              ],
            },
          ],
        },
      ],
    },
    { path: "*", element: page(pages.notFound) },
  ];
}
