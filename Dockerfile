# Образ генератора данных.
# Взято за основу из референса преподавателя: корпоративный реестр и --trusted-host убраны.
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1


COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

CMD ["python", "-m", "generator", "--repository", "clickhouse"]
