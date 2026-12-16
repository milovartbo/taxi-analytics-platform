# Taxi Analytics Platform

Платформа потоковой аналитики поездок такси и доставки. ClickHouse хранит поездки в
`taxi.fact_trips`, справочники в `dim_*`, а материализованные представления обновляют
поминутные и почасовые метрики, итоги водителей и потоки между районами.

```mermaid
flowchart LR
    G[Генератор поездок] --> F[ClickHouse: fact_trips]
    F --> M[Материализованные представления]
    M --> S[Дашборд Superset]
    F --> J[JupyterLab: анализ поездок]
    P[PostgreSQL: метаданные] --- S
    R[Redis: кэш] --- S
```

## Запуск платформы

```sh
cp -n .env.example .env
```

В `.env` заполни `SUPERSET_SECRET_KEY` (например, выводом `openssl rand -hex 32`),
`SUPERSET_ADMIN_PASSWORD`, `POSTGRES_PASSWORD` и `JUPYTER_TOKEN`. Там же укажи пароль
ClickHouse `GENERATOR_CLICKHOUSE_PASSWORD`.

```sh
docker compose up -d --build
docker compose logs superset-provision
```

Когда в журнале появится «Дашборд готов», открой [аналитику поездок](http://localhost:8088/superset/dashboard/taxi-analytics/).
Логин и пароль для входа задаются в `.env`.

| Сервис | Порт | Логин по умолчанию | Пароль / токен в `.env` |
| --- | --- | --- | --- |
| Apache Superset | `8088` | `admin` (`SUPERSET_ADMIN_USER`) | `SUPERSET_ADMIN_PASSWORD` |
| JupyterLab | `8888` | вход по токену | `JUPYTER_TOKEN` |
| ClickHouse | `8123` (HTTP), `9000` (TCP) | `default` (`GENERATOR_CLICKHOUSE_USER`) | `GENERATOR_CLICKHOUSE_PASSWORD` |
| PostgreSQL (метабаза Superset) | только внутри сети Compose | `superset` (`POSTGRES_USER`) | `POSTGRES_PASSWORD` |
| Redis (кэш Superset) | только внутри сети Compose | без авторизации | — |

ClickHouse применяет SQL-скрипты схемы. Генератор запускается следом и заполняет
историю на пустом томе
за `GENERATOR_BACKFILL_DAYS` суток, затем добавляет новые поездки пачками.
Прогресс доступен в `docker compose logs -f generator`.

Superset и Jupyter читают одну базу `taxi`, поэтому за один период их исходные
данные совпадают. Superset обновляет дашборд, а в Jupyter новые записи попадают в
выводы после повторного запуска ячеек. Пустой `GENERATOR_SEED` даёт новую случайную
последовательность при перезапуске. Явный seed фиксирует последовательность
при одинаковых настройках и окне генерации.

Существующие строки остаются в томе ClickHouse. Чтобы проверить живой поток
с чистой БД и сохранить прежний том, останови старый проект и запусти
`docker compose -p taxi-live up -d --build`.

## Как устроен дашборд

![Дашборд Superset с данными генератора](docs/images/superset-dashboard.png)

- `superset/entrypoint.sh` применяет миграции, создаёт администратора и инициализирует роли.
- `superset/superset_config.py` подключает метабазу PostgreSQL и кэш Redis.
- `superset/provision.py` входит через REST API, получает CSRF-токен и создаёт подключение
  к ClickHouse, виртуальные датасеты, графики и дашборд. При повторном запуске скрипт
  переиспользует существующие ресурсы.
- Датасеты связывают витрины со справочниками. Графики суммируют значения из
  `SummingMergeTree`, поэтому результат не зависит от того, успели ли части таблицы
  слиться. Средний тариф делится на число завершённых поездок.
- У каждого графика свой источник. Динамика использует `mv_trips_per_minute`,
  тариф по городам — `mv_city_hourly`, топ водителей — `mv_driver_daily`.
  KPI из `mv_zone_flows` считает поездки между разными районами за предыдущий полный час.
- Нативные фильтры применяются к городу и периоду. KPI «Межрайонные поездки за предыдущий час»
  фиксирован на предыдущий полный час и исключён из фильтра «Период». Для топа водителей
  используй периоды с целыми днями: его источник `mv_driver_daily` хранит дневные итоги.

`docker compose down` и последующий `docker compose up -d` сохраняют таблицы ClickHouse
и настройки дашборда в именованных томах.

## Анализ в JupyterLab

Открой [taxi_analysis.ipynb](http://localhost:8888/lab/tree/taxi_analysis.ipynb)
и введи токен из `JUPYTER_TOKEN`. В меню **Run** выбери **Run All Cells**.
Ноутбук находится в `jupyter/notebooks/` и работает с ClickHouse в сети Compose.

В ноутбуке три запроса. Первый показывает почасовую динамику и распределение по городам.
Второй сравнивает средний тариф завершённых поездок и долю отмен по диапазонам surge.
Третий сопоставляет флаг `is_anomaly` с правилом «скорость выше 150 км/ч или тариф выше
500 ₽/км». Выводы пересчитываются по данным, доступным при запуске ноутбука.
Оба скриншота сняты на данных генератора после запуска на пустом томе. JupyterLab
показывает установленные расширения в режиме
только чтения, поэтому открытие панели расширений не требует запроса к PyPI.

![Почасовая динамика поездок](docs/images/jupyter-hourly-trips.png)

![Распределение поездок по городам](docs/images/jupyter-trips-by-city.png)

Для сравнения архитектуры, REST-запросов и анализа данных использован [пример преподавателя](https://github.com/theApsil/RealTime-AnalyticsPlatform).
