"""ClickHouse-реализация репозитория (HTTP-интерфейс, клиент clickhouse-connect).

Правила:
- вставка пачками: ОДИН INSERT на весь список, а не по строке;
- соединение создаётся лениво и переиспользуется;
- схему не создаём: таблицы и MV делают init-скрипты (clickhouse/init/*.sql);
- enum-значения передаём числами (int), строки в факте не храним.

Взято за основу из референса преподавателя (механика _conn и insert).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import clickhouse_connect

from generator.config import Settings
from generator.models import Trip
from generator.repository.base import ReferenceData

# ВНИМАНИЕ: названия таблиц и порядок колонок должны совпадать с SQL-файлами
# в clickhouse/init/. Если в SQL названия другие, поправь здесь.
_TABLE_CITIES = "dim_cities"
_TABLE_ZONES = "dim_zones"
_TABLE_SERVICE_TYPES = "dim_service_types"
_TABLE_TRIP_STATUSES = "dim_trip_statuses"
_TABLE_DRIVERS = "dim_drivers"
_TABLE_TRIPS = "fact_trips"

_CITIES_COLUMNS = ["city_id", "city_name", "tz_name", "traffic_factor", "demand_weight"]
_ZONES_COLUMNS = ["zone_id", "city_id", "zone_name", "zone_type"]
_SERVICE_TYPES_COLUMNS = [
    "service_type_id", "service_name", "category", "base_fare", "per_km", "per_min",
]
_TRIP_STATUSES_COLUMNS = ["status_id", "status_name"]
_DRIVERS_COLUMNS = [
    "driver_id", "full_name", "home_city_id", "vehicle_class", "driver_rating", "registered_at",
]
_TRIPS_COLUMNS = [
    "trip_id", "started_at", "driver_id", "city_id", "pickup_zone_id", "dropoff_zone_id",
    "service_type_id", "status_id", "distance_km", "duration_min", "surge", "fare", "tip",
    "trip_rating", "is_anomaly",
]


class ClickHouseRepository:
    """Пишет данные в ClickHouse."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: Any | None = None

    def _conn(self) -> Any:
        """Ленивое создание клиента: соединение открывается при первом обращении."""
        if self._client is None:
            s = self._settings
            self._client = clickhouse_connect.get_client(
                host=s.clickhouse_host,
                port=s.clickhouse_port,
                username=s.clickhouse_user,
                password=s.clickhouse_password.get_secret_value(),
                database=s.clickhouse_database,
            )
        return self._client

    def upsert_reference_data(self, data: ReferenceData) -> None:
        """Записывает справочники, добавляя только те строки, которых ещё нет.

        Так повторный запуск генератора не плодит дубликаты и работает с любым движком
        MergeTree. Минус: если значения в справочнике изменились (например, поменялся
        тариф), старые строки не обновятся. Для обновления сделай dim_* таблицы
        ReplacingMergeTree и вставляй всё заново.
        """
        self._insert_missing(
            _TABLE_CITIES, "city_id", _CITIES_COLUMNS,
            {c.city_id: (c.city_id, c.city_name, c.tz_name, c.traffic_factor, c.demand_weight)
             for c in data.cities},
        )
        self._insert_missing(
            _TABLE_ZONES, "zone_id", _ZONES_COLUMNS,
            {z.zone_id: (z.zone_id, z.city_id, z.zone_name, z.zone_type.value)
             for z in data.zones},
        )
        self._insert_missing(
            _TABLE_SERVICE_TYPES, "service_type_id", _SERVICE_TYPES_COLUMNS,
            {s.service_type_id: (s.service_type_id, s.service_name, s.category.value,
                                 s.base_fare, s.per_km, s.per_min)
             for s in data.service_types},
        )
        self._insert_missing(
            _TABLE_TRIP_STATUSES, "status_id", _TRIP_STATUSES_COLUMNS,
            {s.status_id: (s.status_id, s.status_name) for s in data.trip_statuses},
        )
        self._insert_missing(
            _TABLE_DRIVERS, "driver_id", _DRIVERS_COLUMNS,
            {d.driver_id: (d.driver_id, d.full_name, d.home_city_id, d.vehicle_class,
                           d.driver_rating, d.registered_at)
             for d in data.drivers},
        )

    def insert_trips(self, trips: list[Trip]) -> None:
        """Вставляет всю пачку одним запросом."""
        if not trips:
            return
        rows = [
            (
                t.trip_id,
                t.started_at,
                t.driver_id,
                t.city_id,
                t.pickup_zone_id,
                t.dropoff_zone_id,
                int(t.service_type_id),
                int(t.status_id),
                t.distance_km,
                t.duration_min,
                t.surge,
                t.fare,
                t.tip,
                t.trip_rating,
                int(t.is_anomaly),
            )
            for t in trips
        ]
        self._conn().insert(
            f"{self._settings.clickhouse_database}.{_TABLE_TRIPS}",
            rows,
            column_names=_TRIPS_COLUMNS,
        )

    def max_started_at(self) -> datetime | None:
        """Самое позднее время поездки или None, если таблица пуста.

        Запрашиваем unix-время, а не дату: так нет путаницы с часовыми поясами. На пустой
        таблице max() возвращает 0 (1970-01-01), а не NULL.
        """
        result = self._conn().query(
            f"SELECT toUnixTimestamp(max(started_at)) "
            f"FROM {self._settings.clickhouse_database}.{_TABLE_TRIPS}"
        )
        value = result.result_rows[0][0]
        if not value:
            return None
        return datetime.fromtimestamp(int(value), tz=UTC)

    def close(self) -> None:
        """Закрывает клиент (если он был создан). Повторный вызов безопасен."""
        if self._client is not None:
            self._client.close()
            self._client = None

    def _insert_missing(
        self,
        table: str,
        id_column: str,
        columns: list[str],
        rows_by_id: dict[int, tuple[Any, ...]],
    ) -> None:
        """Вставляет в справочник только строки, чьих id ещё нет в таблице."""
        conn = self._conn()
        full_name = f"{self._settings.clickhouse_database}.{table}"
        existing = {row[0] for row in conn.query(f"SELECT {id_column} FROM {full_name}").result_rows}
        new_rows = [row for key, row in rows_by_id.items() if key not in existing]
        if new_rows:
            conn.insert(full_name, new_rows, column_names=columns)
