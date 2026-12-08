import { lazy, type ComponentType } from "react";
import { createBrowserRouter } from "react-router";
import { buildRoutes, type PageName, type Pages } from "./routes";

/**
 * The pages, each in its own chunk: opening the workspace does not download the settings screens, and the landing page
 * does not download the review workspace. Every name below is the module's own export.
 */
export const loaders: Record<PageName, () => Promise<{ default: ComponentType }>> = {
  home: () => import("../pages/HomePage").then((m) => ({ default: m.HomePage })),
  login: () => import("../pages/LoginPage").then((m) => ({ default: m.LoginPage })),
  reset: () => import("../pages/ResetConfirmPage").then((m) => ({ default: m.ResetConfirmPage })),
  notFound: () => import("../pages/NotFoundPage").then((m) => ({ default: m.NotFoundPage })),
  workspaceHome: () => import("../pages/ProjectsPage").then((m) => ({ default: m.WorkspaceHomePage })),
  projectOverview: () => import("../pages/ProjectOverviewPage").then((m) => ({ default: m.ProjectOverviewPage })),
  projectSettings: () => import("../pages/ProjectSettingsPage").then((m) => ({ default: m.ProjectSettingsPage })),
  intake: () => import("../pages/GitHubIntakePage").then((m) => ({ default: m.GitHubIntakePage })),
  reviews: () => import("../pages/ReviewsPage").then((m) => ({ default: m.ReviewsPage })),
  reviewWorkspace: () => import("../pages/ReviewWorkspacePage").then((m) => ({ default: m.ReviewWorkspacePage })),
  findingsRedirect: () => import("../pages/FindingsRedirectPage").then((m) => ({ default: m.FindingsRedirectPage })),
  resultsRedirect: () => import("../pages/ResultsRedirectPage").then((m) => ({ default: m.ResultsRedirectPage })),
  findingDetail: () => import("../pages/FindingDetailPage").then((m) => ({ default: m.FindingDetailPage })),
  evidence: () => import("../pages/EvidencePage").then((m) => ({ default: m.EvidencePage })),
  coverage: () => import("../pages/CoveragePage").then((m) => ({ default: m.CoveragePage })),
  coverageRedirect: () => import("../pages/CoverageRedirectPage").then((m) => ({ default: m.CoverageRedirectPage })),
  scanDetail: () => import("../pages/ScanDetailPage").then((m) => ({ default: m.ScanDetailPage })),
  report: () => import("../pages/ReportPage").then((m) => ({ default: m.ReportPage })),
  profile: () => import("../pages/ProfilePage").then((m) => ({ default: m.ProfilePage })),
  settingsModels: () => import("../pages/settings/ModelsSection").then((m) => ({ default: m.ModelsSection })),
  settingsGitHub: () => import("../pages/settings/GitHubSection").then((m) => ({ default: m.GitHubSection })),
  settingsCodeSharing: () => import("../pages/settings/CodeSharingSection").then((m) => ({ default: m.CodeSharingSection })),
  settingsAppearance: () => import("../pages/settings/AppearanceSection").then((m) => ({ default: m.AppearanceSection })),
};

/**
 * The single route registry, built from `buildRoutes` in ./routes. Public: "/", "/login" and "/reset/confirm" (the
 * reset link carries its own token). Private: "/projects", "/projects/:projectId/overview", "/projects/:projectId/intake",
 * "/projects/:projectId/findings", "/projects/:projectId/scans/:scanId", "/settings". "/auth/*" and "/v1/*" are served by
 * the API, never by this router. Later development phases add routes here as their features are implemented.
 */
const pages = Object.fromEntries(
  Object.entries(loaders).map(([name, load]) => [name, lazy(load)]),
) as unknown as Pages;

export const routes = buildRoutes(pages);

export const createAppRouter = () => createBrowserRouter(routes);
