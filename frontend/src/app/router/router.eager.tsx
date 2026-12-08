import { createMemoryRouter } from "react-router";
import { AppLayout } from "../layouts/AppLayout";
import { CoveragePage } from "../../modules/assessments/coverage/CoveragePage";
import { CoverageRedirectPage } from "./compatibility/CoverageRedirectPage";
import { EvidencePage } from "../../modules/assessments/evidence/EvidencePage";
import { FindingDetailPage } from "../../modules/assessments/findings/FindingDetailPage";
import { FindingsRedirectPage } from "./compatibility/FindingsRedirectPage";
import { GitHubIntakePage } from "../../modules/intake/github/GitHubIntakePage";
import { HomePage } from "../../modules/landing/pages/HomePage";
import { LoginPage } from "../../modules/authentication/pages/LoginPage";
import { NotFoundPage } from "./NotFoundPage";
import { ProfilePage } from "../../modules/account/pages/ProfilePage";
import { ProjectOverviewPage } from "../../modules/projects/pages/ProjectOverviewPage";
import { ProjectSettingsPage } from "../../modules/projects/pages/ProjectSettingsPage";
import { WorkspaceHomePage } from "../../modules/home/pages/WorkspaceHomePage";
import { ProjectsPage } from "../../modules/projects/pages/ProjectsPage";
import { ModelsPage } from "../../modules/models/pages/ModelsPage";
import { ReportPage } from "./compatibility/ReportPage";
import { ResetConfirmPage } from "../../modules/authentication/pages/ResetConfirmPage";
import { ResultsRedirectPage } from "./compatibility/ResultsRedirectPage";
import { ReviewWorkspacePage } from "../../modules/assessments/pages/ReviewWorkspacePage";
import { ReviewsPage } from "../../modules/assessments/history/ReviewsPage";
import { ScanDetailPage } from "../../modules/assessments/execution/ScanDetailPage";
import { AppearanceSection } from "../../modules/settings/pages/AppearanceSection";
import { CodeSharingSection } from "../../modules/settings/privacy/CodeSharingSection";
import { GitHubSection } from "../../modules/intake/github/GitHubSection";
import { ModelsSection } from "../../modules/models/pages/ModelsSection";
import { buildRoutes, type Pages } from "./routes";

/**
 * The same route tree with the pages already loaded, for the unit tests. They render a screen and read it in the same
 * turn, which a chunk boundary would interrupt; the shipped router in ./router is the one that splits. This map and
 * that one are both `Pages`, so a page cannot be in one tree and missing from the other.
 */
export const testPages: Pages = {
  home: HomePage,
  login: LoginPage,
  reset: ResetConfirmPage,
  notFound: NotFoundPage,
  workspaceHome: WorkspaceHomePage,
  workspaceProjects: ProjectsPage,
  models: ModelsPage,
  projectOverview: ProjectOverviewPage,
  projectSettings: ProjectSettingsPage,
  intake: GitHubIntakePage,
  reviews: ReviewsPage,
  reviewWorkspace: ReviewWorkspacePage,
  findingsRedirect: FindingsRedirectPage,
  resultsRedirect: ResultsRedirectPage,
  findingDetail: FindingDetailPage,
  evidence: EvidencePage,
  coverage: CoveragePage,
  coverageRedirect: CoverageRedirectPage,
  scanDetail: ScanDetailPage,
  report: ReportPage,
  profile: ProfilePage,
  settingsModels: ModelsSection,
  settingsGitHub: GitHubSection,
  settingsCodeSharing: CodeSharingSection,
  settingsAppearance: AppearanceSection,
};

export const testRoutes = buildRoutes(testPages, { element: <AppLayout /> });
export const createTestRouter = (initial: string) => createMemoryRouter(testRoutes, { initialEntries: [initial] });
