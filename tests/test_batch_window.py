import random
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from generator.generation.anomalies import AnomalyPolicy
from generator.generation.catalog import CityCatalog, service_types
from generator.generation.seasonality import demand_multiplier
from generator.generation.trips import BatchGenerator, TripGenerator
from generator.models import Driver

NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
MOSCOW = ZoneInfo("Europe/Moscow")


def build(
    cities: list[str] | None = None, base: int = 10, interval: float = 1.0, id_factory=None
) -> BatchGenerator:
    catalog = CityCatalog(cities or ["Moscow"])
    drivers = [
        Driver(i, f"Driver {i}", catalog.cities()[0].city_id, "economy", 4.7, NOW)
        for i in range(1, 21)
    ]
    rng = random.Random(1)
    generator = TripGenerator(
        catalog, drivers, service_types(), AnomalyPolicy(0.0, 3.0, rng), rng,
        demand_multiplier, id_factory=id_factory,
    )
    return BatchGenerator(generator, catalog.cities(), demand_multiplier, rng, base, interval)


def test_window_size_grows_with_the_window_length() -> None:
    batch = build()
    start = datetime(2026, 11, 17, 12, 0, tzinfo=MOSCOW)
    one_minute = batch.window_size(start, 60)
    two_minutes = batch.window_size(start, 120)
    assert abs(two_minutes - 2 * one_minute) <= 2


def test_window_size_matches_base_rate_for_one_interval() -> None:
    batch = build(base=10, interval=2.0)
    start = datetime(2026, 11, 17, 12, 0, tzinfo=MOSCOW)
    assert abs(batch.window_size(start, 4.0) - 2 * batch.window_size(start, 2.0)) <= 1


def test_batch_size_is_a_window_of_one_interval() -> None:
    batch = build()
    start = datetime(2026, 11, 17, 12, 0, tzinfo=MOSCOW)
    assert batch.batch_size(start) == batch.window_size(start, 1.0)


def test_window_is_never_empty() -> None:
    batch = build(base=1)
    night = datetime(2026, 11, 17, 3, 0, tzinfo=MOSCOW)
    assert batch.window_size(night, 0.1) >= 1


def test_window_trips_lie_inside_the_window_and_are_sorted() -> None:
    batch = build()
    start = datetime(2026, 11, 17, 18, 0, tzinfo=MOSCOW)
    trips = batch.generate_window(start, 60)
    times = [t.started_at for t in trips]
    assert times == sorted(times)
    assert all(start <= t < start + timedelta(seconds=60) for t in times)


def test_window_must_have_positive_length() -> None:
    batch = build()
    for seconds in (0, -5):
        with pytest.raises(ValueError):
            batch.generate_window(NOW, seconds)


def test_evening_window_is_larger_than_night_window() -> None:
    batch = build(base=20)
    evening = datetime(2026, 11, 17, 18, 30, tzinfo=MOSCOW)
    night = datetime(2026, 11, 17, 3, 0, tzinfo=MOSCOW)
    assert batch.window_size(evening, 60) >= 1.5 * batch.window_size(night, 60)


def test_generate_batch_covers_one_interval() -> None:
    batch = build(interval=2.0)
    start = datetime(2026, 11, 17, 12, 0, tzinfo=MOSCOW)
    trips = batch.generate_batch(start)
    assert all(start <= t.started_at < start + timedelta(seconds=2) for t in trips)


def test_custom_id_factory_is_used_for_trip_ids() -> None:
    fixed = uuid.UUID(int=12345)
    batch = build(id_factory=lambda: fixed)
    trips = batch.generate_window(NOW, 5)
    assert {t.trip_id for t in trips} == {fixed}


def test_uuid4_factory_gives_unique_trip_ids() -> None:
    batch = build(id_factory=uuid.uuid4)
    trips = batch.generate_window(NOW, 60)
    assert len({t.trip_id for t in trips}) == len(trips)


def test_default_ids_are_reproducible_by_seed() -> None:
    first = [t.trip_id for t in build().generate_window(NOW, 30)]
    second = [t.trip_id for t in build().generate_window(NOW, 30)]
    assert first == second
