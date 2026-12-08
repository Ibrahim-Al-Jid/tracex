import { createMemoryRouter } from "react-router";
import { CoveragePage } from "../pages/CoveragePage";
import { CoverageRedirectPage } from "../pages/CoverageRedirectPage";
import { EvidencePage } from "../pages/EvidencePage";
import { FindingDetailPage } from "../pages/FindingDetailPage";
import { FindingsRedirectPage } from "../pages/FindingsRedirectPage";
import { GitHubIntakePage } from "../pages/GitHubIntakePage";
import { HomePage } from "../pages/HomePage";
import { LoginPage } from "../pages/LoginPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { ProfilePage } from "../pages/ProfilePage";
import { ProjectOverviewPage } from "../pages/ProjectOverviewPage";
import { ProjectSettingsPage } from "../pages/ProjectSettingsPage";
import { WorkspaceHomePage } from "../pages/ProjectsPage";
import { ReportPage } from "../pages/ReportPage";
import { ResetConfirmPage } from "../pages/ResetConfirmPage";
import { ResultsRedirectPage } from "../pages/ResultsRedirectPage";
import { ReviewWorkspacePage } from "../pages/ReviewWorkspacePage";
import { ReviewsPage } from "../pages/ReviewsPage";
import { ScanDetailPage } from "../pages/ScanDetailPage";
import { AppearanceSection } from "../pages/settings/AppearanceSection";
import { CodeSharingSection } from "../pages/settings/CodeSharingSection";
import { GitHubSection } from "../pages/settings/GitHubSection";
import { ModelsSection } from "../pages/settings/ModelsSection";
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

export const testRoutes = buildRoutes(testPages);
export const createTestRouter = (initial: string) => createMemoryRouter(testRoutes, { initialEntries: [initial] });
