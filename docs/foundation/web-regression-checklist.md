# B7 frontend regression checklist

B7 is the R1.7 frontend regression pass. This checklist says what was done on this branch, what was run, and what was not. A ticked item names its evidence. An unticked item is open and says why.

Prepared by Malak Saber on 4 December 2026 on a branch that starts from `main` at 4a4e783, which includes pull request #155. The unit, lint, typecheck and build checks were run again on the rebased branch. The browser runs (Chrome, Firefox, axe) were made on the same web sources before that rebase, which changed none of them: the only web file the rebase brought in is the generated API types.

Sign-off: the author signs off the ticked items below as run. Open items are not signed off. Reviewer sign-off is not recorded here and is the reviewer's to add.

## Scope (decided 4 Dec 2026)
Ibrahim Hamdy decided that only Chromium (Chrome and Edge) is in scope for B7. WebKit, Firefox and screen reader checks are out of scope by that decision. This is a scope decision, not a pass: where this page lists a WebKit or Firefox run, it is what was run on the author's machine before the decision, and nothing here claims those engines or a screen reader were checked to a standard. No new WebKit, Firefox or screen reader run is planned. Chromium items below stay open until each has run.

## Unit and component

- [x] Typecheck, lint, production build: clean. `npm run typecheck`, `npm run lint`, `npm run build` in `apps/web`.
- [x] Unit suite: 113 passed (75 on `main`, 38 added here). `npx vitest run` in `apps/web`, run with `axe-core` installed.
- [x] Tests for the forms that had none: create project (`src/features/projects/project-form.test.tsx`), add connection (`src/features/models/connection-form.test.tsx`), upload panel refusals and failures (`src/features/uploads/upload-panel.test.tsx`), sign-in panel edges (`src/features/auth/auth-panel.test.tsx`), and the helpers under `src/lib` (`src/lib/helpers.test.ts`).
- [ ] The rotate-key form and the GitHub installation form were already covered by `app.test.tsx` and `intake.test.tsx`; they were not extended.

## Browser journeys (mocked API)

- [x] Chrome 157 (installed Chrome channel): `e2e/journeys.spec.ts` and `e2e/regression.spec.ts`, 14 passed.
- [x] Firefox 1572 build from Playwright (headless, Linux): the same 14 passed with `TRACEX_BROWSERS=firefox`.
- [x] WebKit (Playwright build 2388, WebKit 27.2, Linux; not Safari): the same 14 passed with `TRACEX_BROWSERS=webkit`. It was started without root, see `web-webkit-user-space.md`.
- [ ] Safari, Edge, a physical phone: not run.
- [ ] Real-backend journeys (`npm run test:e2e:real`): **not run locally.** The machine used has no PostgreSQL server, no root, Python 3.10 and no semgrep or osv-scanner, which the stack needs. The only real-backend run is CI's `web-e2e-real` job, which passed on the head of pull request #159 (8f5be1dd). That is CI's run, not a local one.

## Accessibility re-audit of the new screens

- [x] Done for the GitHub intake, the model picker, the code-sharing switch and the report additions: `web-accessibility-audit-b7.md`. axe in Chrome with contrast and target size on, both colour schemes, 1280px and 320px, 16 of 16 pass after two fixes (`e2e/a11y-new-screens.spec.ts`, 18 tests including two keyboard checks).
- [x] Two defects found and fixed: the Rotate key button name (2.5.3) and the keyboard-unreachable coverage table scroll region (2.1.1).
- [x] axe in WebKit: 18 passed (`e2e/a11y-new-screens.spec.ts`, `TRACEX_BROWSERS=webkit`). Chromium: 18 passed.
- [x] Accessibility tree check on Chromium, Firefox and WebKit: 4 tests each, 12 passed (`e2e/a11y-tree.spec.ts`). It checks landmarks, heading order, control names and the coverage table headers. It is an automated stand-in, not a screen reader.
- [ ] axe in Firefox: **not claimed.** Headless Firefox lost its content process ("Page crashed") on roughly half of the axe runs on a one-CPU, 2 GB machine, also with fewer content processes, split passes and retries. Runs that finished showed no violation, but the suite never completed, so nothing is signed. The spec skips Firefox.
- [ ] Screen reader pass (NVDA, JAWS, VoiceOver, TalkBack): not run. For the reviewer, with the screens listed in `web-accessibility-audit-b7.md`. Other manual items (a physical phone, Safari, Edge) are also for the reviewer.

## Real-model journey

- [ ] **Prepared only, not run.** Handed to the side that holds a provider key; no key was passed to this work. `e2e/real/model-journey.real-model.spec.ts` and `real-model-journey.md`. It skips without `TRACEX_REAL_MODEL_KEY`. Running it and checking the result belongs to whoever holds a provider key.

## Not touched on purpose

README, roadmap, known gaps, the R1 boundary note, the release manifest and ADR statuses are unchanged. Nothing here moves B7 from "not complete" to complete: the open items above are the reason.
