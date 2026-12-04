# Web accessibility: the B7 re-audit of the screens added after B5

`web-accessibility-audit.md` covers the six screens that existed on 4 December 2026. This note covers what was added after them: the GitHub intake screen, the model connection picker on the project workspace, the code-sharing switch in settings and the additions to the report screen (model use, not applicable, exclusions, limitations). It was run on 4 December 2026 on the branch that adds this file, which starts from `main` at 4a4e783.

## What was run

All of it is in `apps/web/e2e/a11y-new-screens.spec.ts`, so it can be repeated with `npx playwright test e2e/a11y-new-screens.spec.ts`. The API is answered by route interception, so the screens show fixed data.

- axe-core in headless Chrome (not jsdom), tags wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa and best-practice, with `color-contrast` and `target-size` switched on. Four screens, light and dark scheme, at 1280px and at 320px: 16 runs.
- A Tab walk on the intake screen, checking that every stop shows a focus outline.
- The model picker and the code-sharing switch focused and driven by keyboard.

A one-off script, not kept in the repository, also measured on the same four screens at 1280px and 320px: text spacing injected (line height 1.5, letter spacing 0.12em, word spacing 0.16em, paragraph spacing 2em) and horizontal overflow; interactive elements smaller than 24px in either direction; and, over a 40 press Tab walk, whether the focused element was covered by another element.

## Results

| Check | Result |
| --- | --- |
| axe, 16 runs | 6 runs failed on the first pass, for two defects (below). After the fixes, 16 of 16 pass. |
| 1.4.12 Text spacing | No horizontal overflow and no clipped text on the four screens at either width. The only clipped element reported was the visually hidden table caption on the report, which is not shown. |
| 2.5.8 Target size | One element under 24px on settings: the code-sharing checkbox is 16x16. It sits 12px from the next target, so it passes by the spacing exception, which axe also accepted. The report's scan link is 17px wide and 24px tall, inline in text. Everything else was 24px or more. |
| 2.4.7 Focus visible | Every Tab stop on the intake screen shows an outline of 1px or more. |
| 2.4.11 Focus not obscured | In the 40 press walk on each of the four screens at both widths, no focused element was covered by another element. |
| 2.1.1 Keyboard | The picker takes ArrowDown and the switch takes focus and keeps it; the intake form is reachable stop by stop. |

## What it found and fixed

1. **The Rotate key button's accessible name did not contain its visible text** (WCAG 2.5.3 Label in Name). The visible text is "Rotate key", the name was "Rotate openrouter key". It is now "Rotate key for openrouter". Two unit tests that looked the button up by its old name follow the new one.
2. **The coverage table on the report scrolls sideways at 320px and the scroll region could not be reached with the keyboard** (WCAG 2.1.1). The wrapper is now a labelled region with `tabindex="0"` and a visible focus outline.

## What this does not cover

- No screen reader was used, as in the first audit. Names and roles are judged from axe and the accessibility tree; no speech output was heard.
- The data is the fixed data of the mocked API. Empty, loading and error states are covered by the jsdom axe suite in `apps/web/src/app/a11y-states.test.tsx`, not by the browser run.
- axe ran on Chrome and on Playwright's WebKit (18 passed on each). It crashed headless Firefox on roughly half of the runs on a one-CPU, 2 GB machine, so Firefox is not audited with axe and is not claimed. The accessibility tree check (`e2e/a11y-tree.spec.ts`) ran on Chromium, Firefox and WebKit.
- Contrast is whatever axe computes in the page. The token-level numbers in the first audit were not re-measured.
- No test on a physical phone, no browser zoom pass, no third-party audit.
