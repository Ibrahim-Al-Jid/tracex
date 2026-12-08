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

## Modules, and the walls between them

`frontend/src/modules` holds one folder per product area: account, assessments, authentication, home, intake, landing,
models, projects and settings. Each is a module with a public door, its index.ts. Anything outside the module imports
from that file and from nowhere else, so a file that moves inside a module is a change in one place.

Three shapes are the same in every module:

- a pages directory holds the screens the router mounts, one file per route. `frontend/src/app/router` names those files
  directly, because a lazy route has to load one screen and not the module's whole surface.
- the domain folders hold what the screens are made of: an api file per area, the hooks that call it, and the panels
  and tables a page composes.
- the index.ts re-exports the surface other modules use: hooks, api types and components. Pages stay out of it, which
  is what keeps two modules that use each other's hooks from forming a cycle.

The direction is enforced rather than suggested. `frontend/src/testing/architecture.test.mjs` resolves every import,
including the @/ form, and fails when shared code depends on app or modules, when a module depends on anything under
the app directory, and when anything outside a module names a file inside it instead of its index.ts. One case in that
file proves each of those checks fires, so a rule that stopped working shows up as a failing test rather than as a
quiet pass.

The count is published rather than argued. `scripts/count-boundaries.py` counts every import that reaches past a
module's door, and it prints three numbers because the test and the list read different scopes. A module is a folder
directly under `frontend/src/modules`. An import counts when the file it resolves to sits inside `modules/<M>/` and the
importing file sits outside it, unless the target is that module's index.ts, which is the door. The three numbers are
every import with test files and type-only imports included, the same set without test files, and that set narrowed to
imports whose importer is itself inside another module. Run it from the repository root as
`python3 scripts/count-boundaries.py`; it reads the tree and writes nothing.

The theme the reader chose is applied by six inline lines in `frontend/index.html`, before the stylesheet and before
the module graph. It stays inline: a separate file would put a request before the first paint, and moving the read
into the bundle would paint the wrong theme first.

**The exception: assessments.** `frontend/src/modules/assessments` is one module holding six areas, coverage,
evidence, execution, findings, history and reports, each with its own api, hooks and screens. It stays one module on
purpose. The six areas share one contract surface (a review, its findings, its evidence and its report), one set of
query keys and one project scope, and they ship together; splitting them would put four or five barrels between a page
and the hooks it calls, and would turn the boundary question from "does this module depend on that one" into "which of
these six does this belong to", without removing a single dependency. The areas are folders, not modules: a change
inside one stays inside it, and anything another module needs goes through the module's index.ts.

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
