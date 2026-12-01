#!/usr/bin/env bash
#
# Самоинициализация Superset перед стартом сервера (по образцу референса).
# Стандартный CMD образа запускает только gunicorn и не выполняет `superset init`.
# Без init роль Admin остаётся без разрешений, и все API отдают 403 Forbidden.
set -euo pipefail

: "${SUPERSET_ADMIN_USER:?задай SUPERSET_ADMIN_USER в .env}"
: "${SUPERSET_ADMIN_PASSWORD:?задай SUPERSET_ADMIN_PASSWORD в .env}"
: "${SUPERSET_ADMIN_EMAIL:=admin@example.com}"

echo "[superset-entrypoint] db upgrade"
# Без "|| echo": если миграции упали (например, Postgres недоступен), контейнер должен упасть.
superset db upgrade

echo "[superset-entrypoint] admin (${SUPERSET_ADMIN_USER})"
superset fab create-admin \
    --username "${SUPERSET_ADMIN_USER}" \
    --firstname Admin \
    --lastname User \
    --email "${SUPERSET_ADMIN_EMAIL}" \
    --password "${SUPERSET_ADMIN_PASSWORD}" \
    || echo "[superset-entrypoint] admin уже существует"

echo "[superset-entrypoint] init (роли и разрешения)"
superset init

# Подключение к ClickHouse здесь НЕ создаётся: в референсе его пишет скрипт ensure_db.py
# прямо в SQLite, а у нас метабаза в Postgres. Подключение, датасеты и дашборд создаёт
# отдельный сервис провижининга через REST API (см. задание).

echo "[superset-entrypoint] запуск сервера"
exec /app/docker/entrypoints/run-server.sh "$@"
