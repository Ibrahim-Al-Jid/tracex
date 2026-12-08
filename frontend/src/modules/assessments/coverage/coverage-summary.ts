/**
 * What a review actually covered, in one sentence, from the recorded outcomes and nothing else. Counts of findings and
 * of file rows are navigation aids; this says what ran and what did not, so a finished review cannot be read as
 * "everything was checked".
 */
import type { CoverageRecord } from "../../../shared/api/client";

const STATE_WORDS: Record<string, string> = {
  executed: "executed",
  skipped: "skipped",
  failed: "failed",
  unsupported: "unsupported",
  not_applicable: "not applicable",
  budget_limited: "stopped at the budget",
};

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** "6 checks executed, 1 skipped" - only the states the record actually carries, in a fixed order. */
export function coverageSentence(records: readonly CoverageRecord[]): string {
  if (records.length === 0) return "No check outcomes were recorded for this review.";

  const order = ["executed", "skipped", "failed", "unsupported", "not_applicable", "budget_limited"];
  const counts = new Map<string, number>();
  for (const r of records) counts.set(r.state, (counts.get(r.state) ?? 0) + 1);

  const parts: string[] = [];
  for (const state of order) {
    const n = counts.get(state) ?? 0;
    if (n > 0) parts.push(`${plural(n, "check", "checks")} ${STATE_WORDS[state] ?? state}`);
  }
  // A state this build has no words for is still reported, by its own name, rather than dropped from the sentence.
  for (const [state, n] of counts) {
    if (!order.includes(state)) parts.push(`${plural(n, "check", "checks")} ${state}`);
  }

  const notExecuted = records.filter((r) => r.state !== "executed").length;
  const tail = notExecuted === 0 ? "Every registered check ran." : "Completion is not a coverage guarantee.";
  return `${parts.join(", ")}. ${tail}`;
}

/** "3 findings, 2 need review" - the two numbers a reader acts on, kept apart. */
export function findingsSentence(total: number, needsReview: number): string {
  const found = total === 1 ? "1 finding" : `${total} findings`;
  if (total === 0) return "No findings";
  return needsReview === 0 ? `${found}, none need review` : `${found}, ${needsReview} need review`;
}

/**
 * What a run with no findings actually means. An empty findings list is only good news when the run finished and every
 * registered check ran; otherwise it is an unfinished result, and the screen has to say so in those words.
 */
export interface NoFindingsOutcome {
  text: string;
  /** True only when the run finished and every registered check ran: the one case where "no findings" is the answer. */
  clear: boolean;
}

export function noFindingsOutcome(partial: boolean, records: readonly CoverageRecord[]): NoFindingsOutcome {
  // No recorded outcome is not evidence of a clean run: nothing here says a check ever ran.
  if (records.length === 0) {
    return {
      text: "No findings, and no check outcomes were recorded for this review, so nothing here says the code was checked. Read this as unknown, not as clear.",
      clear: false,
    };
  }
  const notRun = records.filter((r) => r.state !== "executed").length;
  if (partial) {
    return {
      text: "No findings, but this run is partial: at least one registered check did not run. Read the coverage below before treating this as clear.",
      clear: false,
    };
  }
  if (notRun > 0) {
    return {
      text: `No findings. ${plural(notRun, "check", "checks")} did not run, so this is not a clean bill of health; the coverage below says which and why.`,
      clear: false,
    };
  }
  return { text: "No findings. Every registered check ran and none reported an issue.", clear: true };
}
