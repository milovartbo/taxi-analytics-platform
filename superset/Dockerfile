# Superset с драйвером ClickHouse (clickhouse-connect, URI clickhousedb://).
# Взято за основу из референса преподавателя: корпоративный реестр и --trusted-host убраны.
# TODO: после первой удачной сборки замени latest на конкретный тег, иначе через месяц
# сборка может внезапно сломаться.
FROM apache/superset:latest

# Путь к site-packages venv зависит от версии Python в образе. Проверь перед сборкой:
#   docker run --rm apache/superset:latest ls /app/.venv/lib
ARG VENV_SITE_PACKAGES=/app/.venv/lib/python3.10/site-packages

USER root
# В venv образа нет pip, поэтому ставим системным pip прямо в site-packages venv (--target).
# ВАЖНО: схема подключения clickhousedb://, а НЕ clickhouse:// (clickhouse-sqlalchemy не ставить:
# он несовместим с SQLAlchemy 1.4.54 из образа).
# psycopg2-binary нужен для метабазы в Postgres; если он уже есть в образе, строку можно убрать.
RUN /usr/local/bin/pip install --no-cache-dir \
        --target=${VENV_SITE_PACKAGES} \
        "clickhouse-connect>=0.8.0" \
        "psycopg2-binary"

# Секреты (SECRET_KEY, пароли) в образ НЕ зашиваем: они приходят из .env через docker-compose.
ENV SUPERSET_CONFIG_PATH=/app/superset_config.py \
    SUPERSET_LOAD_EXAMPLES=no

COPY --chown=superset:superset superset_config.py /app/superset_config.py
COPY --chown=superset:superset entrypoint.sh /app/superset-entrypoint.sh
RUN chmod +x /app/superset-entrypoint.sh

USER superset
EXPOSE 8088
CMD ["/app/superset-entrypoint.sh"]
