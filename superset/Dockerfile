FROM apache/superset:6.1.0

USER root
# Ставим драйверы в окружение Superset. clickhouse-connect предоставляет clickhousedb://.
RUN uv pip install --python /app/.venv/bin/python clickhouse-connect==1.14.0 psycopg2-binary==2.9.13

ENV SUPERSET_CONFIG_PATH=/app/superset_config.py \
    SUPERSET_LOAD_EXAMPLES=no

COPY --chown=superset:superset superset_config.py /app/superset_config.py
COPY --chown=superset:superset --chmod=755 entrypoint.sh /app/superset-entrypoint.sh

USER superset
CMD ["/app/superset-entrypoint.sh"]
