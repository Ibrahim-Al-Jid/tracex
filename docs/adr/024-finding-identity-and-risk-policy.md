# ADR-024: Finding identity v2 and rule-based risk policy

Status: **accepted** (4 Dec 2026). Recorded as accepted by the tech lead because the finding identity and risk policy it describes are merged and in use. Its text was not re-reviewed line by line in this change. ADR-030 and ADR-036 extend it.

## Context
The spike fingerprinted a finding as weakness + rule id + path. Two matches of one rule in one file collapsed into one finding and then failed on the unique occurrence key. Blueprint 05 asks for a fingerprint that excludes run id and snapshot digest, merging only where weakness and logical root cause match, and never merging on weakness or file alone. Risk was always `unassessed`.

## Decision
- Fingerprint version 2 = sha256 of weakness id, file path, enclosing code unit (nearest named function, method, route, middleware, class or router from the code index; `module` if none) and an ordinal among distinct problems with the same three values. The rule id is not included, so a second tool reporting the same place keeps the identity.
- Observations of the same weakness in the same file whose line ranges overlap become one candidate with all their evidence (first is `primary`, others `supporting`). Anything else stays separate.
- Risk policy `risk-policy-1`: severity from `default_severity` in the reviewed weakness record, confidence from validation state and stored evidence, priority from the Blueprint table. Unknown severity gives `unassessed` and `triage`. An experimental capability still gives `needs_review` and so `triage`.

## Consequences
- A renamed or moved file, or a renamed enclosing function, produces a new fingerprint. Blueprint 05 says uncertain cross-revision matches need review, so this is not guessed. Cross-run comparison states are not implemented yet.
- The ordinal is by line order, so inserting a new problem above an existing one in the same unit changes the ordinals after it.
- No KEV, EPSS, exposure escalation or owner override in this ADR. KEV, EPSS, owner override and cross-run states are in ADR-030 (`risk-policy-2`); exposure escalation is in ADR-036 (`risk-policy-3`), from a declaration the asset owner makes rather than a data source.
- Older fingerprints (version 1) are not migrated: the stored version stays on each finding row.
