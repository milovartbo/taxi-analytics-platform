from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from generator.config import Settings
from generator.generation.catalog import CityCatalog, service_types, trip_statuses
from generator.models import Driver, ServiceType, Trip, TripStatus
from generator.repository.base import ReferenceData
from generator.repository.clickhouse import ClickHouseRepository
from generator.repository.in_memory import InMemoryRepository

NOW = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)


def make_reference_data(rating: float = 4.8) -> ReferenceData:
    catalog = CityCatalog(["Moscow", "Kazan"])
    drivers = [
        Driver(1, "Ivan Ivanov", 2, "economy", rating, NOW),
        Driver(2, "Petr Petrov", 4, "comfort", 4.9, NOW),
    ]
    return ReferenceData(
        cities=catalog.cities(),
        zones=catalog.zones(),
        service_types=service_types(),
        trip_statuses=trip_statuses(),
        drivers=drivers,
    )


def make_trip(started_at: datetime = NOW, *, is_anomaly: bool = False) -> Trip:
    return Trip(
        trip_id=uuid4(),
        started_at=started_at,
        driver_id=1,
        city_id=2,
        pickup_zone_id=201,
        dropoff_zone_id=202,
        service_type_id=ServiceType.ECONOMY,
        status_id=TripStatus.COMPLETED,
        distance_km=5.0,
        duration_min=12.0,
        surge=1.2,
        fare=415.2,
        tip=20.0,
        trip_rating=5,
        is_anomaly=is_anomaly,
    )


# ---------- InMemoryRepository ----------


def test_in_memory_upsert_reference_data_is_idempotent() -> None:
    repo = InMemoryRepository()
    data = make_reference_data(rating=4.6)
    repo.upsert_reference_data(data)
    repo.upsert_reference_data(make_reference_data(rating=4.9))

    assert len(repo.cities) == len(data.cities)
    assert len(repo.zones) == len(data.zones)
    assert len(repo.service_types) == len(data.service_types)
    assert len(repo.trip_statuses) == len(data.trip_statuses)
    assert len(repo.drivers) == len(data.drivers)
    assert repo.drivers[1].driver_rating == 4.9


def test_in_memory_insert_trips_and_max_started_at() -> None:
    repo = InMemoryRepository()
    assert repo.max_started_at() is None

    earlier = make_trip(NOW - timedelta(minutes=5))
    later = make_trip(NOW)
    repo.insert_trips([earlier])
    repo.insert_trips([later])

    assert repo.trips == [earlier, later]
    assert repo.max_started_at() == NOW


def test_in_memory_close_prevents_writes_and_is_idempotent() -> None:
    repo = InMemoryRepository()
    repo.close()
    repo.close()
    assert repo.closed is True

    with pytest.raises(RuntimeError, match="Repository is closed"):
        repo.upsert_reference_data(make_reference_data())
    with pytest.raises(RuntimeError, match="Repository is closed"):
        repo.insert_trips([make_trip()])


# ---------- ClickHouseRepository ----------


class FakeClickHouseClient:
    """Минимальная заглушка клиента clickhouse-connect."""

    def __init__(self, existing_ids: dict[str, list[tuple[int, ...]]] | None = None) -> None:
        self.existing_ids = existing_ids or {}
        self.queries: list[str] = []
        self.inserts: list[tuple[str, list[tuple[Any, ...]], list[str]]] = []
        self.closed_calls = 0

    def query(self, sql: str) -> SimpleNamespace:
        self.queries.append(sql)
        if "max(started_at)" in sql:
            return SimpleNamespace(result_rows=self.existing_ids.get("max_started_at", [(0,)]))
        for table, rows in self.existing_ids.items():
            if sql.endswith(table):
                return SimpleNamespace(result_rows=rows)
        return SimpleNamespace(result_rows=[])

    def insert(
        self,
        table: str,
        rows: list[tuple[Any, ...]],
        *,
        column_names: list[str],
    ) -> None:
        self.inserts.append((table, rows, column_names))

    def close(self) -> None:
        self.closed_calls += 1


def make_settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        clickhouse_user="default",
        clickhouse_password="secret",  # type: ignore[arg-type]
    )


def test_clickhouse_lazy_connection_and_safe_close(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_client = FakeClickHouseClient()
    connect_calls: list[dict[str, Any]] = []

    def fake_get_client(**kwargs: Any) -> FakeClickHouseClient:
        connect_calls.append(kwargs)
        return fake_client

    monkeypatch.setattr("generator.repository.clickhouse.clickhouse_connect.get_client", fake_get_client)

    repo = ClickHouseRepository(make_settings())
    assert connect_calls == []

    repo.close()
    assert fake_client.closed_calls == 0

    assert repo.max_started_at() is None
    assert len(connect_calls) == 1
    assert connect_calls[0]["password"] == "secret"

    repo.close()
    repo.close()
    assert fake_client.closed_calls == 1


def test_clickhouse_upsert_inserts_only_missing_reference_rows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = make_reference_data()
    fake_client = FakeClickHouseClient(
        existing_ids={
            "taxi.dim_cities": [(c.city_id,) for c in data.cities],
            "taxi.dim_drivers": [(1,)],
        }
    )
    monkeypatch.setattr(
        "generator.repository.clickhouse.clickhouse_connect.get_client",
        lambda **kwargs: fake_client,
    )

    repo = ClickHouseRepository(make_settings())
    repo.upsert_reference_data(data)

    inserted_by_table = {table: rows for table, rows, _ in fake_client.inserts}
    assert "taxi.dim_cities" not in inserted_by_table
    assert len(inserted_by_table["taxi.dim_drivers"]) == 1
    assert inserted_by_table["taxi.dim_drivers"][0][0] == 2
    assert len(inserted_by_table["taxi.dim_zones"]) == len(data.zones)


def test_clickhouse_insert_trips_batches_and_converts_enums(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_client = FakeClickHouseClient()
    monkeypatch.setattr(
        "generator.repository.clickhouse.clickhouse_connect.get_client",
        lambda **kwargs: fake_client,
    )

    repo = ClickHouseRepository(make_settings())
    repo.insert_trips([])
    assert fake_client.inserts == []

    trip = make_trip(is_anomaly=True)
    repo.insert_trips([trip])

    assert len(fake_client.inserts) == 1
    table, rows, columns = fake_client.inserts[0]
    assert table == "taxi.fact_trips"
    assert len(rows) == 1
    assert columns[0] == "trip_id"
    # service_type_id, status_id и is_anomaly должны уходить как int
    row = rows[0]
    assert type(row[6]) is int and row[6] == int(ServiceType.ECONOMY)
    assert type(row[7]) is int and row[7] == int(TripStatus.COMPLETED)
    assert type(row[14]) is int and row[14] == 1


def test_clickhouse_max_started_at_returns_utc_datetime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ts = int(NOW.timestamp())
    fake_client = FakeClickHouseClient(existing_ids={"max_started_at": [(ts,)]})
    monkeypatch.setattr(
        "generator.repository.clickhouse.clickhouse_connect.get_client",
        lambda **kwargs: fake_client,
    )

    repo = ClickHouseRepository(make_settings())
    assert repo.max_started_at() == NOW
