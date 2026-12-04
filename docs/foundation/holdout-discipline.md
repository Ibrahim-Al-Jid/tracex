# Holdout discipline and audit plan (E7), draft

## Rules
1. Development may be read, scored and tuned on. The holdout is scored once per frozen configuration, at the gate only.
2. A configuration is frozen when its manifest (commit, rules, prompts, model id, budgets, seeds, scorer version) is committed and its digest is recorded before the holdout run.
3. No holdout result may inform a rule, prompt, threshold, label or sample-size change. If one does, that holdout is spent: use an untouched reserve or a replacement
   holdout for the next decision, and say so in the report.
4. Labels never enter prompts, harness inputs or product code; model arms see source only.
5. Label changes follow protocol rule 3: new `cases_sha256`, new split version, all arms rescored, before any holdout result exists.
6. Thresholds are approved in writing by the owner before the first hybrid run and are never edited after one is read (`thresholds.json`, `require_approved()`).
7. Known weakness of the current holdout: rules were read against the whole corpus before the split, and labels were made with Semgrep in view. It is blind going forward, not in the past. Say it in every report.

## Audit trail (what an auditor can check from the repo)
- `split.json` + `split.py`: reproducible from labels and ids (`test_committed_split_is_exactly_what_the_rule_produces`), tied to `cases_sha256`.
- `sources.digests.json`: corpus bytes unchanged (re-fetch fails on drift).
- A holdout access log: one row per holdout run (who, when, configuration digest, split version, result archive digest). Append-only file `evaluation/reports/holdout-access-log.jsonl` (absent until the first holdout run); changes reviewed by a second owner.
- Pre-run check: `tracex_eval/holdout_guard.py` refuses a holdout run unless (a) thresholds are approved, (b) a configuration digest is given (the manifest itself is committed by the harness), (c) no previous holdout run exists for that digest, (d) `cases_sha256` still matches the split. `record` appends the run to `evaluation/reports/holdout-access-log.jsonl`.
- CI job proposal: fail if `split.json`, `cases.json` labels or `thresholds.json` change in a PR without a version bump and a recorded approval.
- Reserve: keep a documented untouched reserve (new repositories, labelled blind) for the case rule 3 is triggered. Rule 3 was triggered for WK-015 and WK-016 on 4 Dec 2026 (`holdout-spent.json`); the reserve and its steps are in `evaluation-reserve.md`.

## Who does what
Owner 5 runs the holdout and the log. Owner 1 reviews changes to split, labels, thresholds. Owner 3 and 4 do not see holdout results until the configuration they own is frozen.
