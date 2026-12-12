#!/usr/bin/env bash
# Pull images with a backoff, because the registry in front of them is somebody else's service.
#
# Docker Hub answered 500 and 504 for a bearer token twice in one evening, and each answer failed a job before any of
# this repository's code ran: a service container cannot be retried from a step (the runner starts it first), but a pull
# a step makes can. Four attempts over about two minutes rides out the shape of failure seen so far; anything longer is
# an outage and a re-run is the honest remedy.
#
#   scripts/pull_with_retry.sh docker postgres:16.16 python:3.12-slim
#   scripts/pull_with_retry.sh podman debian:bookworm-slim
#
# Exit 0 when every image is in the local store, 1 otherwise, naming the ones that never arrived.
set -u

tool="${1:?usage: pull_with_retry.sh <docker|podman> <image> [image ...]}"
shift
[ "$#" -gt 0 ] || { echo "no image named" >&2; exit 2; }

failed=()
for image in "$@"; do
  pulled=0
  for attempt in 1 2 3 4; do
    if "$tool" pull "$image"; then
      pulled=1
      break
    fi
    echo "::warning title=pull retry::$tool pull $image failed (attempt $attempt of 4)"
    [ "$attempt" -lt 4 ] && sleep $((attempt * 20))
  done
  [ "$pulled" -eq 1 ] || failed+=("$image")
done

if [ "${#failed[@]}" -gt 0 ]; then
  echo "::error title=pull failed::the registry did not serve: ${failed[*]}"
  exit 1
fi
