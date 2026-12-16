#!/usr/bin/env bash
set -euo pipefail

: "${SUPERSET_ADMIN_USER:?set SUPERSET_ADMIN_USER in .env}"
: "${SUPERSET_ADMIN_PASSWORD:?set SUPERSET_ADMIN_PASSWORD in .env}"
: "${SUPERSET_ADMIN_EMAIL:?set SUPERSET_ADMIN_EMAIL in .env}"

superset db upgrade

# FAB treats an existing user as success. It also reports a failed insert in its output.
admin_result=$(superset fab create-admin \
    --username "$SUPERSET_ADMIN_USER" \
    --firstname Taxi \
    --lastname Admin \
    --email "$SUPERSET_ADMIN_EMAIL" \
    --password "$SUPERSET_ADMIN_PASSWORD")
if [[ "$admin_result" == *"No user created an error occurred"* ]]; then
    echo "Superset could not create the configured administrator" >&2
    exit 1
fi

superset init
exec /app/docker/entrypoints/run-server.sh "$@"
