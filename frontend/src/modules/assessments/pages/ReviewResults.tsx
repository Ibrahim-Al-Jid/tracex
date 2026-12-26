import { ReportCoverage } from "../coverage/ReportCoverage";
import { FindingsSection } from "../findings/FindingsSection";
import type { TracexReport } from "../reports/api";
import { ModelUsageSummary, ReportSummary } from "../reports/ReportSummary";
import { ReportDeclaredObserved } from "../reports/ReportDeclaredObserved";

export function ReviewResults({ projectId, scanId, report }: { projectId: string; scanId: string; report: TracexReport }) {
  return (
    <>
      <ReportSummary projectId={projectId} scanId={scanId} report={report} />
      <ReportDeclaredObserved report={report} />
      <FindingsSection findings={report.findings} partial={report.partial} records={report.coverage.records} projectId={projectId} scanId={scanId} />
      <ReportCoverage report={report} />
      <ModelUsageSummary model={report.model} />
    </>
  );
}
