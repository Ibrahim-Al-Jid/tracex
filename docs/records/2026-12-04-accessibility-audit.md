# The manual accessibility audit (4 December 2026)

<!-- docs-paths: historical -->

This was a section of [docs/quality.md](../quality.md) until 2 January 2027, moved out of it unchanged: it is a
dated pass with its own commits and run counts, not a statement about what the tests prove today. The page keeps what
still binds and links here.

## Web accessibility: the manual audit

This audit was written when an automated axe check ran over the four signed-in screens in the unit suite (`a11y.test.tsx`). That check was removed on 4 Dec 2026 by Ibrahim Hamdy's decision, so the unit suite no longer runs one; the browser suite added later (`frontend/e2e/a11y.spec.ts`) covers serious and critical violations on 12 screens in both themes, and this manual pass remains the evidence for everything an automated check cannot judge. It could not judge colour, target size, focus order or keyboard behaviour even when it ran.

Audited on 4 December 2026 against `main` at 7c67cd8 plus the fixes merged in the same pull request as this document. A headless Chrome build on Linux, at whatever version that machine reported at the time (it was not recorded, and this page does not name one; the `web-e2e` job now prints its browser version into its log and step summary), against the app served by `vite` with the demo API. Six screens: sign in, projects, project workspace, scan, report, settings. Viewports: 1440x900 and 1280x900, then 640px and 320px for reflow, in both colour schemes.

This was a manual pass with no recorded artifact: no screenshots, no trace, no automated report and no script output are committed with it, so the measurements below cannot be re-derived from a file. What is recorded here is the pass's own account.

### How it was measured

Colour and geometry were read from the rendered page rather than from the token file, so what is recorded is what a browser paints:

- every element with its own text node, its computed colour and its effective background (ancestors composited in order, alpha included), compared against 4.5:1 for normal text and 3:1 for large text;
- every interactive element for an accessible name, taken from `aria-label`, `aria-labelledby`, its `<label>`, its text or its `alt`;
- every interactive element's box for the 24x24 minimum, with the inline-text exemption applied;
- `documentElement.scrollWidth` against `clientWidth` at 320px and 640px;
- a 16-step Tab walk per screen recording the focused element, its outline width and style, and whether the sticky header covers it;
- the drawer opened and closed with the keyboard, and the project switcher driven by the arrow keys, Enter and Escape;
- the sign-in form submitted empty, to check error identification and where focus lands.

### Results

| Criterion | Result |
| --- | --- |
| 1.3.1 Info and relationships | Pass. One `main` per screen, a labelled navigation for the rail and for breadcrumbs, headings in order, `<dialog>` for both modals. |
| 1.4.1 Use of colour | Pass. Every status carries a word as well as a tint (scan stages, coverage states, project lifecycle, badges). |
| 1.4.3 Contrast (text) | Pass after fixes. Dark: foreground 14.47:1 at worst, muted 7.38:1, subtle 4.63:1, accent 6.50:1, status on its tint 6.89:1 at worst. Light: foreground 16.44:1, muted 6.64:1, subtle 5.05:1, accent 5.20:1, status 5.30:1 at worst. |
| 1.4.4 Resize text | Pass. At 200% (640 CSS px of a 1280 px viewport) no screen loses content or scrolls sideways. A text-only 200% pass also kept every value readable. |
| 1.4.10 Reflow | Pass after a fix. No horizontal scroll on any of the six screens at 640px or 320px. |
| 1.4.11 Non-text contrast | Pass after a fix. Control borders are 3.42:1 (light) and 3.12:1 (dark) against their surface; the focus ring is the accent, 5.20:1 or better. |
| 1.4.12 Text spacing | Pass. With line-height 1.5, letter-spacing 0.12em, word-spacing 0.16em and paragraph spacing 2em injected, nothing clipped and nothing scrolled sideways. |
| 2.1.1 Keyboard | Pass. Every control on all six screens is reachable and operable with Tab, Enter, Space, the arrow keys and Escape. |
| 2.1.2 No keyboard trap | Pass. Escape closes the drawer and the switcher, and focus returns to the control that opened it. |
| 2.4.1 Bypass blocks | Pass. The skip link is the first stop on every screen and moves focus to `#main`. |
| 2.4.3 Focus order | Pass. Sidebar, then top bar, then the page's own controls, then the create panel; no surprises and no off-screen stops. |
| 2.4.7 Focus visible | Pass. A 2px solid outline on every focused control, including the card links, which draw it on the card through `::after`. |
| 2.4.11 Focus not obscured | Pass. No focused element was covered by the sticky header at any scroll position tested. |
| 2.5.8 Target size | Pass. Breadcrumbs and the sign-in switches were 16px tall text lines and now carry a 24px hit area. A project card's name link is a 16px line, but the card itself is the target (clicking its lower corner navigates), which is the documented inline exception. |
| 3.3.1 Error identification | Pass. Submitting the sign-in form empty marks both fields `aria-invalid`, prints each message in a `role="alert"`, and moves focus to the first invalid field. |
| 3.3.2 Labels or instructions | Pass. Every input has a `<label for>`, `autocomplete` set, and a hint linked with `aria-describedby` where a rule applies. |
| 4.1.2 Name, role, value | Pass after a fix. No control is left without an accessible name; the switcher now declares `role="combobox"`, `aria-expanded` and `aria-autocomplete="list"` so the option the arrow keys move is announced. |
| 4.1.3 Status messages | Pass. Loading, polling and scan-state changes use `role="status"`; errors use `role="alert"`. |

### What the pass found

1. **Light-mode subtle text at 4.22:1** on a raised surface, and **the success badge at 4.37:1** on its tint. Both sat under the 4.5:1 floor for small text. Fixed by darkening `--color-fg-subtle` and `--color-ok` in the light palette only; dark mode was already 4.63:1 or better.
2. **Form control borders at 1.3:1.** A control's boundary has to be identifiable at 3:1, and the shared hairline border was not. Fixed with `--color-border-control`, used by `Input`.
3. **The report screen scrolled sideways at 320px** by 31px: the evidence locator is JSON and had no break opportunity. Fixed by letting it wrap.
4. **Breadcrumb links and the sign-in switches were 16px tall.** Fixed with a 24px hit area.
5. **The project switcher had no combobox role.** The arrow keys moved a visual highlight that a screen reader could not follow. Fixed, and covered by `frontend/src/app/navigation/palette.test.tsx`, which is where the switcher's test lives now that the switcher is the command palette.

### Screens added after this audit (5 December 2026)

The pass below was made from the accessibility tree, the computed classes and the browser journeys, screen by screen, on
the screens this branch adds. It is a code-and-tree pass, not a screen reader session; the limits at the end of this page
apply to it unchanged.

| Screen | What was checked | Result |
| --- | --- | --- |
| Password reset (`/reset/confirm`) | Both fields have a `<label for>`; the refusal prints in a `role="alert"`; the success heading takes focus; no horizontal scroll at 320px. | Pass. |
| Landing page (`/`) | One `h1`, sections in reading order, skip link first, links carry a 24px hit area, nothing animates, so there is no motion to reduce. | Pass. |
| Findings list | The validation filter is a native `<select>` with its own label; loading is `role="status"` and errors `role="alert"`; the filter says it covers the rows loaded so far, so the count is not read as the review's total. | Pass. |
| Finding detail | Breadcrumb is a `nav` with an accessible name; the evidence block is a description list; a long locator wraps instead of scrolling the page at 320px. | Pass. |
| Evidence explorer | Each row's open button is named for the evidence it opens; the panel that opens above the list takes focus when it opens and hands it back to the row when it closes; the paging button is disabled while a page is loading. | Pass after a fix. Opening a row used to leave focus below the panel that had just appeared. |
| Reviews list | State badges sit beside the message they describe rather than replacing it; each link is named for the review it belongs to (`Open review s1`), not for the word "Open"; the 320px reflow check covers it. | Pass. |
| Project sections | One `nav` named "Project sections" on every project screen, exactly one link marked `aria-current="page"`, keyboard order following the visual order. | Pass. |
| Rename dialog | A native `<dialog>`, so focus is contained, Escape closes it and focus returns to the Rename button; the field has its own label; an empty or long name is marked `aria-invalid` and explained in an alert; the heading that carries the new name takes focus on success. | Pass. |
| Delete and restore | The confirmation is a native `<dialog>` with the project's name in its heading; the restore window is explained in text, not only in the warning colour; each outcome is written into a `role="status"` that also takes focus. | Pass. |
| Inventory | The snapshot picker is a native `<select>` with its own label; the file list is a plain list, each row a path, a language badge and a parse state, so the state is text and not only colour; the two empty states are different sentences rather than one; a long path wraps instead of scrolling the page at 320px, and takes its own line there rather than being squeezed beside the badges. Two further lists appear only when the answer carries them: what the review left out (each path with its reason in words, and an unknown code shown as the code itself), and the checks and the files they cover, derived from the per-file check ids. Each file row names the checks it is eligible for, and a check id is not split mid-word at 320px; it breaks at its hyphen, because the line naming it sits outside the path's break-anywhere cell and `frontend/src/modules/assessments/coverage/coverage-files.test.tsx` asserts that structure, since no pixel test would be honest here. | Pass. |
| Asset exposure and criticality | Each select points at its own visible label, its target is at least 24px tall, "unknown" is an offered answer and the text says what each answer changes. | Pass after a fix. Both selects were previously named by an `aria-label` that repeated the visible label, which reads the same thing twice in some screen readers. |

Not re-measured: the new screens use the colour tokens the earlier pass fixed (subtle text and the success tint in light
mode, control borders), so the measurements above carry over rather than being taken again. No screen reader and no
automatic check were used, for the reasons given below.

### What this audit does not cover

- **No assistive-technology pass.** No NVDA, JAWS or VoiceOver session was run, so the reading order and announcements are judged from the accessibility tree, not from a screen reader's speech. That is the largest remaining gap.
- **No third-party audit.** WCAG 2.2 AA has evidence behind it, not certification.
- **No automatic accessibility check in the unit suite.** The unit-suite axe check was removed on 4 Dec 2026 by Ibrahim Hamdy's decision. `frontend/e2e/a11y.spec.ts` runs axe-core 4.14.1 over 12 screens in both themes and fails on a serious or critical violation; the scan and report screens are covered by this manual pass as well.
- **Empty, loading and error states** were exercised where the demo data produced them, not each one systematically.
- **No cognitive or reading-level review**, and no test with browser zoom on a physical mobile device.

### Repeating it

Run the app (`npm run dev` in `frontend` against the API or the demo API), then walk the six screens at 1440px, 640px and 320px in both colour schemes, checking the measurements listed under "How it was measured". The contrast numbers come from the computed styles, so a token change shows up immediately; the checks are cheap to repeat after any visual change and belong in the same pull request as that change.
