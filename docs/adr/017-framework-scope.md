# ADR-017: Framework scope (DRAFT, needs human decision)

Status: **draft, needs human decision**. Nobody has approved this.

## Two different things called "Express"
- **Express is the target framework TraceX analyses.** The first capability (CAP-WK-001) checks Node.js code that uses Express and `express-session`. It is the kind of code a user uploads.
- **Express is not TraceX's own stack.** TraceX itself is a Python FastAPI backend and a React web app (ADR-002, ADR-014).

## Question for the decision maker
Which application frameworks should release R1 claim to analyse?

## Options
1. **Express only (proposed starting point).** One framework, one capability, one weakness (WK-001). Easiest to test and to be honest about. Coverage records will mark everything else as unsupported.
2. Express plus Fastify or Koa. More coverage, but each needs rules, fixtures and benchmark cases first.
3. Framework-independent JavaScript and TypeScript checks. Widest, hardest to keep precise.

## Facts to weigh
- Only one rule exists today (CWE-614, session cookie `secure: false`).
- The OpenSSF CVE Benchmark (ADR-020) has 0 cases in that rule's CWE in the first 40 scanned, so no benchmark evidence exists yet for any option.

- R1.2 rule packs (branch `r1.2/rule-packs`) assume option 1, Express only. This is an assumption to keep work moving, not a decision.

## Decision
_Not made._ Fill in: chosen option, date, who decided.
