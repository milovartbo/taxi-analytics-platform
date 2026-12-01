"""Настройки Superset: метабаза в Postgres, кэш в Redis, секреты из окружения.

TODO (коллега): проверь, что имена переменных совпадают с docker-compose и .env.example.
"""

import os
from urllib.parse import quote_plus

# Обязательный секрет. Без значения в окружении Superset не должен стартовать.
SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]

# Метабаза (Postgres). Пароль экранируем: в нём могут быть спецсимволы.
SQLALCHEMY_DATABASE_URI = "postgresql+psycopg2://{user}:{password}@{host}:5432/{db}".format(
    user=quote_plus(os.environ["POSTGRES_USER"]),
    password=quote_plus(os.environ["POSTGRES_PASSWORD"]),
    host=os.environ.get("POSTGRES_HOST", "postgres"),
    db=os.environ["POSTGRES_DB"],
)

# Кэш (Redis): метаданные и результаты запросов в разных базах Redis.
REDIS_HOST = os.environ.get("REDIS_HOST", "redis")

CACHE_CONFIG = {
    "CACHE_TYPE": "RedisCache",
    "CACHE_DEFAULT_TIMEOUT": 300,
    "CACHE_KEY_PREFIX": "superset_",
    "CACHE_REDIS_URL": f"redis://{REDIS_HOST}:6379/0",
}
DATA_CACHE_CONFIG = {
    **CACHE_CONFIG,
    "CACHE_KEY_PREFIX": "superset_data_",
    "CACHE_REDIS_URL": f"redis://{REDIS_HOST}:6379/1",
}
