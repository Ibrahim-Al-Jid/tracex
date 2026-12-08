# The frontend

How the web screens are built, and the rules a change to them has to keep. The reasoning behind the design lives in
the blueprints; this is what is true of the tree.

## Where things are

- `frontend/src/design-system/tokens.css` holds every colour, radius and shadow as a custom property, in a light and a dark
  set. Nothing outside this file names a colour. A colour that changes in one place is a colour that cannot drift.
- `frontend/src/shared/ui` holds the primitives: button, badge, panel, toast, and the rest. A screen composes
  these rather than restyling a `div`.
- `frontend/src/app/router/routes.tsx` is the route tree, defined once.
- `frontend/src/app/router/router.tsx` builds that tree with each page loaded as its own chunk. This is the router that
  ships.
- `frontend/src/app/router/router.eager.tsx` builds the same tree with the pages already loaded, for the unit tests, which
  render a screen and read it in the same turn.
- `frontend/e2e` holds the browser journeys, which answer the API by route interception and need no backend.

## Colour: three roles, and what 60/30/10 means here

Three roles, one token each, plus a status ramp that stays out of the split:

- **Primary** is the neutral a page is made of: the canvas and the panels sitting on it.
- **Secondary** is the surface a panel, a card or a rail sits on, so one surface separates from another without a
  border doing all the work.
- **Accent** is the one thing that acts on a screen, or the one state a reader should find first.

60/30/10 is read here as visual weight, not as a paint ratio. The 60 is the page, the 30 is the panels, and the 10 is
what the eye should land on. On a dense workspace screen that last one is a pill, not a tenth of the area, so no screen
reaches ten percent accent. Painting a screen until a number arrives puts the colour on things that do not act.

A primary action does not need the accent to be the primary action. It carries weight through fill and border strength
in the neutral range: `strong` is the ink colour as a fill with the page colour as its label. Enabled and disabled have
to be tellable apart at a glance, which is why a disabled control keeps a boundary of its own instead of being the
enabled one faded.

Contrast is measured, not eyeballed. Every foreground/background pair in both themes is checked against the ratio its
size and weight require, and the accessibility run in `frontend/e2e/a11y.spec.ts` repeats the check on real screens.

## Motion

Motion is short and it explains a change rather than decorating one. Every transition is behind
`prefers-reduced-motion`: with it set, the same route change and the same control work and nothing animates. A control
that opens something looks clickable, and a panel that does nothing does not.

## Loading

Each page is its own chunk, so opening the workspace does not download the settings screens and the landing page does
not download the review workspace. The tree is defined once in `frontend/src/app/router/routes.tsx` and built from a map of
pages, so the shipped router and the test router cannot disagree; `frontend/src/app/router/routes.test.tsx` asserts that they
expose the same paths, render the same kind of thing at each path, and that every chunk resolves to the component the
tests render.

Data follows intent: pointing at a project in the list, by hover or by focus, fetches that project so opening it
renders instead of waits. A list of twenty projects fetches nothing until one is reached for.

## Copy

A screen says a thing once. A heading that already says it does not get a paragraph underneath repeating it, and two
buttons on one screen do not do the same job. Text that explains an absence the reader can see is not written down.

## Running the checks

From `frontend/`:

- `npm run lint`, `npm run typecheck`, `npm run build`, `npm test` (vitest, unit and component).
- `npm run test:e2e` for the browser journeys, including the accessibility run. It starts its own dev server on
  127.0.0.1:4173 and answers the API by route interception.
- `npm run check:types` compares the committed contract types with the contract they are generated from.

The two runners stay apart: vitest excludes `e2e/`, and a test that needs a browser belongs in `e2e/`.
