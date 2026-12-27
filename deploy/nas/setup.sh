#!/bin/bash
# First-time set-up of /volume1/docker/exercise-tracker on a Synology NAS (docs/nas.md). Upload this file to that
# folder and run it as root from DSM's Task Scheduler. Safe to run again: it never replaces a secret that's
# already there. It makes the folders and a SECRET_KEY, takes the code, then hands over to update.sh.
set -euo pipefail
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin

DIR=${TRACKER_DIR:-/volume1/docker/exercise-tracker}
REPO=${TRACKER_REPO:-https://github.com/dcohen410/gym-tracker.git}
GIT_IMAGE=alpine/git:v2.56.1@sha256:e4b3f90659bd0bb4f68a3ebbefe976ec5d7b65e9299ec7f11448ecb876b719ec

mkdir -p "$DIR"/logs "$DIR"/import "$DIR"/data "$DIR"/status
cd "$DIR"
exec > >(tee -a logs/setup.log) 2>&1
echo "== $(date '+%Y-%m-%d %H:%M') setup"

chown 10001:10001 data   # the app's user (Dockerfile)
if [ ! -f secrets.env ]; then
  umask 077
  echo "SECRET_KEY=$(openssl rand -hex 32)" > secrets.env
  umask 022
fi
chmod 600 secrets.env

[ -d app/.git ] || docker run --rm -v "$DIR":/w -w /w "$GIT_IMAGE" clone --quiet "$REPO" app
echo "-- the code is here: running update.sh"
exec bash app/deploy/nas/update.sh
