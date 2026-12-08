import { useMemo } from "react";
import { newestReview, reviewLabel } from "../../modules/assessments/history/ReviewSelector";
import { useFindings } from "../../modules/assessments/findings/hooks";
import { useProjects } from "../../modules/projects/hooks";
import { useReport } from "../../modules/assessments/reports/hooks";
import { checkLabel, ruleTitle } from "../../modules/assessments/findings/rule-names";
import { useScans } from "../../modules/assessments/execution/hooks";
import { deriveCheckCoverage } from "../../modules/assessments/coverage/inventory-extras";
import { useInventory } from "../../modules/intake/archive/hooks";

export type CommandItem = { id: string; group: string; label: string; hint: string; to: string };

export function useCommandItems(projectId: string): CommandItem[] {
  const projects = useProjects();
  const scans = useScans(projectId);
  const scanId = newestReview(scans.data?.items ?? [])?.scan_id ?? "";
  const findings = useFindings(projectId, scanId);
  const report = useReport(projectId, scanId);
  const inventory = useInventory(projectId, report.data?.artifact_version_id ?? "");

  return useMemo(() => {
    const reviews: CommandItem[] = (scans.data?.items ?? []).map((scan, i) => ({
      id: `review-${scan.scan_id}`,
      group: "Reviews",
      label: reviewLabel(scan, i),
      hint: "",
      to: `/projects/${projectId}/reviews/${scan.scan_id}`,
    }));
    const found: CommandItem[] = (findings.data?.pages.flatMap((page) => page.items) ?? []).map((f) => ({
      id: `finding-${f.finding_id}`,
      group: "Findings",
      label: ruleTitle(f.weakness_id) ?? f.weakness_id,
      hint: `${f.priority} · ${f.severity}`,
      to: `/projects/${projectId}/findings/${f.finding_id}?review=${scanId}`,
    }));
    // Files and checks have no screen of their own: both are read on the coverage screen of the review that read them.
    const coverage = `/projects/${projectId}/coverage?review=${scanId}`;
    const files = inventory.data?.pages.flatMap((page) => page.items) ?? [];
    const fileItems: CommandItem[] = files.map((f) => ({
      id: `file-${f.path}`,
      group: "Files",
      label: f.path,
      hint: f.language ?? "",
      to: coverage,
    }));
    const checks: CommandItem[] = deriveCheckCoverage(files).map((c) => ({
      id: `check-${c.checkId}`,
      group: "Checks",
      label: checkLabel(c.checkId),
      hint: c.paths.length === 1 ? "1 file" : `${c.paths.length} files`,
      to: coverage,
    }));
    const projectItems: CommandItem[] = (projects.data?.items ?? []).map((project) => ({
      id: `project-${project.id}`,
      group: "Projects",
      label: project.name,
      hint: project.state,
      to: `/projects/${project.id}/overview`,
    }));
    return [...projectItems, ...reviews, ...found, ...fileItems, ...checks];
  }, [projects.data, scans.data, findings.data, inventory.data, projectId, scanId]);
}
