"""Метаданные Superset хранятся в PostgreSQL, кэш — в Redis."""

import os
from urllib.parse import quote

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]

SQLALCHEMY_DATABASE_URI = (
    "postgresql+psycopg2://{user}:{password}@postgres:5432/{db}".format(
        user=quote(os.environ["POSTGRES_USER"], safe=""),
        password=quote(os.environ["POSTGRES_PASSWORD"], safe=""),
        db=quote(os.environ["POSTGRES_DB"], safe=""),
    )
)

CACHE_CONFIG = {
    "CACHE_TYPE": "RedisCache",
    "CACHE_DEFAULT_TIMEOUT": 300,
    "CACHE_KEY_PREFIX": "superset_",
    "CACHE_REDIS_URL": "redis://redis:6379/0",
}
DATA_CACHE_CONFIG = {
    **CACHE_CONFIG,
    "CACHE_DEFAULT_TIMEOUT": 15,
    "CACHE_KEY_PREFIX": "superset_data_",
    "CACHE_REDIS_URL": "redis://redis:6379/1",
}
