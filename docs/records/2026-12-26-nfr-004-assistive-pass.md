# What the browser hands assistive technology on two screens (26 December 2026)

NFR-004 is WCAG 2.2 AA. `docs/gaps.md` records what the row was still missing: no assistive-technology session had been
run against the product. This is the closest check that needs no person at the keyboard. It reads the accessibility tree
Chromium builds and hands to assistive technology, straight out of the browser over the DevTools protocol. That tree is
the interface a screen reader consumes: names, roles, states, landmarks and the order the keyboard moves in.

It is not a screen-reader session, and nothing below claims anyone heard anything.

## What ran

Branch `promotion/gate-and-restore` at `cd9021a`, frontend served by its own dev server:

```
cd frontend
npm ci
npx vite --host 127.0.0.1 --port 4173 --strictPort
```

The API was answered by route interception with fixed bodies, so the screens render full rather than loading or empty:
one project (`Alpha`), one completed scan, one uploaded source, no model connection. The two screens are the ones
`frontend/src/app/accessibility.test.tsx` covers, at 1366×900.

Playwright 1.66.1 drove **Chromium 161.0.8219.4** (Playwright build 1260, the full headless build). On each screen the
script read `Accessibility.getFullAXTree` for the page, and `Accessibility.getPartialAXTree` for every element the keyboard
can reach, which is the name and role the browser computes for that element. It then pressed Tab through two laps of each
screen, 20 presses on the sign-in screen and 58 on the project screen, recording the role and name that took focus at each
step, submitted the empty sign-in form to see what an error announces, and walked the rail to a second page and back to see
where focus lands.

The trees and the walk are kept as they came out:

- `ax-login.json`, `ax-login-after-empty-submit.json`, `ax-overview.json`: the full accessibility trees.
- `ax-report.json`: every reachable control with its computed name and role, the tab walk, and every check below.
- `ax-login.png`, `ax-login-errors.png`, `ax-overview.png`: the screens as they looked when the tree was read.

## The numbers

| | `/login` | `/projects/p1/overview` |
|---|---|---|
| `main` landmarks | 1 | 1 |
| `navigation` landmarks | **0** | 3 (`Primary`, `Breadcrumb`, `Project sections`) |
| `h1` | 1, "Sign in" | 1, "Alpha" |
| controls the keyboard can reach | 9 | 25 |
| controls with no name | 0 | 0 |
| form fields, all with a label | 2 ("Username or email", "Password") | 2 ("Source", "Model connection") |
| images, all with `alt` | none on the screen | 2, both `alt="TraceX"` |
| positive `tabindex` | none | none |
| reached by Tab, first lap | 9 of 9 | 25 of 25 |
| document title | `TraceX` | `TraceX` |
| focus on arrival | document body | `main#main` |

**What the sign-in screen announces on arrival.** The document title is `TraceX`. Focus stays on the document body, so
reading starts at the top: the skip link, then the banner, then the `h1` "Sign in", then the description "Sign in to
access your projects and security reviews."

**Its tab order**, one closed lap, every stop named:

```
link "Skip to content" -> link "TraceX home" -> link "Back to home" -> textbox "Username or email"
-> button "Forgot password" -> textbox "Password" -> button "Show password" -> button "Sign in"
-> button "Create an account"
```

**Errors are announced.** Submitting the empty form produced two live regions with `role="alert"` (assertive), carrying
"Enter your username or email." and "Enter your password.", each tied to its field by `aria-describedby`. The password
field also reads "Password" from its `label for`.

**What the project screen announces on arrival.** The document title is `TraceX`. Focus lands on the `main` landmark,
which has no name, so nothing names the page until the reader moves on. The landmark list is `main`, three navigations
(`Primary`, `Breadcrumb`, `Project sections`), the regions `Notifications`, `Projects`, `Alpha`, `Start a review`,
`Latest review` and `At a glance`, and two complementaries: `Project context`, and the rail's `aside`, which has no name.
The `h1` inside `main` is "Alpha"; the first heading in the whole tree is "Recent projects", from the rail.

**Its tab order**, one closed lap from the `main` landmark:

```
link "Home" (breadcrumb) -> link "Add source" -> link "Configure review" -> link "Overview" -> link "Input"
-> link "Assessments" -> link "Findings" -> link "Evidence" -> link "Coverage" -> link "Project settings"
-> combobox "Source" -> combobox "Model connection" -> button "Start review" -> link "Open the review"
-> link "Skip to content" -> link "Home" -> link "Projects" -> link "Models" -> link "Account settings"
-> button "Add project" -> link "Alpha" -> button "Actions for Alpha" -> button "Collapse navigation"
-> button "Account" -> button "Search workspace"
```

The second lap repeats the first stop for stop, so the cycle is closed: nothing is focus-trapped behind a pointer. Two
buttons in the tree carry no name and are not in the walk, `Open navigation` and the mobile `Search workspace`; both sit
inside the mobile bar, which is hidden at this width, and the browser marks them ignored. At a narrow width they would be
read by their `aria-label`.

## Findings

**F1. Every route has the same document title.** `document.title` is `TraceX` on `/login`, on `/home` and on
`/projects/p1/overview`. A reader hears the title on arrival, and a window list, a tab strip or a history list shows every
page of the product under one name. WCAG 2.2 **2.4.2 Page Titled** is Level A and asks each page's title to describe its
topic. What the two screens should announce is the page, then the product: "Sign in · TraceX" and "Alpha · TraceX".

**F2. The sign-in screen has no navigation landmark.** Its two header links, `TraceX home` and `Back to home`, sit in
`header.auth-header` with no `nav` element, so the landmark list is banner, main, complementary and no navigation. A
reader who moves by landmark finds none on that screen. WCAG 2.2 does not require a navigation landmark on a page with two
header links, which is why this is recorded as a finding and not as a failed check: the fix is to wrap those two links in
`<nav aria-label="Site">`, or to accept that they are chrome.

**F3. A cold load of the project screen leaves focus on the main landmark.** `RouteTransition` focuses
`main.querySelector("h1") ?? main` when the address changes, and on a first load the project has not arrived yet, so
there is no `h1` to focus and the fallback `main#main` takes it. After a client-side navigation the heading does get
focus: the rail's Home link moved focus to the `h1` "Welcome, owner", and Back moved it to the `h1` "Alpha". A reader who
arrives by deep link or reload is placed on an unnamed landmark and does not hear the project's name until they move to
headings. What should be announced on arrival is the heading, "Alpha".

## What it does not establish

- **No screen reader was running and nobody listened.** The tree is the interface, not the announcement. NVDA, JAWS and
  Narrator each decide how to phrase a name, role and state, how much of the tree to read on arrival, and what to do with
  a live region. Nothing here says what any of them says out loud.
- **Two screens at one width.** The mobile drawer, the command palette, intake, findings, evidence, coverage, scan detail
  and settings were not read. `frontend/e2e/a11y.spec.ts` runs axe over twelve screens in both colour schemes and stays the
  wider, shallower check.
- **Fixed bodies.** Only one project with one finished scan was on screen. Empty, loading and error states were not read,
  apart from the sign-in validation errors.
- **Not in a tree at all.** Contrast, focus visibility, reflow, target size and motion are properties of pixels and
  timing; the accessibility tree says nothing about them.
- **A name is not a good name.** Every check here asks whether a name exists. Whether "Source" or "Model connection" tells
  a reader what the control does is a judgement this cannot make.

## Verdict

Both screens **pass** every check that was run: one `main` landmark and one `h1` each, every reachable control named,
every field labelled, errors announced, no positive `tabindex`, every image accounted for, and a closed tab cycle that
reaches every control. Three findings stand outside those checks and are left to the branch owner: F1 is the one that
bears on the WCAG 2.2 AA claim, because 2.4.2 is Level A and no route has its own title.

## The same checks again, after the three fixes (26 December 2026)

F1, F2 and F3 were fixed on the same branch, `promotion/gate-and-restore`, in `09fb6a04`, and every check above was run
again the same way: the dev server, Playwright 1.66.1 driving Chromium 161.0.8219.4 at 1366×900, the accessibility tree
read over the DevTools protocol, the same fixed bodies, and a Tab walk of each screen (20 presses on sign-in, 58 on the
project screen).

**What changed.**

- **F1.** `frontend/src/app/router/PageTitle.tsx` derives the title from the address. `PublicTitle` sits above the session
  gate for the public pages and the not-found page; `WorkspaceTitle` sits in `AppLayout`, where the session and the
  project's name are readable. The name is read from the cache the screen has already filled (`useCachedProject`, with
  `enabled: false`), so a title costs no request. `frontend/src/app/accessibility.test.tsx` now walks the route tree and
  fails if any declared address has no title, or if two addresses share one.
- **F2.** `header.auth-header` in `AuthLayout` wraps its two links in `<nav aria-label="Site">`.
- **F3.** `RouteTransition` focuses the heading when the page has one, and otherwise lands on the landmark and watches it
  with a `MutationObserver` until a heading arrives, then moves the reader there. The observer disconnects on the first
  heading, and also when the reader has moved focus themselves, whose choice wins. No timer is involved.

**The numbers, after the fixes.**

| | `/login` | `/projects/p1/overview` |
|---|---|---|
| `main` landmarks | 1 | 1 |
| `navigation` landmarks | 1 (`Site`) | 3 (`Primary`, `Breadcrumb`, `Project sections`) |
| `h1` | 1, "Sign in" | 1, "Alpha" |
| controls the keyboard can reach | 9 | 23 |
| controls with no name | 0 | 0 |
| form fields, all with a label | 2 ("Username or email", "Password") | 1 ("Model connection") |
| images without `alt` | 0 | 0 |
| positive `tabindex` | none | none |
| document title | `Sign in · TraceX` | `Alpha · TraceX` |
| focus on arrival | document body | `h1` "Alpha" |

The project screen reads 23 reachable controls rather than 25 because this pass counted only the nodes the browser hands
to assistive technology; the two unnamed buttons in the mobile bar are marked ignored at this width, as before.

**F1 is closed.** Every route now names itself: `Sign in · TraceX` on the sign-in screen, `Alpha · TraceX` on the project
screen, `Home · TraceX` after the rail's Home link. The walk over the route tree covers all of them, including the ones
this pass did not open.

**F2 is closed.** The sign-in screen's landmark list is now banner, main, complementary and one navigation named `Site`,
and both of its header links are inside it.

**F3 is closed.** A cold load of `/projects/p1/overview` lands on the `h1` "Alpha" instead of the unnamed `main`. A
client-side move still lands on the arriving page's heading: the rail's Home link put focus on the `h1` "Welcome to
TraceX" with the title `Home · TraceX`, and Back put it on the `h1` "Alpha" with the title `Alpha · TraceX`.

**Nothing new was found.** Both screens still pass every check that was run: one `main` landmark and one `h1` each, every
reachable control named, every field labelled, errors announced, no positive `tabindex`, no image without `alt`, and a
closed tab cycle that reaches every control. Errors on the sign-in screen still arrive as two `role="alert"` regions,
"Enter your username or email." and "Enter your password.". The one thing unchanged from the pass above is the rail's
`h2` "Recent projects", which still comes before the page's `h1` in the tree; it is a heading order this check reads but
does not judge.

The limits in "What it does not establish" still apply to this pass, and this pass read the same two screens at the same
width.
