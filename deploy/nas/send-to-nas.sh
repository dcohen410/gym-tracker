#!/bin/bash
# Run on your computer (docs/nas.md). Sets the tracker's address, time zone, username and password, and if you ask, a
# new token for AI tools (MCP). The password is hashed here and only the hash is sent. It goes over SSH
# to the NAS's import folder, or with --save to a Desktop folder for uploading in File Station.
# The next run of setup.sh or update.sh picks it up.
set -euo pipefail

NAS=${NAS:-}   # like NAS=admin@nas.local
DEST=/volume1/docker/exercise-tracker/import
HERE=$(cd "$(dirname "$0")" && pwd)

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
umask 077
out="$tmp/incoming-secrets.env"
: > "$out"
[ -n "$NAS" ] || [ "${1:-}" = "--save" ] || { echo "Say which NAS: NAS=admin@nas.local $0 (or $0 --save)"; exit 1; }

read -r -p "The tracker's address, like https://gym.example.com (blank to keep it): " url
if [ -n "$url" ]; then
  [[ "$url" =~ ^https://[A-Za-z0-9.-]+$ ]] || { echo "It has to start with https:// and have nothing after the name."; exit 1; }
  echo "PUBLIC_URL=$url" >> "$out"
fi
read -r -p "Your time zone, like Australia/Sydney (blank to keep it): " zone
if [ -n "$zone" ]; then
  [[ "$zone" =~ ^[A-Za-z0-9_+/-]+$ ]] || { echo "That doesn't look like a time zone."; exit 1; }
  echo "TZ=$zone" >> "$out"
fi

read -r -p "Username to sign in with (blank to keep the NAS's sign-in): " user
if [ -n "$user" ]; then
  [[ "$user" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "Letters, numbers, dots and dashes only."; exit 1; }
  while :; do
    read -rs -p "Password (a long passphrase): " pw1; echo
    read -rs -p "The same password again: " pw2; echo
    [ "$pw1" = "$pw2" ] && [ ${#pw1} -ge 12 ] && break
    echo "They didn't match, or it's shorter than 12 characters. Try again."
  done
  hash=$(printf '%s\n' "$pw1" | python3 "$HERE/../../tracker/passwords.py")
  unset pw1 pw2
  { echo "LOGIN_USER=$user"; echo "LOGIN_PASSWORD_HASH=$hash"; } >> "$out"
fi
read -r -p "Make a new token for AI tools (MCP)? It replaces any old one. [y/N] " make
if [ "$make" = y ] || [ "$make" = Y ]; then
  token=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
  echo "MCP_TOKEN=$token" >> "$out"
  echo
  echo "The token, shown once. Save it in your password manager now, then clear this window:"
  echo "  $token"
  echo
fi
[ -s "$out" ] || { echo "Nothing to send."; exit 0; }

if [ "${1:-}" = "--save" ]; then
  folder="$HOME/Desktop/Exercise Tracker for NAS"
  mkdir -p "$folder" && cp "$out" "$folder/" && open "$folder"
  echo "Upload the file to docker › exercise-tracker › import in File Station, then delete the Desktop folder."
  exit 0
fi
echo "Sending to $NAS (it asks for the NAS password)…"
ssh "$NAS" "umask 077 && mkdir -p $DEST && cat > $DEST/incoming-secrets.env" < "$out"
echo "Sent. Now run Exercise Tracker update on the NAS."
