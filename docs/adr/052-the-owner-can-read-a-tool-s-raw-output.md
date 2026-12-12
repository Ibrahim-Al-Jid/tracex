<!-- docs-paths: historical -->
# ADR-052: The owner can read the raw output a tool produced

Status: **accepted** (12 Dec 2026), recorded by the product owner as part of the blueprint restructure. It records a
decision the build already carries and names the retention it implies.

## Context
A finding is a summary of what a tool reported. When the owner disputes one, the useful answer is the tool's own output:
which rule fired, on which line, with what evidence around it. Keeping that output internal made the product's central
claim - that every finding points at evidence - true only at the level of the summary, and left the owner with no way to
check the summary itself.

Against that: raw tool output is the least redacted material in the system. It can contain the neighbourhood of a secret,
a path, a fragment of configuration. It is not the same class of material as a finding.

## Options considered
1. **Keep raw output internal.** Rejected: it makes the evidence claim unverifiable, and the person best placed to judge
   a false positive is the owner of the code.
2. **Expose a redacted excerpt of the tool's output.** Rejected for now: a second redaction path over scanner output
   would be a new place for a secret to escape, and it would still not be the tool's own words.
3. **Expose the raw output to the project owner only, on the project's own review, inside the retention window.**
   Chosen.

## Decision
- The owner can list the tool runs a review started and read the raw output a tool kept, for their own project only. The
  routes are project-scoped and authorized like every other read; there is no operator path to them.
- The output is retained for the raw-diagnostic window (`raw_diagnostic_ttl_seconds`, 30 days), and the answer says when
  the window has passed and the output is gone.
- The window is a promise only when a pass enforces it. The maintenance pass expires raw output: `run_pass` calls
  `expire_raw_diagnostics`, which deletes the stored output past the window and clears the row's reference, and
  `backend/tests/test_raw_diagnostics.py` pins it. What is not established is that the service has run a pass against a
  populated deployment, and the gap ledger says so rather than the design implying otherwise.
- What this does not promise: the output is not redacted beyond what the tool itself did. A secret the scanner printed
  is in that output, which is why the window exists and why the route is the owner's and nobody else's.

## Consequences
- A disputed finding can be answered with the tool's own words, which is what makes the evidence claim checkable.
- The retention value becomes a real engineering obligation: an expiry pass, or a removed promise.
- The raw output is source-adjacent material and is treated as such by retention and by the operator boundary.
