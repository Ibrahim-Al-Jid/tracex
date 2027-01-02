# The B7 web regression checklist (4 December 2026)

<!-- docs-paths: historical -->

This was a section of [docs/quality.md](../quality.md) until 2 January 2027, moved out of it unchanged: it is a
dated pass with its own commits and run counts, not a statement about what the tests prove today. The page keeps what
still binds and links here.

## Web regression checklist

B7 is the Phase 1.6 frontend regression pass. This checklist says what was done on this branch, what was run, and what was not. A ticked item names its evidence. An unticked item is open and says why.

Prepared by Malak Saber on 4 December 2026 on a branch that starts from `main` at 4a4e783, which includes pull request #155. The unit, lint, typecheck and build checks were run again on the rebased branch. The browser runs (Chrome) were made on the same web sources before that rebase, which changed none of them: that rebase brought no web file in.

Open items are not signed off.

Checked against the record on this page:
each ticked item names its evidence, the one unticked item is the accepted note it says it is, and the out-of-scope
items are a scope decision and not a pass. The limits stated above stand as written: run 1 was hollow, 1 of 5 calls
in run 2 was malformed, ZDR is not proven, and no physical phone, WebKit, Firefox or screen reader was checked. The

### Scope (decided 4 Dec 2026)
Ibrahim Hamdy decided that only Chromium (Chrome and Edge) is in scope for B7. WebKit, Firefox and screen reader checks are out of scope by that decision, and so are automatic axe accessibility checks, which were removed. This is a scope decision, not a pass: nothing here claims those engines or a screen reader were checked. Earlier drafts of this page listed WebKit and Firefox runs and axe runs made on the author's machine; those lines were removed with the decision and are not claimed. Chromium items below stay open until each has run.

### Unit and component

- [x] Typecheck, lint, production build: clean. `npm run typecheck`, `npm run lint`, `npm run build` in `frontend`.
- [x] Unit suite: passes (`npx vitest run` in `frontend`). The axe unit checks that ran before were removed with the axe dependency, see Scope; the count of tests is therefore lower than in the earlier draft of this page.
- [x] Tests for the forms that had none: create project (`frontend/src/modules/projects/project-form.test.tsx`), add connection (`frontend/src/modules/models/connection-form.test.tsx`), upload panel refusals and failures (`frontend/src/modules/intake/archive/upload-panel.test.tsx`), sign-in panel edges (`frontend/src/modules/authentication/auth-panel.test.tsx`), and the helpers (`frontend/src/shared/utilities/helpers.test.ts`).
- [ ] The rotate-key form and the GitHub installation form were already covered by `app.test.tsx` and `intake.test.tsx`; they were not extended.

### Browser journeys (mocked API), Chromium

- [x] The installed Chrome channel, version whatever that machine's browser reported at the time: `e2e/journeys.spec.ts` and `e2e/regression.spec.ts`, 14 passed, run by the author on their machine on 4 December 2026. The version was not recorded, and this page does not name one: from now on the `web-e2e` job prints the Playwright browser version and the installed Chrome version into its log and its step summary, so a run records its own browser. CI runs the same specs on Chromium in the `web-e2e` job.
- [x] Real-backend journeys (`npm run test:e2e:real`): CI's `web-e2e-real` job runs them on Chromium and is a required check on every pull request that touches the frontend or the backend, and on every push to main. When it fails, the run's summary lists every ERROR record the API wrote, with its logger, request id and traceback, and the artifact holds the page's trace and the whole API and worker log. They were not run locally (the author's machine has no PostgreSQL server, no root, Python 3.10 and no semgrep or osv-scanner). That is CI's run, not a local one.
- Edge: covered by the Chromium engine as a scope decision by Ibrahim Hamdy (Chromium only), not a separate Edge run.
- Physical phone: not run, out of scope under the Chromium-only decision.

### Accessibility fixes kept

- [x] Two defects found by the earlier axe audit were fixed in code and stay fixed: the Rotate key button name (2.5.3) and the keyboard-unreachable coverage table scroll region (2.1.1).
- `e2e/a11y-tree.spec.ts` (landmarks, headings, control names) was removed by Ibrahim Hamdy's decision on 4 Dec 2026: it stood in for a screen reader check, which is out of scope.
- No automatic accessibility check runs in the unit suite: the axe check there was removed on 4 Dec 2026 by Ibrahim Hamdy's decision. The browser suite runs one: `frontend/e2e/a11y.spec.ts` reads 12 screens in both themes with axe-core 4.14.1, and a serious or critical violation fails it.

### Real-model journey

- [x] Run twice on 4 Dec 2026 at commit 20d3914 with a real OpenRouter key and the free `nvidia/nemotron-3-ultra-550b-a55b:free` model, through the development-only no-ZDR path (`TRACEX_E2E_ALLOW_NO_ZDR=1`). Nothing was spent. Evidence: `docs/records/live-runs/2026-12-04-real-model-journey-notes.md`, `2026-12-04-real-model-journey-run1-capped-hollow.md` and `2026-12-04-real-model-journey-run2-free-nemotron.md` (both Playwright runs passed). The spec is `e2e/real/model-journey.real-model.spec.ts`, the how-to is `real-model-journey.md`.
- What the two runs show: **run 1 was hollow.** It passed, but all 3 calls were `rate_limited` (the free daily cap), 0 tokens, and the spec only needs more than 0 calls, so a pass there does not show a model answered. **Run 2 answered:** 5 calls, 8,780 tokens, 4 of 5 completed and **1 of 5 was `malformed_response`**; the run state was `partial` (AGT-003 left 1 of 3 candidates unreviewed, AGT-001 saw no source because code sharing is off on purpose, AGT-002 skipped for lack of a lockfile).
- What it does not prove: the shipped zero-data-retention policy (**ZDR is not proven**: the requirement was off, on a free endpoint), the quality of any answer, behaviour under rate limits, a paid endpoint, or any provider other than OpenRouter.

### Status: complete for the Chromium scope

B7 is complete for the scope Ibrahim Hamdy decided on 4 Dec 2026: Chromium only. Edge is covered by the Chromium engine, not run separately. Out of scope by that decision, and not checked: a physical phone, WebKit, Firefox and a screen reader. Complete here means every item above is ticked or is an out-of-scope decision with its reason; it does not mean those engines work. The one unticked item (the rotate-key and GitHub installation forms were not extended) is an accepted note, since `app.test.tsx` and `intake.test.tsx` already cover them.

### Not touched on purpose

ADR statuses are unchanged.

### Screens added by the Foundation 0 / Phase 1 gap review (5 December 2026)

Prepared by Malak Saber on 5 December 2026 on the branch `feat/web-foundation0-phase1-gaps`. Each item names the run
that backs it. The unit, lint, typecheck and build checks below were run on every commit of the branch; the browser runs
named here are the two suite runs described in the previous sections, plus the new journeys in the same suites.

- [x] Typecheck, lint, production build and the generated-type check: clean on every commit of the branch (`npm run typecheck`, `npm run lint`, `npm run build`, `npm run check:types` in `frontend`).
- [x] Unit suite: passes. The count is what `npx vitest run` in `frontend` reports and is not repeated here, because it goes stale with every test added; the files follow the modules, one per screen. The files follow the modules now, one per screen or per rule: the reset screen (`frontend/src/modules/authentication/reset-confirm.test.tsx`), the landing page (`frontend/src/modules/landing/pages/HomePage.test.tsx`), a finding (`frontend/src/modules/assessments/findings/finding-detail.test.tsx`), the evidence explorer (`frontend/src/modules/assessments/evidence/evidence-explorer.test.tsx`), the project sections and the New Project action (`frontend/src/modules/projects/project-navigation.test.tsx`), the reviews list (`frontend/src/modules/assessments/history/reviews-list.test.tsx`), rename (`frontend/src/modules/projects/rename-project.test.tsx`), delete and restore (`frontend/src/modules/projects/delete-restore.test.tsx`), asset exposure and criticality (`frontend/src/modules/intake/assets/asset-declaration.test.tsx`), and the boundary rule itself (`frontend/src/testing/architecture.test.mjs`).
- [x] Mocked browser journeys, Chromium, all passing at the head of the branch, in the spec files under `frontend/e2e/` (the count is the run's, not this page's): `e2e/reset.spec.ts`, `e2e/landing.spec.ts`, `e2e/findings.spec.ts`, `e2e/evidence.spec.ts`, `e2e/navigation.spec.ts`, `e2e/project-lifecycle.spec.ts`, `e2e/coverage.spec.ts` and `e2e/defects.spec.ts`. The new specs pass on the machine this branch was written on, and `web-e2e` runs the same suite in CI.
- [x] Reflow at 320px: `e2e/regression.spec.ts` now walks the reviews page, the inventory, a finding's detail, the evidence explorer and the workspace carrying a long asset name, in addition to the screens it already covered. No screen scrolls sideways.
- [x] Real-backend journeys, Chromium: `e2e/real/reset.real.spec.ts` (an unknown reset token is refused and signs nobody in), `e2e/real/evidence.real.spec.ts` (a real review's stored evidence is read and one row opened) and `e2e/real/inventory.real.spec.ts` (a real snapshot's inventory is read and its files listed). CI's `web-e2e-real` job runs them; they were not run on the author's machine, which has no PostgreSQL server, no Semgrep and no worker.
- [x] Accessibility pass on the new screens: recorded screen by screen in this document under "Screens added after this audit", with the two faults it found fixed in code.
- [ ] No screen reader session was run on the new screens, and no automatic accessibility check runs (both out of scope by the earlier decision, unchanged here).
- [x] The coverage and files view is `/projects/:projectId/coverage`, and `/projects/:projectId/inventory` is its
  compatibility address, kept so an old link still lands somewhere true. It is on this branch: unit tests in `frontend/src/modules/assessments/coverage/coverage-files.test.tsx`, a mocked journey in `frontend/e2e/coverage.spec.ts`, and its row in the accessibility record.
- [ ] The rename, delete and restore journeys run against a mocked API only; there is no real-backend twin for them, because the delete path in a real stack needs a purged project to be cleaned up afterwards and this branch does not add that fixture.
- [ ] Restore is reachable only from the tab that deleted the project. The delete notes the restore window in that tab (`frontend/src/modules/projects/restore-window.ts`), because a deleted project answers 404 to every read and the API cannot list one. After a reload, in another tab, or on another machine the project is out of reach until it is purged; this is a limit of the app, not an oversight in the delete screen.
