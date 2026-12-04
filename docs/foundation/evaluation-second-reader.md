# Second reader for the Express corpus labels (R1.4)

Closes known gap 4 in `evaluation-protocol.md` (one author, Semgrep output in view). The labels stay as committed until this
protocol says otherwise.

## Rules
1. The second reader must not look at `cases.json` labels, `reports/`, Semgrep output or `split.json` membership notes while labelling.
2. Input is the blind sheet: `python -m tracex_eval.blind_sheet holdout > sheet.csv` (then `development`). It lists every line
   that mentions session or cookie options, cors options, or errorhandler, with no labels and no tool output. It is wider than the first
   search on purpose. On the committed labels it contains all 44 labelled lines (checked), so nothing the first author labelled is hidden.
3. For each row the reader fills `judgement` (weakness / not a weakness / ambiguous), `weakness_id` (WK-001, 014, 015, 016) and a
   note, judging against `knowledge/weaknesses/` in context (open the file, not only the line).
4. Order: holdout first (24 cases, 187 rows), then development.
5. Compare to the first labels only after the sheet is finished. Report raw agreement, Cohen's kappa per weakness, and each disagreement.
6. Disagreements and new instances: a third look (tech lead) decides; unresolved ones become `ambiguous` and are excluded from scoring.
7. Any changed label changes `cases_sha256`: the split gets a new version (protocol rule 3). Do this before any hybrid result exists.
   If new instances appear in the holdout, count them as new labels, not as baseline false positives; re-aggregate the baseline.
8. Record who read, when, and what they saw. A reader who saw Semgrep output is not independent.
