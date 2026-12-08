import { checkLabel, checkTitle, codeAsLabel, ruleMeaning, ruleTitle } from "./rule-names";

describe("rule names", () => {
  it("names the weaknesses a finding can carry, with their meaning", () => {
    expect(ruleTitle("WK-001")).toBe("Session cookie without the Secure attribute");
    expect(ruleMeaning("WK-001")).toBe("A supported session configuration disables the Secure cookie attribute.");
    expect(ruleTitle("WK-014")).toBe("Session cookie without the HttpOnly attribute");
    expect(ruleTitle("WK-016")).toBe("Permissive CORS policy with credentials");
  });

  it("names a capability by the weakness it checks for", () => {
    expect(checkTitle("CAP-WK-001-express-session")).toBe("Session cookie without the Secure attribute");
    expect(checkTitle("CAP-WK-002-npm-lockfile")).toBe("Vulnerable dependency");
    // Two capabilities can check for the same weakness; both name it.
    expect(checkTitle("CAP-WK-003-npm-unpinned-range")).toBe("Reviewed configuration");
    expect(checkLabel("CAP-WK-016-koa-cors")).toBe("Permissive CORS policy with credentials (Koa)");
  });

  it("answers null for a code this build does not know, so the screen labels it instead of inventing a name", () => {
    expect(ruleTitle("WK-999")).toBeNull();
    expect(checkTitle("constructor")).toBeNull();
    expect(ruleMeaning("WK-999")).toBeNull();
    expect(checkTitle("CAP-WK-999-unknown")).toBeNull();
    // And what the screen shows then is the code itself.
    expect(codeAsLabel("WK-999")).toBe("WK-999");
  });
});
