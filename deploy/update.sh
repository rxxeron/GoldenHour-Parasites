#!/bin/bash
# Runs on the server every 20 seconds. Puts the newest tested version online, or the last good one if it fails.
set -uo pipefail
cd "$(dirname "$0")/.."

GOOD=deploy/.last-good
FAILED=deploy/.last-failed

start() {
  git checkout --quiet --force --detach "$1" || return 1
  cd deploy || return 1
  VERSION=$1 docker compose up -d --build --wait --wait-timeout 120
  local result=$?
  cd ..
  return $result
}

main() {
  git fetch --quiet --force origin live:refs/remotes/origin/live || return 0
  local new good
  new=$(git rev-parse origin/live)
  good=$(cat "$GOOD" 2>/dev/null)
  if [[ "$new" == "$good" || "$new" == "$(cat "$FAILED" 2>/dev/null)" ]]; then
    return 0
  fi
  echo "Starting $new"
  if start "$new"; then
    echo "$new" > "$GOOD"
    docker image prune --force > /dev/null
    echo "Online: $new"
  else
    echo "$new" > "$FAILED"
    echo "$new did not start"
    if [[ -n "$good" ]]; then
      echo "Going back to $good"
      start "$good"
    fi
  fi
}

# Bash has read all of this before it runs, so a new version may replace this file
main
exit
