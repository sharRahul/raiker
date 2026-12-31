#!/usr/bin/env bash
# Install the packages the Linux command sandbox needs on a CI runner.
#
# A package mirror can stall without failing, which once held a job until its
# whole time limit ran out. Each download gets two minutes and three attempts.
# Only the downloads are cut short: stopping an install half way would leave the
# package database locked or broken for the next attempt.
set -euo pipefail

packages=(bubblewrap apparmor-profiles)

# Only Ubuntu's own archive: a third-party list on the image must not fail the job.
sudo find /etc/apt/sources.list.d -name 'microsoft*' -delete

for attempt in 1 2 3; do
  if sudo timeout --kill-after=10 120 apt-get update &&
    sudo timeout --kill-after=10 120 apt-get install -y --download-only "${packages[@]}"; then
    sudo apt-get install -y --no-download "${packages[@]}"
    sudo apparmor_parser -r /usr/share/apparmor/extra-profiles/bwrap-userns-restrict
    exit 0
  fi
  echo "::warning::Package download attempt $attempt of 3 failed or stalled"
  sleep "${RAIKER_CI_RETRY_DELAY:-10}"
done
echo "::error::The sandbox packages could not be downloaded in three attempts"
exit 1
