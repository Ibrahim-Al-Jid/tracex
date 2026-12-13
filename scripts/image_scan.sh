#!/usr/bin/env bash
# Scan container images for known vulnerabilities with Trivy. F4 (image scan).
#
#   scripts/image_scan.sh [image ...]      default: every image `docker compose config --images` lists
#
# Counts HIGH and CRITICAL findings that have a fix available (--ignore-unfixed: a finding nobody can fix is not
# something this repository can act on). Prints one line per image, the findings table when there are any, and the same
# as Markdown on $GITHUB_STEP_SUMMARY when that is set.
#
# Report-only by default: exit 0 whether or not there are findings, and also when the scan itself could not run (no
# network for the advisory database, for example), which it says loudly. TRACEX_IMAGE_SCAN_GATE=1 turns it into a gate:
# exit 1 on any finding, exit 2 when a scan could not run. It is report-only in CI today because the base images
# (python, postgres, node, nginx) are moving tags that carry fixed findings the repository cannot fix by itself; see
# docs/operations.md for the numbers and the condition for turning the gate on.
#
# Trivy is not taken from an action or a package index: this downloads the pinned release tarball and refuses to run it
# unless its SHA-256 matches the value below (checked against the release's own checksums file). TRIVY_BIN uses a
# binary you already have instead. Accepted findings go in .trivyignore with an `exp:` date, so each one expires.
# Extra Trivy arguments (for example `--image-src remote` to scan registry images without Docker) go in TRIVY_ARGS.
set -uo pipefail

# The Trivy pin is the record's, not this script's: catalog/tools/trivy.json is the source and tool-pins.env is generated
# from it, so the binary this script downloads is the one the worker image installs.
pins="$(dirname "$0")/../catalog/tools/tool-pins.env"
[ -r "$pins" ] || { echo "tool pins missing at $pins" >&2; exit 2; }
# shellcheck disable=SC1090,SC1091  # generated: following it needs -x, and the pins check proves its contents
. "$pins"
# The two names below are the generated file's. They do not match the lower-case locals they are assigned to, which is
# what SC2153 is for, so it is turned off for these two lines rather than renaming the file's keys.
# shellcheck disable=SC2153
trivy_version="$TRIVY_VERSION"
# shellcheck disable=SC2153
trivy_sha256="$TRIVY_SHA256"
here="$(cd "$(dirname "$0")/.." && pwd)"
gate="${TRACEX_IMAGE_SCAN_GATE:-0}"
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT

trivy="${TRIVY_BIN:-}"
if [ -z "$trivy" ]; then
  [ "$(uname -s)-$(uname -m)" = "Linux-x86_64" ] || { echo "no pinned Trivy for $(uname -s)-$(uname -m); set TRIVY_BIN" >&2; exit 2; }
  url="https://github.com/aquasecurity/trivy/releases/download/v${trivy_version}/trivy_${trivy_version}_Linux-64bit.tar.gz"
  curl -fsSL --retry 3 --max-time 120 -o "$work/trivy.tgz" "$url" || { echo "could not download Trivy" >&2; exit 2; }
  echo "${trivy_sha256}  $work/trivy.tgz" | sha256sum -c --quiet - || { echo "Trivy download does not match the pinned SHA-256" >&2; exit 2; }
  tar -xzf "$work/trivy.tgz" -C "$work" trivy && trivy="$work/trivy"
fi

if [ "$#" -gt 0 ]; then images=("$@"); else
  mapfile -t images < <(cd "$here" && docker compose config --images | sort -u)
fi
[ "${#images[@]}" -gt 0 ] || { echo "no images to scan" >&2; exit 2; }

ignore=(); [ -f "$here/.trivyignore" ] && ignore=(--ignorefile "$here/.trivyignore")
summary="${GITHUB_STEP_SUMMARY:-/dev/null}"
found=0; failed=0
{ echo "### Image scan (Trivy ${trivy_version}, HIGH and CRITICAL with a fix available)"; echo; echo "| Image | Findings | Critical |"; echo "|---|---|---|"; } >> "$summary"
for img in "${images[@]}"; do
  out="$work/$(printf '%s' "$img" | tr -c 'A-Za-z0-9' _).json"
  # shellcheck disable=SC2086 # TRIVY_ARGS is a list of flags on purpose
  if ! XDG_CACHE_HOME="${XDG_CACHE_HOME:-$work/cache}" "$trivy" image --quiet --skip-version-check --scanners vuln \
        --severity HIGH,CRITICAL --ignore-unfixed "${ignore[@]}" --format json --output "$out" ${TRIVY_ARGS:-} "$img" 2>"$work/err"; then
    echo "SCAN FAILED  $img: $(tail -n 3 "$work/err" | tr '\n' ' ')"
    echo "| $img | scan could not run | |" >> "$summary"; failed=1; continue
  fi
  read -r n crit < <(python3 - "$out" <<'PY'
import json, sys
v = [x for r in json.load(open(sys.argv[1])).get("Results") or [] for x in r.get("Vulnerabilities") or []]
print(len(v), sum(1 for x in v if x["Severity"] == "CRITICAL"))
PY
)
  echo "$img: $n fixable HIGH/CRITICAL ($crit critical)"
  echo "| $img | $n | $crit |" >> "$summary"
  if [ "$n" -gt 0 ]; then
    found=$((found + n))
    python3 - "$out" <<'PY'
import json, sys
seen = set()
for r in json.load(open(sys.argv[1])).get("Results") or []:
    for x in r.get("Vulnerabilities") or []:
        k = (x["PkgName"], x["VulnerabilityID"])
        if k not in seen:
            seen.add(k)
            print(f'  {x["Severity"]:8} {x["VulnerabilityID"]}  {x["PkgName"]} {x["InstalledVersion"]} -> {x.get("FixedVersion", "?")}')
PY
  fi
done

if [ "$failed" = 1 ]; then echo "WARNING: at least one image could not be scanned; the result is incomplete" >&2; fi
if [ "$gate" = 1 ]; then
  [ "$failed" = 0 ] || exit 2
  [ "$found" = 0 ] || { echo "GATE: $found fixable HIGH/CRITICAL findings" >&2; exit 1; }
fi
if [ "$failed" = 1 ]; then echo "image scan INCOMPLETE: $found fixable HIGH/CRITICAL findings in the images that were scanned (gate ${gate})"; exit 0; fi
echo "image scan done: $found fixable HIGH/CRITICAL findings across ${#images[@]} images (gate ${gate})"
exit 0
