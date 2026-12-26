import { lazy, type ComponentType } from "react";
import { createBrowserRouter } from "react-router";
import { buildRoutes, type PageName, type Pages } from "./routes";

/**
 * The pages, each in its own chunk: opening the workspace does not download the settings screens, and the landing page
 * does not download the review workspace. Every name below is the module's own export.
 */
export const loaders: Record<PageName, () => Promise<{ default: ComponentType }>> = {
  home: () => import("../../modules/landing/pages/HomePage").then((m) => ({ default: m.HomePage })),
  login: () => import("../../modules/authentication/pages/LoginPage").then((m) => ({ default: m.LoginPage })),
  reset: () => import("../../modules/authentication/pages/ResetConfirmPage").then((m) => ({ default: m.ResetConfirmPage })),
  notFound: () => import("../../modules/landing/pages/NotFoundPage").then((m) => ({ default: m.NotFoundPage })),
  workspaceHome: () => import("../../modules/home/pages/WorkspaceHomePage").then((m) => ({ default: m.WorkspaceHomePage })),
  workspaceProjects: () => import("../../modules/projects/pages/ProjectsPage").then((m) => ({ default: m.ProjectsPage })),
  models: () => import("../../modules/models/pages/ModelsPage").then((m) => ({ default: m.ModelsPage })),
  projectOverview: () => import("../../modules/projects/pages/ProjectOverviewPage").then((m) => ({ default: m.ProjectOverviewPage })),
  projectSettings: () => import("../../modules/projects/pages/ProjectSettingsPage").then((m) => ({ default: m.ProjectSettingsPage })),
  intake: () => import("../../modules/intake/pages/GitHubIntakePage").then((m) => ({ default: m.GitHubIntakePage })),
  contract: () => import("../../modules/intake/pages/ContractPage").then((m) => ({ default: m.ContractPage })),
  reviews: () => import("../../modules/assessments/pages/ReviewsPage").then((m) => ({ default: m.ReviewsPage })),
  reviewWorkspace: () => import("../../modules/assessments/pages/ReviewWorkspacePage").then((m) => ({ default: m.ReviewWorkspacePage })),
  findingsRedirect: () => import("./compatibility/FindingsRedirectPage").then((m) => ({ default: m.FindingsRedirectPage })),
  resultsRedirect: () => import("./compatibility/ResultsRedirectPage").then((m) => ({ default: m.ResultsRedirectPage })),
  findingDetail: () => import("../../modules/assessments/pages/FindingDetailPage").then((m) => ({ default: m.FindingDetailPage })),
  evidence: () => import("../../modules/assessments/pages/EvidencePage").then((m) => ({ default: m.EvidencePage })),
  coverage: () => import("../../modules/assessments/pages/CoveragePage").then((m) => ({ default: m.CoveragePage })),
  coverageRedirect: () => import("./compatibility/CoverageRedirectPage").then((m) => ({ default: m.CoverageRedirectPage })),
  scanDetail: () => import("../../modules/assessments/pages/ScanDetailPage").then((m) => ({ default: m.ScanDetailPage })),
  report: () => import("./compatibility/ReportPage").then((m) => ({ default: m.ReportPage })),
  profile: () => import("../../modules/account/pages/ProfilePage").then((m) => ({ default: m.ProfilePage })),
  settingsModels: () => import("../../modules/models/pages/ModelsSection").then((m) => ({ default: m.ModelsSection })),
  settingsGitHub: () => import("../../modules/intake/pages/GitHubSection").then((m) => ({ default: m.GitHubSection })),
  settingsCodeSharing: () => import("../../modules/settings/pages/CodeSharingToggle").then((m) => ({ default: m.CodeSharingToggle })),
  settingsAppearance: () => import("../../modules/settings/pages/AppearanceSection").then((m) => ({ default: m.AppearanceSection })),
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

export const loadWorkspace = () => import("../layouts/AppLayout").then(({ AppLayout }) => ({ Component: AppLayout }));

export const routes = buildRoutes(pages, { lazy: loadWorkspace });

export const createAppRouter = () => createBrowserRouter(routes);
