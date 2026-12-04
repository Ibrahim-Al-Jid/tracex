# ADR-025: Experimental redacted secret findings are deferred (R1.2, C8, TRX-20)

Status: **accepted as a recorded deferral** (4 Dec 2026). It changes no code, and C8 is merged as deferred. The deferral is confirmed by Ibrahim Hamdy (4 Dec 2026), as a delegated decision, pending Ahmed's proposal.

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
nothing builds secret findings. The deferral is confirmed (see Status); Ahmed's proposal is still pending. No Gitleaks definition, rule or capability
is added, and reports still must not claim secret scanning. To reopen: a small dedicated set of planted test values plus clean
files with a measured false-positive rate, and a finding-path test that carries a planted value through evidence and export.
