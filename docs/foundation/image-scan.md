# Container image scan (F4)

Written 4 Dec 2026. What ran, what did not, and what the scan says today.

## What it does
`scripts/image_scan.sh` scans container images with Trivy and counts HIGH and CRITICAL findings that have a fix available
(`--ignore-unfixed`: a finding nobody can fix is not something this repository can act on). It prints one line per image, the
findings with the fixed version, and a table on the CI job summary. Trivy is the pinned release (0.77.0) downloaded from the
project's GitHub release and refused unless its SHA-256 matches the one in the script. It is not taken from a marketplace
action. Accepted findings go in `.trivyignore` with an `exp:` date. Nothing is accepted today.

The CI job `image-scan` builds the compose images and runs the script with no arguments, so it scans the images the stack uses.

## Report-only, on purpose
The script exits 0 on findings and when a scan cannot run (no network for the advisory database, a registry outage). So
the job cannot turn the pipeline red for a reason the repository cannot fix, and it says "INCOMPLETE" when a scan did not run.
`TRACEX_IMAGE_SCAN_GATE=1` makes it a gate: exit 1 on any finding, exit 2 when a scan could not run.

It stays report-only until the base images are pinned and refreshed on a schedule. Turn the gate on when a scheduled
rebuild brings the count to zero, or each remaining finding is in `.trivyignore` with a reason and an expiry.

## What it says today
Measured on 4 Dec 2026 against the registry images the Dockerfiles start from, with Trivy 0.77.0 and its advisory database of
that day. These are the base images only: the images CI builds also hold our code and Python packages, which this run did not scan.

| Base image | Used by | Fixable HIGH/CRITICAL | Critical |
|---|---|---|---|
| `python:3.12-slim` | API, migrate, maintenance, alerts, worker | 7 | 0 |
| `postgres:16` | database | 34 | 1 |
| `node:22-slim` | web build stage only (not in the final image) | 37 | 1 |
| `nginx:1.30-alpine` | web | 13 | 0 |

- The python findings are `openssl`, `libssl3t64`, `libzstd1` and `openssl-provider-legacy`, fixed in Debian packages that the
  image has not picked up yet. A rebuild picks them up when the upstream image does.
- The nginx image was the outlier: `1.27-alpine` had 80 fixable findings (3 critical). The web image now uses `1.30-alpine`
  (nginx.org's stable line on 4 Dec 2026), which scans at 13 and 0 critical (mostly `libxml2`, fixed in a newer Alpine package).
  The web image build was not run here (no Docker), so the CI `docker` job is the first real check of it.
- The postgres and node numbers are mostly OS libraries and the Go standard library of tools bundled in the image.

## What was and was not run
- Run: the pinned download and its checksum check (a wrong checksum is refused, exit 2), the scan of the four base images from a
  registry without Docker, the findings output, the Markdown summary, the gate exit codes (1 on findings, 2 when a scan could not
  run, 0 when report-only), and shellcheck on the script.
- Not run: a scan of the images this repository builds (there is no Docker on the authoring host), and the CI job itself. Its
  first real run is on the pull request.
- Not covered: secrets and Dockerfile misconfiguration scanning (`--scanners vuln` only), and anything that runs after build.
