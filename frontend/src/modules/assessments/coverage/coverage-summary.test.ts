import { coverageSentence, findingsSentence, noFindingsOutcome } from "./coverage-summary";
import type { CoverageRecord } from "../reports/api";

/** A coverage record for a state the contract names. The parameter is the generated union, not a string, so a typo or a
 *  state the contract drops is a compile error at the call site rather than a fixture that quietly stopped describing
 *  the record. */
const rec = (state: CoverageRecord["state"]): CoverageRecord => ({
  check_id: `C-${state}`, state, reason: null, eligible_count: 1, reviewed_count: 1,
});

/** The one fixture that stands outside the contract on purpose: the sentence has to report a state this build has no
 *  words for by its own name, and no value the union contains can prove that. The cast is the whole of the exception and
 *  it lives here, so the escape from the union is one named call rather than something any fixture can do. */
const recUnlistedState = (state: string): CoverageRecord => ({
  check_id: `C-${state}`, state: state as CoverageRecord["state"], reason: null, eligible_count: 1, reviewed_count: 1,
});

describe("coverage sentence", () => {
  it("says what ran and what did not, in the record's own terms", () => {
    const six = [rec("executed"), rec("executed"), rec("executed"), rec("executed"), rec("executed"), rec("skipped")];
    expect(coverageSentence(six)).toBe("5 checks executed, 1 check skipped. Completion is not a coverage guarantee.");
  });

  it("keeps failures and unsupported checks visible instead of folding them into success", () => {
    expect(coverageSentence([rec("executed"), rec("failed"), rec("unsupported")])).toBe(
      "1 check executed, 1 check failed, 1 check unsupported. Completion is not a coverage guarantee.",
    );
  });

  it("does not claim a guarantee when every check ran", () => {
    expect(coverageSentence([rec("executed"), rec("executed")])).toBe("2 checks executed. Every registered check ran.");
  });

  it("says so when the record carries no outcome at all, rather than implying success", () => {
    expect(coverageSentence([])).toBe("No check outcomes were recorded for this review.");
  });

  it("reports a state this build has no words for by its own name", () => {
    expect(coverageSentence([recUnlistedState("deferred_by_policy")])).toContain("1 check deferred_by_policy");
  });
});

describe("findings sentence", () => {
  it("keeps the total and the needs-review subset apart", () => {
    expect(findingsSentence(3, 2)).toBe("3 findings, 2 need review");
    expect(findingsSentence(1, 0)).toBe("1 finding, none need review");
    expect(findingsSentence(0, 0)).toBe("No findings");
  });
});

describe("no findings", () => {
  it("is only clear news when the run finished and every check ran", () => {
    const out = noFindingsOutcome(false, [rec("executed"), rec("executed")]);
    expect(out.clear).toBe(true);
    expect(out.text).toBe("No findings. Every registered check ran and none reported an issue.");
  });

  it("does not let a partial run read as a clean result", () => {
    const out = noFindingsOutcome(true, [rec("executed"), rec("skipped")]);
    expect(out.clear).toBe(false);
    expect(out.text).toContain("this run is partial");
  });

  it("does not claim a clean result when no check outcome was recorded at all", () => {
    const out = noFindingsOutcome(false, []);
    expect(out.clear).toBe(false);
    expect(out.text).toContain("nothing here says the code was checked");
    // The same file's coverage sentence agrees: an empty record is not a pass.
    expect(coverageSentence([])).toBe("No check outcomes were recorded for this review.");
  });

  it("says which checks did not run when the run finished short of its own scope", () => {
    const out = noFindingsOutcome(false, [rec("executed"), rec("skipped"), rec("unsupported")]);
    expect(out.clear).toBe(false);
    expect(out.text).toBe("No findings. 2 checks did not run, so this is not a clean bill of health; the coverage below says which and why.");
  });
});
