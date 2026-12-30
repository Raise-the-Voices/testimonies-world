#!/usr/bin/env bash
# Frontend entrypoint: checks the settings, then starts node.
set -euo pipefail

for var in PORT HOST ORIGIN; do
    if [[ -z "${!var:-}" ]]; then
        echo "entrypoint: $var is required" >&2
        exit 1
    fi
done

echo "entrypoint: node listening on ${HOST}:${PORT} (origin=${ORIGIN}, base=${PUBLIC_BASE_PATH:-/})"
exec "$@"
