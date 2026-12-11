#!/usr/bin/env bash
# Install bubblewrap, and do not let a third-party apt repository in the runner image decide whether the suite runs.
#
# The Ubuntu runner images ship an apt source for packages.microsoft.com, and it has answered 403 and "no longer signed"
# twice in one evening. `apt-get update` then fails as a whole, and every job that runs it - four test shards, three tool
# jobs, the corpus jobs, the isolation job - fails before its tests, on a package that comes from Ubuntu's own archive.
#
# So: try the install first, from whatever index the image already has, and only refresh the index if that fails. The
# refresh is retried, because the same registry-shaped flakiness applies to archive.ubuntu.com.
#
#   scripts/install_bubblewrap.sh
set -u

if sudo apt-get install -y --no-install-recommends bubblewrap; then
  exit 0
fi

for attempt in 1 2 3; do
  # A failure here is the third-party source, not ours: keep going and let the install decide.
  sudo apt-get update || echo "::warning title=apt update::apt-get update failed (attempt $attempt of 3)"
  if sudo apt-get install -y --no-install-recommends bubblewrap; then
    exit 0
  fi
  sleep $((attempt * 10))
done

echo "::error title=bubblewrap::bubblewrap could not be installed"
exit 1
