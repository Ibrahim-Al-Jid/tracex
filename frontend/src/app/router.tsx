import { lazy } from "react";
import { createBrowserRouter } from "react-router";
import { buildRoutes, type Pages } from "./routes";

/**
 * The pages, each in its own chunk: opening the workspace does not download the settings screens, and the landing page
 * does not download the review workspace. Every name below is the module's own export.
 */
const pages: Pages = {
  home: lazy(() => import("../pages/HomePage").then((m) => ({ default: m.HomePage }))),
  login: lazy(() => import("../pages/LoginPage").then((m) => ({ default: m.LoginPage }))),
  reset: lazy(() => import("../pages/ResetConfirmPage").then((m) => ({ default: m.ResetConfirmPage }))),
  notFound: lazy(() => import("../pages/NotFoundPage").then((m) => ({ default: m.NotFoundPage }))),
  projects: lazy(() => import("../pages/ProjectsPage").then((m) => ({ default: m.ProjectsPage }))),
  projectOverview: lazy(() => import("../pages/ProjectOverviewPage").then((m) => ({ default: m.ProjectOverviewPage }))),
  projectSettings: lazy(() => import("../pages/ProjectSettingsPage").then((m) => ({ default: m.ProjectSettingsPage }))),
  intake: lazy(() => import("../pages/GitHubIntakePage").then((m) => ({ default: m.GitHubIntakePage }))),
  reviews: lazy(() => import("../pages/ReviewsPage").then((m) => ({ default: m.ReviewsPage }))),
  reviewWorkspace: lazy(() => import("../pages/ReviewWorkspacePage").then((m) => ({ default: m.ReviewWorkspacePage }))),
  findingsRedirect: lazy(() => import("../pages/FindingsRedirectPage").then((m) => ({ default: m.FindingsRedirectPage }))),
  resultsRedirect: lazy(() => import("../pages/ResultsRedirectPage").then((m) => ({ default: m.ResultsRedirectPage }))),
  findingDetail: lazy(() => import("../pages/FindingDetailPage").then((m) => ({ default: m.FindingDetailPage }))),
  evidence: lazy(() => import("../pages/EvidencePage").then((m) => ({ default: m.EvidencePage }))),
  coverage: lazy(() => import("../pages/CoveragePage").then((m) => ({ default: m.CoveragePage }))),
  coverageRedirect: lazy(() => import("../pages/CoverageRedirectPage").then((m) => ({ default: m.CoverageRedirectPage }))),
  scanDetail: lazy(() => import("../pages/ScanDetailPage").then((m) => ({ default: m.ScanDetailPage }))),
  report: lazy(() => import("../pages/ReportPage").then((m) => ({ default: m.ReportPage }))),
  profile: lazy(() => import("../pages/ProfilePage").then((m) => ({ default: m.ProfilePage }))),
  settingsModels: lazy(() => import("../pages/settings/ModelsSection").then((m) => ({ default: m.ModelsSection }))),
  settingsCodeSharing: lazy(() => import("../pages/settings/CodeSharingSection").then((m) => ({ default: m.CodeSharingSection }))),
  settingsAppearance: lazy(() => import("../pages/settings/AppearanceSection").then((m) => ({ default: m.AppearanceSection }))),
};

/**
 * The single route registry, built from `buildRoutes` in ./routes. Public: "/", "/login" and "/reset/confirm" (the
 * reset link carries its own token). Private: "/projects", "/projects/:projectId/overview", "/projects/:projectId/intake",
 * "/projects/:projectId/findings", "/projects/:projectId/scans/:scanId", "/settings". "/auth/*" and "/v1/*" are served by
 * the API, never by this router. Later development phases add routes here as their features are implemented.
 */
export const routes = buildRoutes(pages);

export const createAppRouter = () => createBrowserRouter(routes);
