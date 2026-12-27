#!/bin/bash
# Brings the tracker on a Synology NAS up to date (docs/nas.md). Run as root from DSM's Task Scheduler: folds in
# secrets sent from your computer, backs up the database, takes GitHub's main branch, rebuilds and restarts,
# then waits for the health check.
set -euo pipefail
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin

DIR=${TRACKER_DIR:-/volume1/docker/exercise-tracker}
APP=exercise-tracker-app-1
# Pinned by digest: it runs as root.
GIT_IMAGE=alpine/git:v2.56.1@sha256:e4b3f90659bd0bb4f68a3ebbefe976ec5d7b65e9299ec7f11448ecb876b719ec

cd "$DIR"
mkdir -p logs status
exec > >(tee -a "logs/update-$(date +%Y-%m-%d).log") 2>&1
echo "== $(date '+%Y-%m-%d %H:%M') update"

# One at a time. A lock older than 30 minutes was left by a crash.
find logs -maxdepth 1 -name update.lock -mmin +30 -exec rmdir {} \; 2>/dev/null || true
mkdir logs/update.lock 2>/dev/null || { echo "-- an update is already running"; exit 0; }

# What the app's Updates page and Claude read (tracker/updates.py).
report() {   # $1: file, $2: text
  printf '%s\n' "$2" > "status/$1.new"
  chmod 644 "status/$1.new"
  mv "status/$1.new" "status/$1"
}
finished() {
  local result=$?
  [ $result = 0 ] && report state "ok $(date +%s)" || report state "failed $(date +%s)"
  rmdir logs/update.lock
}
trap finished EXIT
report state "running $(date +%s)"

# Settings sent from your computer (send-to-nas.sh) land in import/ and go into secrets.env.
umask 077
put_secret() {   # $1: file, $2: KEY=value
  local key=${2%%=*}
  touch "$1"
  grep -v "^${key}=" "$1" > "$1.new" || true
  printf '%s\n' "$2" >> "$1.new"
  mv "$1.new" "$1"
}
if [ -f import/incoming-secrets.env ]; then
  while IFS= read -r line; do
    [ -n "$line" ] || continue
    key=${line%%=*}
    put_secret secrets.env "$line"
    echo "-- secret set: $key"
  done < import/incoming-secrets.env
  rm -f import/incoming-secrets.env
fi
umask 022
chmod 600 secrets.env
grep -q '^LOGIN_PASSWORD_HASH=' secrets.env || \
  { echo "-- no way to sign in yet: send a username and password with send-to-nas.sh"; exit 1; }
grep -q '^PUBLIC_URL=https://' secrets.env || \
  { echo "-- no address yet: send it with send-to-nas.sh"; exit 1; }

git() {
  docker run --rm -v "$DIR/app":/w -w /w "$GIT_IMAGE" "$@"
}

if [ "$(docker inspect -f '{{.State.Running}}' "$APP" 2>/dev/null || echo false)" = true ]; then
  docker exec "$APP" flask --app wsgi backup
else
  echo "-- the app wasn't running, so no backup first"
fi

git fetch --quiet origin main
git reset --quiet --hard origin/main
echo "-- code: $(git log -1 --format='%h %ad %s' --date=short)"

docker compose -p exercise-tracker -f app/deploy/nas/compose.yaml up -d --build --remove-orphans
docker image prune -f >/dev/null
# The NAS's Compose may be too old for --wait, so watch the health check.
for _ in $(seq 60); do
  status=$(docker inspect -f '{{.State.Health.Status}}' "$APP" 2>/dev/null || echo missing)
  [ "$status" = healthy ] && {
    report version "$(git log -15 --no-merges --format='%h %ad %s' --date=short)"
    echo "-- running and healthy"
    exit 0
  }
  sleep 3
done
echo "-- the app isn't healthy after 3 minutes ($status). Its last messages:"
docker logs --tail 40 "$APP" 2>&1
exit 1
