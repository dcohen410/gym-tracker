#!/bin/bash
# Runs the update when the tracker asks for one (its Updates page, or Claude). DSM's Task Scheduler runs this
# as root every 5 minutes ("Exercise Tracker update requests", docs/nas.md). The app only leaves a file in
# data/, whose contents are ignored; it never gets to run anything. Nothing here writes to data/, which the
# app controls: what the app reads back is in status/, which it can't change.
set -euo pipefail
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin

DIR=${TRACKER_DIR:-/volume1/docker/exercise-tracker}
cd "$DIR"
umask 022
mkdir -p logs status

date +%s > status/watcher.new && mv status/watcher.new status/watcher   # so the app can tell this is running

[ -f data/update-requested ] || exit 0
[ -z "$(find logs -maxdepth 1 -name update.lock -mmin -30)" ] || exit 0   # one's running: this one waits its turn
rm -f data/update-requested

# Run a copy: the update replaces app/, this script and update.sh included, while it runs.
cp app/deploy/nas/update.sh logs/update-run.sh
exec bash logs/update-run.sh
