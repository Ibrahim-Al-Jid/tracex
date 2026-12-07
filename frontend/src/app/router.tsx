import { createBrowserRouter, createMemoryRouter, Navigate, type RouteObject } from "react-router";
import { RequireSession } from "../features/auth/session";
import { AppLayout } from "../layouts/AppLayout";
import { FindingDetailPage } from "../pages/FindingDetailPage";
import { EvidencePage } from "../pages/EvidencePage";
import { FindingsRedirectPage } from "../pages/FindingsRedirectPage";
import { ResultsRedirectPage } from "../pages/ResultsRedirectPage";
import { GitHubIntakePage } from "../pages/GitHubIntakePage";
import { HomePage } from "../pages/HomePage";
import { LoginPage } from "../pages/LoginPage";
import { CoveragePage } from "../pages/CoveragePage";
import { CoverageRedirectPage } from "../pages/CoverageRedirectPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { ProfilePage } from "../pages/ProfilePage";
import { SettingsLayout } from "../pages/SettingsLayout";
import { AppearanceSection } from "../pages/settings/AppearanceSection";
import { CodeSharingSection } from "../pages/settings/CodeSharingSection";
import { ModelsSection } from "../pages/settings/ModelsSection";
import { ProjectOverviewPage } from "../pages/ProjectOverviewPage";
import { ProjectSettingsPage } from "../pages/ProjectSettingsPage";
import { ProjectsPage } from "../pages/ProjectsPage";
import { ResetConfirmPage } from "../pages/ResetConfirmPage";
import { ReviewWorkspacePage } from "../pages/ReviewWorkspacePage";
import { ReviewsPage } from "../pages/ReviewsPage";
import { ReportPage } from "../pages/ReportPage";
import { ScanDetailPage } from "../pages/ScanDetailPage";

/**
 * The single route registry. Public: "/", "/login" and "/reset/confirm" (the reset link carries its own token). Private: "/projects", "/projects/:projectId/overview",
 * "/projects/:projectId/intake", "/projects/:projectId/findings", "/projects/:projectId/scans/:scanId", "/settings".
 * "/auth/*" and "/v1/*" are served by the API, never by this router. Later development phases add routes here as their features are implemented.
 */
export const routes: RouteObject[] = [
  { path: "/", element: <HomePage /> },
  { path: "/login", element: <LoginPage /> },
  { path: "/reset/confirm", element: <ResetConfirmPage /> },
  {
    element: <RequireSession />,
    children: [
      {
        element: <AppLayout />,
        children: [
          { path: "/projects", element: <ProjectsPage /> },
          { path: "/projects/:projectId", element: <Navigate to="overview" replace /> },
          { path: "/projects/:projectId/overview", element: <ProjectOverviewPage /> },
          { path: "/projects/:projectId/settings", element: <ProjectSettingsPage /> },
          { path: "/projects/:projectId/intake", element: <GitHubIntakePage /> },
          { path: "/projects/:projectId/reviews", element: <ReviewsPage /> },
          { path: "/projects/:projectId/reviews/:scanId", element: <ReviewWorkspacePage /> },
          { path: "/projects/:projectId/findings", element: <FindingsRedirectPage /> },
          { path: "/projects/:projectId/results", element: <ResultsRedirectPage /> },
          { path: "/projects/:projectId/findings/:findingId", element: <FindingDetailPage /> },
          { path: "/projects/:projectId/evidence", element: <EvidencePage /> },
          { path: "/projects/:projectId/coverage", element: <CoveragePage /> },
          // The old name, kept so a link or a bookmark still lands somewhere true.
          { path: "/projects/:projectId/inventory", element: <CoverageRedirectPage /> },
          { path: "/projects/:projectId/scans/:scanId", element: <ScanDetailPage /> },
          { path: "/projects/:projectId/scans/:scanId/report", element: <ReportPage /> },
          { path: "/profile", element: <ProfilePage /> },
          {
            path: "/settings",
            element: <SettingsLayout />,
            children: [
              { index: true, element: <Navigate to="models" replace /> },
              { path: "models", element: <ModelsSection /> },
              { path: "code-sharing", element: <CodeSharingSection /> },
              { path: "appearance", element: <AppearanceSection /> },
            ],
          },
        ],
      },
    ],
  },
  { path: "*", element: <NotFoundPage /> },
];

export const createAppRouter = () => createBrowserRouter(routes);
export const createTestRouter = (initial: string) => createMemoryRouter(routes, { initialEntries: [initial] });
