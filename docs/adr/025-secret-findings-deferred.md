# ADR-025: Experimental redacted secret findings are deferred (R1.2, C8, TRX-20)

Status: **accepted as a recorded deferral** (4 Dec 2026). It changes no code, and C8 is merged as deferred. The deferral is confirmed by Ibrahim Hamdy (4 Dec 2026), as a delegated decision. Ahmed's proposal of the same day is accepted too (see the amendment below).

## Context
The plan and Blueprint 08 allow redacted secret findings in R1 only if three gates pass: licence, redaction and quality. Otherwise the capability is recorded as deferred (to X1). The candidate tool is Gitleaks (TOOL-004).

## Gate check (2 Dec 2026)
| Gate | Result | Evidence |
|---|---|---|
| Licence | Passes for the engine: Gitleaks is MIT licensed. Its default rules would still need a rule-licence review before bundling, as with Semgrep rules (see `configs/licence-policy.json`). | https://github.com/gitleaks/gitleaks (LICENSE, MIT) |
| Redaction | **Not met.** A secret value must stay redacted in evidence, logs, model requests and exports. Evidence already stores locators and digests only and log redaction exists, but there is no model gateway yet (R1.3), so the "model requests" path cannot be tested, and no export test covers a secret value. | `docs/foundation/known-gaps.md`, roadmap R1.3 not started |
| Quality | **Not met.** No labelled corpus with secrets exists, so false-positive and miss rates are unmeasured. The R1.4 corpus does not include secrets. | `evaluation/`, ADR-020 |

## Decision
Record secret findings as **deferred**. No Gitleaks tool definition, rule or capability is added in R1.2. No report text may claim secret scanning. Coverage reports must not list a secrets check.

## Revisit when
R1.3 delivers redaction of model requests and a test with planted test values passes through evidence, logs, model requests and JSON export, and R1.4 (or a small dedicated set of test values) gives a measured false-positive rate. Then add a Gitleaks tool definition with a pinned version and a capability with positive and clean fixtures through the normal registry path.

## Update 2026-12-03 (ADR-033, D7)
The redaction gate is now met for logs, metrics and model requests: a planted value is held by no table, report or log line of a run, the key and prompt are scrubbed from logs while a gateway call is in flight, and file text is redacted before it can enter a model request. Two parts of the test are narrower than the gate asks: the run in the test has no finding (the finding path needs Semgrep), and no running code builds a model request yet. The quality gate (a measured false-positive rate) is still open, so the decision stands.

## Update 2026-12-04 (C8 closed as documented deferral)
Gates re-checked at `c9fb1a2` plus the corpus work of this date. The decision stands: secret findings stay deferred.

| Gate | Result | Evidence |
|---|---|---|
| Licence | Met for the engine (Gitleaks, MIT). Its default rules still need a rule-licence review before bundling. | unchanged from the 2 Dec check |
| Redaction | Partly met. Logs, metrics and model requests are covered (ADR-033, D7). Not met for evidence and JSON export of a finding: the test run has no finding, and no running code builds a model request. | update of 2026-12-03 above |
| Quality | **Not met.** No corpus labels any secret. The Express configuration corpus (ADR-020 update of this date) labels four configuration weaknesses and no secrets, and it holds no planted secret values, so no false-positive or miss rate for secrets exists. | `evaluation/datasets/express-config-corpus/PROVENANCE.md` |

Two of the three gates are unmet, so C8 is complete as the roadmap defines it: the deferral gates are documented as unmet, and
nothing builds secret findings. The deferral is confirmed (see Status). No Gitleaks definition, rule or capability
is added, and reports still must not claim secret scanning. To reopen: a small dedicated set of planted test values plus clean
files with a measured false-positive rate, and a finding-path test that carries a planted value through evidence and export.

## Amendment 2026-12-04 (Ahmed Sameh's proposal; **accepted** by Ibrahim Hamdy, delegated)
Decision: Ibrahim Hamdy, 4 Dec 2026, delegated to the tech lead to decide as an expert; the tech lead accepted the proposal below. The
reasons are in the proposal: it matches the existing deferral and it keeps reports from promising secret scanning that nothing
measures. Effect: secret findings are out of the scope of R1 and move to X1; C8 stays closed as the documented deferral; the four
reopen conditions stand. It changes no code, rule, tool definition or capability. The README, roadmap, known gaps and release
manifest say the same in this change.

Proposal: take secret findings out of the scope of R1 (so out of R1.2 as well, not only deferred inside it), keep C8 closed as the
documented deferral it already is, and move the work to X1. Nothing in R1 would claim, list or promise secret scanning. This
asks for no code, no rule, no tool definition and no capability.

Why the proposal and not a scheduled build: of the three gates, the quality gate is not met and nothing in the repository can meet it
without new labelled data, and the redaction gate is met only for logs, metrics and model requests. A tool added now would have a
false-positive rate nobody has measured, on a finding type whose output is a credential.

Conditions to reopen it in X1 (the open conditions from the earlier proposal, unchanged):
1. A small labelled corpus of planted fake secrets and clean look-alike files, with a measured false-positive and miss rate. The
   values are fake and generated for the corpus; no real credential is collected or stored. Real repositories are not scanned for
   this (they may hold live secrets), unless the owner decides otherwise in writing.
2. A test that a planted value is never stored in evidence, the report, the JSON export or any log line, through the finding path
   itself (a run that has a finding), not only the no-finding run ADR-033 covered. This also needs a model request that is
   actually built, because no running code builds one yet.
3. A licence review of the Gitleaks default rules before any of them is bundled, recorded in `docs/foundation/licence-decisions.md`.
   The engine licence (MIT) is already settled; the rules are not.
4. Until 1 to 3 hold, any secret check stays `experimental` and its findings stay `needs_review`, in line with every other check.

What this amendment does not claim: it does not say any of the four conditions is met or close to met, and it does not measure
anything.
