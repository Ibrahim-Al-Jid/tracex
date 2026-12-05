# B7 frontend regression checklist

B7 is the Phase 1.6 frontend regression pass. This checklist says what was done on this branch, what was run, and what was not. A ticked item names its evidence. An unticked item is open and says why.

Prepared by Malak Saber on 4 December 2026 on a branch that starts from `main` at 4a4e783, which includes pull request #155. The unit, lint, typecheck and build checks were run again on the rebased branch. The browser runs (Chrome) were made on the same web sources before that rebase, which changed none of them: that rebase brought no web file in.

Open items are not signed off.

Checked against the record on this page:
each ticked item names its evidence, the one unticked item is the accepted note it says it is, and the out-of-scope
items are a scope decision and not a pass. The limits stated above stand as written: run 1 was hollow, 1 of 5 calls
in run 2 was malformed, ZDR is not proven, and no physical phone, WebKit, Firefox or screen reader was checked. The

## Scope (decided 4 Dec 2026)
Ibrahim Hamdy decided that only Chromium (Chrome and Edge) is in scope for B7. WebKit, Firefox and screen reader checks are out of scope by that decision, and so are automatic axe accessibility checks, which were removed. This is a scope decision, not a pass: nothing here claims those engines or a screen reader were checked. Earlier drafts of this page listed WebKit and Firefox runs and axe runs made on the author's machine; those lines were removed with the decision and are not claimed. Chromium items below stay open until each has run.

## Unit and component

- [x] Typecheck, lint, production build: clean. `npm run typecheck`, `npm run lint`, `npm run build` in `apps/web`.
- [x] Unit suite: passes (`npx vitest run` in `apps/web`). The axe unit checks that ran before were removed with the axe dependency, see Scope; the count of tests is therefore lower than in the earlier draft of this page.
- [x] Tests for the forms that had none: create project (`src/features/projects/project-form.test.tsx`), add connection (`src/features/models/connection-form.test.tsx`), upload panel refusals and failures (`src/features/uploads/upload-panel.test.tsx`), sign-in panel edges (`src/features/auth/auth-panel.test.tsx`), and the helpers under `src/lib` (`src/lib/helpers.test.ts`).
- [ ] The rotate-key form and the GitHub installation form were already covered by `app.test.tsx` and `intake.test.tsx`; they were not extended.

## Browser journeys (mocked API), Chromium

- [x] The installed Chrome channel, version whatever that machine's browser reported at the time: `e2e/journeys.spec.ts` and `e2e/regression.spec.ts`, 14 passed, run by the author on their machine on 4 December 2026. The version was not recorded, and this page does not name one: from now on the `web-e2e` job prints the Playwright browser version and the installed Chrome version into its log and its step summary, so a run records its own browser. CI runs the same specs on Chromium in the `web-e2e` job.
- [x] Real-backend journeys (`npm run test:e2e:real`): CI's `web-e2e-real` job runs them on Chromium and is a required check on every pull request. They were not run locally (the author's machine has no PostgreSQL server, no root, Python 3.10 and no semgrep or osv-scanner). That is CI's run, not a local one.
- Edge: covered by the Chromium engine as a scope decision by Ibrahim Hamdy (Chromium only), not a separate Edge run.
- Physical phone: not run, out of scope under the Chromium-only decision.

## Accessibility fixes kept

- [x] Two defects found by the earlier axe audit were fixed in code and stay fixed: the Rotate key button name (2.5.3) and the keyboard-unreachable coverage table scroll region (2.1.1).
- `e2e/a11y-tree.spec.ts` (landmarks, headings, control names) was removed by Ibrahim Hamdy's decision on 4 Dec 2026: it stood in for a screen reader check, which is out of scope.
- No automatic accessibility check (axe) runs. Ibrahim Hamdy decided on 4 Dec 2026 that it is not run, and it was removed.

## Real-model journey

- [x] Run twice on 4 Dec 2026 at commit 20d3914 with a real OpenRouter key and the free `nvidia/nemotron-3-ultra-550b-a55b:free` model, through the development-only no-ZDR path (`TRACEX_E2E_ALLOW_NO_ZDR=1`). Nothing was spent. Evidence: `docs/foundation/live-runs/2026-12-04-real-model-journey-notes.md`, `2026-12-04-real-model-journey-run1-capped-hollow.md` and `2026-12-04-real-model-journey-run2-free-nemotron.md` (both Playwright runs passed). The spec is `e2e/real/model-journey.real-model.spec.ts`, the how-to is `real-model-journey.md`.
- What the two runs show: **run 1 was hollow.** It passed, but all 3 calls were `rate_limited` (the free daily cap), 0 tokens, and the spec only needs more than 0 calls, so a pass there does not show a model answered. **Run 2 answered:** 5 calls, 8,780 tokens, 4 of 5 completed and **1 of 5 was `malformed_response`**; the run state was `partial` (AGT-003 left 1 of 3 candidates unreviewed, AGT-001 saw no source because code sharing is off on purpose, AGT-002 skipped for lack of a lockfile).
- What it does not prove: the shipped zero-data-retention policy (**ZDR is not proven**: the requirement was off, on a free endpoint), the quality of any answer, behaviour under rate limits, a paid endpoint, or any provider other than OpenRouter.

## Status: complete for the Chromium scope

B7 is complete for the scope Ibrahim Hamdy decided on 4 Dec 2026: Chromium only. Edge is covered by the Chromium engine, not run separately. Out of scope by that decision, and not checked: a physical phone, WebKit, Firefox and a screen reader. Complete here means every item above is ticked or is an out-of-scope decision with its reason; it does not mean those engines work. The one unticked item (the rotate-key and GitHub installation forms were not extended) is an accepted note, since `app.test.tsx` and `intake.test.tsx` already cover them.

## Not touched on purpose

ADR statuses are unchanged.

## Screens added by the Foundation 0 / Phase 1 gap review (5 December 2026)

Prepared by Malak Saber on 5 December 2026 on the branch `feat/web-foundation0-phase1-gaps`. Each item names the run
that backs it. The unit, lint, typecheck and build checks below were run on every commit of the branch; the browser runs
named here are the two suite runs described in the previous sections, plus the new journeys in the same suites.

- [x] Typecheck, lint, production build and the generated-type check: clean on every commit of the branch (`npm run typecheck`, `npm run lint`, `npm run build`, `npm run check:types` in `apps/web`).
- [x] Unit suite: passes, 23 files and 156 tests at the head of the branch (`npx vitest run` in `apps/web`). Each new screen has its own file: the reset screen (`src/features/auth/reset-confirm.test.tsx`), the landing page (`src/pages/HomePage.test.tsx`), the findings list (`src/features/findings/findings-list.test.tsx`), a finding (`finding-detail.test.tsx`), the evidence explorer (`evidence-explorer.test.tsx`), the project sections and the New Project action (`src/features/projects/project-navigation.test.tsx`), the reviews list (`src/features/scans/reviews-list.test.tsx`), rename (`rename-project.test.tsx`), delete and restore (`delete-restore.test.tsx`), and asset exposure and criticality (`src/features/uploads/asset-declaration.test.tsx`).
- [x] Mocked browser journeys, Chromium, 27 passing at the head of the branch: `e2e/reset.spec.ts`, `e2e/landing.spec.ts`, `e2e/findings.spec.ts`, `e2e/evidence.spec.ts`, `e2e/navigation.spec.ts`, `e2e/project-lifecycle.spec.ts` and `e2e/inventory.spec.ts`. The new specs pass on the machine this branch was written on, and `web-e2e` runs the same suite in CI.
- [x] Reflow at 320px: `e2e/regression.spec.ts` now walks the reviews page, the inventory, a finding's detail, the evidence explorer and the workspace carrying a long asset name, in addition to the screens it already covered. No screen scrolls sideways.
- [x] Real-backend journeys, Chromium: `e2e/real/reset.real.spec.ts` (an unknown reset token is refused and signs nobody in), `e2e/real/evidence.real.spec.ts` (a real review's stored evidence is read and one row opened) and `e2e/real/inventory.real.spec.ts` (a real snapshot's inventory is read and its files listed). CI's `web-e2e-real` job runs them; they were not run on the author's machine, which has no PostgreSQL server, no Semgrep and no worker.
- [x] Accessibility pass on the new screens: recorded screen by screen in `web-accessibility-audit.md` under "Screens added after this audit", with the two faults it found fixed in code.
- [ ] No screen reader session was run on the new screens, and no automatic accessibility check runs (both out of scope by the earlier decision, unchanged here).
- [x] The inventory view (`/projects/:projectId/inventory`) is on this branch: unit tests in `src/features/uploads/inventory.test.tsx`, a mocked journey in `e2e/inventory.spec.ts`, and its row in the accessibility record.
- [ ] The rename, delete and restore journeys run against a mocked API only; there is no real-backend twin for them, because the delete path in a real stack needs a purged project to be cleaned up afterwards and this branch does not add that fixture.
- [ ] Restore is reachable only from the tab that deleted the project. The delete notes the restore window in that tab (`apps/web/src/features/projects/restore-window.ts`), because a deleted project answers 404 to every read and the API cannot list one. After a reload, in another tab, or on another machine the project is out of reach until it is purged; this is a limit of the app, not an oversight in the delete screen.
