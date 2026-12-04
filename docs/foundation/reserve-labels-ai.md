# Reserve labels from AI readers (R1.4, split version 2)

## What was done
The 767 candidate lines of the untouched reserve (`reserve-manifest.json`, 100 MIT repositories at pinned commits) were
labelled on 4 Dec 2026 by two independent AI readers and one AI adjudicator, and frozen with
`tracex_eval.reserve_labels.write` into `datasets/express-config-corpus/reserve-labels.json` against the manifest digest.
The three inputs are committed next to it in `datasets/express-config-corpus/reserve-labels/`.

**These labels are AI-produced, not human.** No person read these 100 repositories against the rules. That is the single
most important fact about them and it travels with every number below.

## Who read
| Seat | Model (OpenRouter) | Family |
| --- | --- | --- |
| Reader 1 | `baidu/ernie-5.5-flash-preview` | Baidu |
| Reader 2 | `nvidia/nemotron-3-ultra-550b-a55b` | NVIDIA |
| Adjudicator | `particle-ai/particle-1` | Particle AI |

The model arms of R1.4 will come from the families in `configs/model-profiles.json`: OpenAI (`gpt-5.4-mini`), Anthropic
(`claude-haiku-5-5`) and Google (`gemini-3.5-flash-lite`). A reader from one of those families would share weights and
training data with an arm it is supposed to judge, so none of the three seats is in those families. The three models are
different families from each other, which is what makes a disagreement worth adjudicating.

All three ran on free OpenRouter endpoints. Free endpoints carry no zero-data-retention guarantee: the key's own data
policy decided that, and the no-ZDR requirement was off for this labelling run only. This labelling script is not part of the application. In the application, the
catalogue and a request cannot turn that requirement off, with one exception: the development-only E2E flag
`TRACEX_E2E_ALLOW_NO_ZDR` added in #166, which is refused outside the development environment, is off by default and needs a
model and an upstream set by hand (`docs/foundation/real-model-journey.md`). No key is stored in the repository or sent anywhere.

## What each reader saw
- The blind sheet: `python -m tracex_eval.blind_sheet reserve`, 767 lines, each with case, file, line and the kind of
  text search that listed it (cors 375, cookie/session 230, errorhandler 162) across 385 files in 100 repositories.
- The four weakness records (`knowledge/weaknesses/WK-001`, `WK-014`, `WK-015`, `WK-016`): name, CWE, description,
  evidence predicates, remediation and limitations. `rule_refs` and `capability_refs` were dropped from the copy in the
  prompt, so the reader saw the definition and not the rule that implements it.
- The source around every candidate line: the whole file when it is 260 lines or shorter, otherwise the first 45 lines
  (imports and setup) plus 30 lines before and 12 after each candidate line. The record asks a reader to open the file,
  not only the line, and this is the machine equivalent.
- Nothing else. No label, no Semgrep or other rule output, no other reader's judgement, no `cases.json`, no
  `split.json`, no holdout case. The adjudicator saw the same source and records and neither reader's judgement.

The exact prompt is in `evaluation/tools/reserve_ai_reader.py` (the `SYSTEM` and `ADJUDICATE` strings) and is what was
sent, unchanged. The reader files record the model name and the date they were produced.

## Agreement
- Lines judged by both readers: 767 of 767. Agreed: 752 (98.0%).
- Cohen's kappa on weakness-versus-not: 0.466 (moderate).
- Reader 1 called 4 lines a weakness, reader 2 called 13.
- Lines to adjudicate: 15. The adjudicator decided all 15 `not_weakness`; each is a computed value, a different object
  or library, or an options object defined elsewhere, which the records exclude by their own limitations. That every
  dispute fell the same way is itself a reason for a human reader to look again (see Limits).

## Result
4 labelled lines, in 2 of the 100 repositories:

| Weakness | Lines | Where |
| --- | --- | --- |
| WK-016 | 3 | `reymooy27/infinite` `server/index.ts` 89-91, one `cors({ origin: true, credentials: true })` object |
| WK-015 | 1 | `FAB004/ecommerce-webapp` `server.ts:720`, `app.use(errorhandler())` inside the setup function, no `if` |
| WK-001 | 0 | |
| WK-014 | 0 | |

As distinct instances the reserve holds **2**, not 4: the three WK-016 lines are the three candidate lines of one options
object. Anywhere the count of positives matters, say two instances / four labelled lines.

That is far below the roughly 18 positive labels the gates need (`evaluation-reserve.md`). The next step is more
repositories, not a lower gate: the Apache-2.0, ISC and BSD searches when the unauthenticated search limit allows, or a
token-based code search run on Ibrahim's side.

## Cross-check against a plain text scan
A grep-shaped scan of the same 100 trees for the same four shapes (a `cors(...)` options object holding both
`origin: true` and `credentials: true`; a `session(...)`/`cookieSession(...)` window holding `secure: false` or
`httpOnly: false`; an `app.use(errorhandler(...))` not under an `if`) found no instance the labels miss, and no line the
labels hold that the scan cannot see. 112 candidate lines fall on a `session(` call; both readers judged every one of
them not a weakness, and the two files read by hand carry safe values (`secure: isProd`, `httpOnly: true`).

## Limits
- **AI-produced, no human reader.** Two models and an adjudicator, not two people. Nothing here is a human reading of
  these repositories.
- **Correlated bias.** Two models from two families still share training data and habits, so their agreement is not the
  agreement two people would reach. Kappa 0.466 on weakness-versus-not is moderate, and every one of the 15 disputes was
  resolved the same way; a human reader should sample those 15 first.
- **Exact settings only.** The labels follow the records, so a weakness written as a computed value (`origin: corsOrigin`
  where `corsOrigin` may be `true`, `secure: isProd`) is not labelled. That is the records' own limitation (WK-016,
  WK-001), not a reader error, but it means the labels measure the exact shapes the rules claim.
- **MIT only, text search.** The reserve is MIT-licensed and chosen by a text search, so recall is against what a text
  search lists, as for the first corpus.
- **Free endpoints, no zero-data-retention guarantee** for this run (see above).
- **This is a labelling run, not a measurement.** No rule and no model arm was run on the reserve; the rules-only
  baseline still has to be made on the post-fix rules and every arm still has to be scored through `arm_results`.

## Reproduce
```
python -m tracex_eval.blind_sheet reserve > /tmp/sheet.csv
export OPENROUTER_API_KEY=...                       # never written anywhere
python evaluation/tools/reserve_ai_reader.py run --reader "ai-reader-1-baidu-ernie-5.5-flash-preview" \
    --model baidu/ernie-5.5-flash-preview:free --tag reader-a --sheet /tmp/sheet.csv --out /tmp/reader-1.json
python evaluation/tools/reserve_ai_reader.py run --reader "ai-reader-2-nvidia-nemotron-3-ultra-550b-a55b" \
    --model nvidia/nemotron-3-ultra-550b-a55b:free --tag reader-b --sheet /tmp/sheet.csv --out /tmp/reader-2.json
python -m tracex_eval.reserve_labels compare /tmp/reader-1.json /tmp/reader-2.json
python evaluation/tools/reserve_ai_reader.py adjudicate --reader-a /tmp/reader-1.json \
    --reader-b /tmp/reader-2.json --adjudicator "ai-adjudicator-particle-1" --model particle-ai/particle-1:free --out /tmp/adjudication.json
python -m tracex_eval.reserve_labels write /tmp/reader-1.json /tmp/reader-2.json /tmp/adjudication.json
```
The sources are fetched by `reserve.py` (`build`) and are gitignored; every tree digest matched the manifest before the
sheet was made.
