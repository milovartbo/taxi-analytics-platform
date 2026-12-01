"""In-memory реализация репозитория.

Нужна для юнит-тестов и запуска без ClickHouse: показывает интерфейс хранилища,
не требуя внешней БД.
"""

from __future__ import annotations

from datetime import datetime

from generator.models import City, Driver, ServiceTypeInfo, Trip, TripStatusInfo, Zone
from generator.repository.base import ReferenceData


class InMemoryRepository:
    """Хранит данные в оперативной памяти."""

    def __init__(self) -> None:
        # Справочники: словарь «id -> объект». Благодаря ключу повторная запись
        # перезаписывает строку, а не дублирует её.
        self.cities: dict[int, City] = {}
        self.zones: dict[int, Zone] = {}
        self.service_types: dict[int, ServiceTypeInfo] = {}
        self.trip_statuses: dict[int, TripStatusInfo] = {}
        self.drivers: dict[int, Driver] = {}
        # Факты: список в порядке поступления.
        self.trips: list[Trip] = []
        self.closed = False

    def upsert_reference_data(self, data: ReferenceData) -> None:
        """Кладёт каждый справочник в свой словарь по id (повторная запись не плодит дубли)."""
        self._check_open()
        for city in data.cities:
            self.cities[city.city_id] = city
        for zone in data.zones:
            self.zones[zone.zone_id] = zone
        for service_type in data.service_types:
            self.service_types[service_type.service_type_id] = service_type
        for status in data.trip_statuses:
            self.trip_statuses[status.status_id] = status
        for driver in data.drivers:
            self.drivers[driver.driver_id] = driver

    def insert_trips(self, trips: list[Trip]) -> None:
        """Добавляет поездки в конец списка. После close() запись запрещена."""
        self._check_open()
        self.trips.extend(trips)

    def max_started_at(self) -> datetime | None:
        """Самое позднее время поездки или None, если поездок нет."""
        return max((trip.started_at for trip in self.trips), default=None)

    def close(self) -> None:
        """Помечает репозиторий закрытым. Повторный вызов безопасен."""
        self.closed = True

    def _check_open(self) -> None:
        # Решение: запись в закрытый репозиторий это ошибка программиста, а не данных,
        # поэтому RuntimeError, а не тихий пропуск.
        if self.closed:
            raise RuntimeError("Repository is closed")
