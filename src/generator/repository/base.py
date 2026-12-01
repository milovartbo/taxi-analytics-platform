

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from generator.models import City, Driver, ServiceTypeInfo, Trip, TripStatusInfo, Zone


@dataclass(frozen=True, slots=True)
class ReferenceData:
    """Все справочники: пишутся один раз при старте генератора."""

    cities: list[City]
    zones: list[Zone]
    service_types: list[ServiceTypeInfo]
    trip_statuses: list[TripStatusInfo]
    drivers: list[Driver]


class Repository(Protocol):
    """Абстракция над хранилищем справочников и фактов поездок."""

    def upsert_reference_data(self, data: ReferenceData) -> None:
        """Записать справочники. Повторный вызов не должен создавать дубликаты."""
        ...

    def insert_trips(self, trips: list[Trip]) -> None:
        """Записать пачку поездок одним запросом (не по одной строке)."""
        ...

    def max_started_at(self) -> datetime | None:
        """Самое позднее время поездки в хранилище или None, если данных нет."""
        ...

    def close(self) -> None:
        """Освободить ресурсы (соединение)."""
        ...
