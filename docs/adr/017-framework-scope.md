# ADR-017: Framework scope

Status: **accepted**. On 2026-12-02 the product owner delegated this choice to the engineering lead ("see what is most suitable and do it"). The engineering lead chose option 1, Express only for R1.

## Two different things called "Express"
- **Express is the target framework TraceX analyses.** The first capability (CAP-WK-001) checks Node.js code that uses Express and `express-session`. It is the kind of code a user uploads.
- **Express is not TraceX's own stack.** TraceX itself is a Python FastAPI backend and a React web app (ADR-002, ADR-014).

## Question for the decision maker
Which application frameworks should release R1 claim to analyse?

## Options
1. **Express only (chosen).** One framework, one capability, one weakness (WK-001). Easiest to test and to be honest about. Coverage records will mark everything else as unsupported.
2. Express plus Fastify or Koa. More coverage, but each needs rules, fixtures and benchmark cases first.
3. Framework-independent JavaScript and TypeScript checks. Widest, hardest to keep precise.

## Facts to weigh
- Only one rule exists today (CWE-614, session cookie `secure: false`).
- The OpenSSF CVE Benchmark (ADR-020) has 0 cases in that rule's CWE in the first 40 scanned, so no benchmark evidence exists yet for any option.

- R1.2 rule packs (branch `r1.2/rule-packs`) assume option 1, Express only. This is an assumption to keep work moving, not a decision.

## Decision
**Option 1: Express only for R1.** Chosen by the engineering lead on 2026-12-02 under the product owner's delegation. The product owner can reopen it.

Reasoning, from the facts above:
- One framework, one capability, one weakness is the only scope that is both testable and honestly reportable today. There is
  one rule, and no benchmark case in its CWE, so a wider claim would rest on nothing measured.
- Options 2 and 3 each need rules, fixtures and benchmark cases first. Doing that before R1 ships would widen R1 without
  evidence that any of it works.
- A narrow claim that is true is worth more than a wide one that is not.

What this changes in the product:
- R1 claims Express (with `express-session`) on JavaScript and TypeScript. The capability registry says so (`frameworks`
  in `capabilities/CAP-WK-001-express-session.json`), and that list is the single source of what is supported.
- **Coverage records mark everything else unsupported.** When a snapshot imports another known server framework (Fastify,
  Koa, NestJS, hapi, Restify, Sails, Hono, Next.js, AdonisJS, Feathers, LoopBack, Polka), the run gets one coverage record
  per framework, `framework:<name>` with state `unsupported` and a reason that names the framework and says only Express is
  analysed. Such a record makes the run `partial` and adds a limitation to the report, so a Fastify project is never shown as
  fully reviewed. Code: `modules/reviews/coverage.py`; tests: `tests/test_framework_scope.py`, including a run through the real
  pipeline.
- Adding a framework later means adding a capability with rules, fixtures and benchmark evidence for it, and listing it in
  that capability's `frameworks`. Nothing else has to change.

Limit of the detection: it reads the package names the code index found in `import` and `require` calls. A framework used
through a dynamic specifier, or one not in the list, is not recorded. That gap is the same as the index's own
(`unresolved_edges` in the report).
