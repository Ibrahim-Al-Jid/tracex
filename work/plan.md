# TraceX visual refresh

The supplied still leads the visual system for the product. The supplied video leads the public landing hero. In the
video, headline and actions sit on the left of a nocturnal orbital scene, with three capability cards directly below.
The corrected Phase 1 extracts the scene from the supplied video as a static WebP and uses live HTML for the copy and
controls. The authentication screen uses the shield from the supplied still and has its own `/login` route.

The router declares 19 paths after adding `/login`, including four redirects and the fallback. Scope the refresh to the
15 rendered views and their interaction states.

| Step | Prerequisite | Owner | Deliverable and acceptance | Status |
| --- | --- | --- | --- | --- |
| 1. Landing and visual foundations | Reference and route review | Codex | Laptop-first landing with the orbital scene from the video, capability cards and an independent login page. Verify the fold at 1280×720 and 1366×768, keyboard navigation and authentication journeys. | Done |
| 2. Project workspace | Step 1, user authorization | Codex | Apply the reference's sidebar, panel and status treatments to the project list, overview and upload, GitHub intake, review list, review workspace and scan activity. Verify loading, empty, failure, partial and successful states. | Done |
| 3. Evidence, reports and supporting screens | Step 2, user authorization | Codex | Extend the shared system to finding detail, evidence, coverage, report and settings pages, password-reset confirmation and the fallback screen. Verify laptop layouts, narrow reflow, keyboard access, evidence locators and real report export. | Done |

## Hero artwork

The current landing draws the reference chase in Canvas. The armored scout and hooded runner have separate running
cycles, the scanner follows them, and the night Earth rotates behind the track. The globe uses a resized NASA Earth
Observatory Black Marble 2016 global color map. [Source imagery](https://science.nasa.gov/earth/earth-observatory/earth-at-night/maps/)

The Phase 1 landing used `frontend/public/images/trace-reference.webp`, a crop from the frame near 5.3 seconds of the
supplied MP4. An earlier iteration used the built-in ImageGen tool with the prompt below.

> Create a single wide 16:9 cinematic stylized 3D concept-art plate for a premium cybersecurity product website hero. Full bleed original illustration, not a webpage mockup. Near-black ink and deep indigo space; enormous dark planet with glowing amethyst and electric pink city-lights, its cold blue rim arcing behind the action in the right half. On the right, a sleek graphite armored scout with discrete violet suit lights sprints across a reflective futuristic orbital track while a darker, distant polygonal runner leaves a subtle digital trail farther to the right. Violet/fuchsia light ribbons tracing the track, atmospheric nocturnal lighting, a few brilliant reflections, cinematic depth and detail without visual noise. Strong lateral movement. Place both figures between 55% and 91% of width and in the middle-to-lower half of frame, large and clearly silhouetted. The leftmost 40% should fade almost completely into dark indigo negative space with only a little faint nebula so overlaid live copy will be readable. Lower corners fade toward black. Color scheme #0b0818 with plum, magenta, violet, selective starlight blue. No weapons, no words, no letters, no watermark, no UI, no border, no screenshot. Beautiful high-end game-cinematic lighting and restrained, intentional color grading.

## First iteration verification

- Production Docker build and local deployment succeeded. Chrome loaded the live hero and passed layout, keyboard
  skip navigation and sign-in anchor checks at 1440, 390 and 320 CSS pixels.
- Vitest passed all 219 tests. Six Playwright journeys passed, covering sign-in, recovery and the narrow layout.
- The refresh uses a landing-scoped dark palette and the existing authentication form. Stages 2 and 3 are planned.

## Corrected Phase 1 verification

- Verified commit `3eb6aa3`, built the frontend and started the local Docker stack. Chrome confirmed all three
  capability cards fit above the fold at 1280×720, 1366×768 and 1440×900. It also verified the dedicated login page,
  password-reset mode and signed-out redirect from a protected route against the running app.
- All 31 mocked Playwright journeys passed. The full Vitest run passed 218 of 219 tests. The project navigation
  suite passed all six cases on an isolated rerun after the earlier query timed out while the screen still loaded.
- Publish the full project after all three frontend stages are implemented and verified.

## Phase 2 verification

- Production Docker build and local web deployment succeeded. Chrome verified the six workspace views at 1280×720,
  1366×768 and 1440×900 without horizontal overflow. The overview also rendered in light mode.
- An isolated browser account on the local stack created a project, rejected a non-ZIP drop, uploaded a valid ZIP
  by drag-and-drop, finished a review and downloaded its stored JSON report.
- All 31 mocked Playwright journeys passed, including GitHub intake, failed review handling and narrow layout.
  The local GitHub account lookup returned a connectivity error, so a live repository import remains unverified.
- ESLint and all 220 Vitest tests passed. The tests verify that a partial review links to its report and that the source
  picker offers one entry per source.

## Phase 3 verification

- The production Docker build and local deployment succeeded. Chrome verified the seven remaining views at
  1280×720, 1366×768, 1440×900, 390×844, and 320×720 with no page-level horizontal overflow.
- A review from the repository's test ZIP produced three findings and 22 check outcomes. Its JSON export named the
  same scan. The coverage screen showed the completed state and used the report's pinned source version.
- Chrome verified a stored evidence locator and full digest, focus on the detail when opened, restoration to the row
  when closed, the legacy report link's query and fragment, invalid reset-token handling, and the 404 home action.
- ESLint and all 32 Playwright journeys passed. Vitest passed 208 of 220 tests in the concurrent run. All 59 tests
  in the six affected files passed when rerun in isolation.
- Published `update/tracex-latest` to GitHub and verified that the remote head matched local commit `711a425`.

## Animated landing verification

- The production frontend build and ESLint passed. The local web container was rebuilt and includes the map texture.
- Offline Canvas rendering verified a full globe rotation wraps to the same image, the globe orientation changes,
  the two figures move, and the scene can draw before the texture loads.
