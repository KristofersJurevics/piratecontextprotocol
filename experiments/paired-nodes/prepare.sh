#!/usr/bin/env bash
# Run from a fresh trial directory as UID 1000 or root with access to Docker.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
: "${PAIR_ORIGIN:?Supply the public origin}"
: "${COMPOSE_PROJECT_NAME:?Give this pair a unique name}"
stack=(docker compose -f compose.yaml)
if [[ "${PAIR_EDGE:-0}" == 1 ]]; then stack+=(-f edge.yaml); fi
"${stack[@]}" config -q
for role in buyer dispatch; do
  test ! -e "data/$role/pcp.db" || { echo "Use a fresh trial directory" >&2; exit 1; }
  install -d -m 700 -o 1000 -g 1000 "data/$role"
done
staging=$(mktemp -d)
trap 'unlink "$staging/buyer" 2>/dev/null || true; unlink "$staging/dispatch" 2>/dev/null || true; rmdir "$staging"' EXIT
for role in buyer dispatch; do
  "${stack[@]}" run --rm --no-deps -T "$role" python /lab/node.py init < "$role.json" > "$staging/$role"
done
"${stack[@]}" run --rm --no-deps -T buyer python /lab/node.py pair < "$staging/dispatch"
"${stack[@]}" run --rm --no-deps -T dispatch python /lab/node.py pair < "$staging/buyer"
"${stack[@]}" up -d --wait --wait-timeout 75
