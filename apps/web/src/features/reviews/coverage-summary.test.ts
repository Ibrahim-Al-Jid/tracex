import { coverageSentence, findingsSentence } from "./coverage-summary";

const rec = (state: string) => ({ check_id: `C-${state}`, state, reason: null, eligible_count: 1, reviewed_count: 1 });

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
    expect(coverageSentence([rec("deferred_by_policy")])).toContain("1 check deferred_by_policy");
  });
});

describe("findings sentence", () => {
  it("keeps the total and the needs-review subset apart", () => {
    expect(findingsSentence(3, 2)).toBe("3 findings, 2 need review");
    expect(findingsSentence(1, 0)).toBe("1 finding, none need review");
    expect(findingsSentence(0, 0)).toBe("No findings");
  });
});
