#!/usr/bin/env bash
set -euo pipefail

if [[ "${TAXI_LOAD_DEMO_DATA:-0}" == "1" ]]; then
    clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" \
        --multiquery < /opt/taxi/demo_trips.sql
fi
