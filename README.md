# Taxi Analytics Platform

Платформа потоковой аналитики поездок такси и доставки. ClickHouse хранит поездки в
`taxi.fact_trips`, справочники в `dim_*`, а материализованные представления обновляют
поминутные и почасовые метрики, итоги водителей и потоки между районами.

```mermaid
flowchart LR
    G[Генератор поездок] --> F[ClickHouse: fact_trips]
    F --> M[Материализованные представления]
    M --> S[Дашборд Superset]
    P[PostgreSQL: метаданные] --- S
    R[Redis: кэш] --- S
```

## Запуск Superset

```sh
cp .env.example .env
```

В `.env` заполни `SUPERSET_SECRET_KEY` (например, выводом `openssl rand -hex 32`),
`SUPERSET_ADMIN_PASSWORD` и `POSTGRES_PASSWORD`. Там же укажи пароль ClickHouse
`GENERATOR_CLICKHOUSE_PASSWORD`.

```sh
docker compose up -d --build
docker compose logs superset-provision
```

Когда в журнале появится «Дашборд готов», открой [аналитику поездок](http://localhost:8088/superset/dashboard/taxi-analytics/).
Логин и пароль для входа задаются в `.env`. Порты: Superset — `8088`, ClickHouse — `8123`
(HTTP) и `9000` (нативный клиент). PostgreSQL и Redis доступны внутри сети Compose.

На пустом томе при `TAXI_LOAD_DEMO_DATA=1` ClickHouse загружает 7200 демо-поездок.
Каждая вставка в `fact_trips` обновляет витрины. Для запуска с собственными данными
установи `TAXI_LOAD_DEMO_DATA=0`. Развёртывание Superset по умолчанию использует
демоданные, а существующий сервис генератора находится в профиле `generator`.

## Как устроен дашборд

![Дашборд Superset с демоданными](docs/images/superset-dashboard.png)

- `superset/entrypoint.sh` применяет миграции, создаёт администратора и инициализирует роли.
- `superset/superset_config.py` подключает метабазу PostgreSQL и кэш Redis.
- `superset/provision.py` входит через REST API, получает CSRF-токен и создаёт подключение
  к ClickHouse, виртуальные датасеты, графики и дашборд. При повторном запуске скрипт
  переиспользует существующие ресурсы.
- Датасеты связывают витрины со справочниками. Графики суммируют значения из
  `SummingMergeTree`, поэтому результат не зависит от того, успели ли части таблицы
  слиться. Средний тариф делится на число завершённых поездок, доля отмен — на число всех поездок.
- Нативные фильтры применяются к городу и периоду. Для топа водителей используй периоды
  с целыми днями: его источник `mv_driver_daily` хранит дневные итоги.

`docker compose down` и последующий `docker compose up -d` сохраняют таблицы ClickHouse
и настройки дашборда в именованных томах.

Для сравнения архитектуры и формата REST-запросов использован [пример преподавателя](https://github.com/theApsil/RealTime-AnalyticsPlatform).
