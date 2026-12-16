import random
import uuid
from datetime import UTC, datetime
from typing import Any, cast

import pytest

from generator.generation.anomalies import AnomalyKind, AnomalyPolicy
from generator.generation.catalog import CityCatalog, service_types
from generator.generation.pricing import MAX_SPEED_KMH, speed_kmh
from generator.generation.seasonality import demand_multiplier
from generator.generation.trips import TripGenerator
from generator.models import Driver, ServiceType, TripStatus

NOW = datetime(2026, 11, 17, 15, 0, tzinfo=UTC)


class FixedAnomalyPolicy:
    """Фиксированная политика аномалий для детерминированных тестов."""

    def __init__(self, kind: AnomalyKind | None, strength: float = 3.0) -> None:
        self._kind = kind
        self.strength = strength

    def decide(self) -> AnomalyKind | None:
        return self._kind


def make_drivers(catalog: CityCatalog, count: int = 10) -> list[Driver]:
    city_ids = [c.city_id for c in catalog.cities()]
    classes = ["economy", "comfort", "delivery"]
    return [
        Driver(
            driver_id=i,
            full_name=f"Driver {i}",
            home_city_id=city_ids[i % len(city_ids)],
            vehicle_class=classes[i % len(classes)],
            driver_rating=4.8,
            registered_at=NOW,
        )
        for i in range(1, count + 1)
    ]


def make_generator(
    *,
    cities: list[str] | None = None,
    policy: Any = None,
    seed: int = 42,
    id_factory: Any = None,
) -> tuple[TripGenerator, CityCatalog]:
    catalog = CityCatalog(cities or ["Moscow", "Kazan"])
    drivers = make_drivers(catalog)
    rng = random.Random(seed)
    anomaly_policy = policy or AnomalyPolicy(0.0, 3.0, random.Random(seed + 1))
    generator = TripGenerator(
        catalog=catalog,
        drivers=drivers,
        services=service_types(),
        anomaly_policy=cast(AnomalyPolicy, anomaly_policy),
        rng=rng,
        demand_fn=demand_multiplier,
        id_factory=id_factory,
    )
    return generator, catalog


def test_empty_drivers_raises() -> None:
    catalog = CityCatalog(["Moscow"])
    with pytest.raises(ValueError, match="drivers must not be empty"):
        TripGenerator(
            catalog, [], service_types(), AnomalyPolicy(0.0, 3.0, random.Random(1)),
            random.Random(1), demand_multiplier,
        )


def test_driver_from_unknown_city_raises() -> None:
    catalog = CityCatalog(["Moscow"])  # city_id=2, Владивосток=1 отсутствует
    bad_driver = Driver(1, "Ivan Ivanov", 1, "economy", 4.8, NOW)
    with pytest.raises(ValueError, match="is not in catalog"):
        TripGenerator(
            catalog, [bad_driver], service_types(), AnomalyPolicy(0.0, 3.0, random.Random(1)),
            random.Random(1), demand_multiplier,
        )


def test_driver_with_unknown_vehicle_class_raises() -> None:
    catalog = CityCatalog(["Moscow"])
    bad_driver = Driver(1, "Ivan Ivanov", 2, "business", 4.8, NOW)
    with pytest.raises(ValueError, match="unknown vehicle_class"):
        TripGenerator(
            catalog, [bad_driver], service_types(), AnomalyPolicy(0.0, 3.0, random.Random(1)),
            random.Random(1), demand_multiplier,
        )


def test_normal_trip_matches_catalog_and_driver_class() -> None:
    generator, catalog = make_generator()
    service_by_name = {s.service_name: ServiceType(s.service_type_id) for s in service_types()}
    drivers_by_id = {d.driver_id: d for d in make_drivers(catalog)}

    for _ in range(50):
        trip = generator.generate(NOW)
        driver = drivers_by_id[trip.driver_id]
        valid_zones = {z.zone_id for z in catalog.zones_of(driver.home_city_id)}

        assert trip.started_at == NOW
        assert trip.city_id == driver.home_city_id
        assert trip.pickup_zone_id in valid_zones
        assert trip.dropoff_zone_id in valid_zones
        assert trip.service_type_id == service_by_name[driver.vehicle_class]
        assert trip.is_anomaly is False


def test_default_generation_is_reproducible_by_seed() -> None:
    first_gen, _ = make_generator(seed=100)
    second_gen, _ = make_generator(seed=100)
    assert [first_gen.generate(NOW) for _ in range(20)] == [
        second_gen.generate(NOW) for _ in range(20)
    ]


def test_custom_id_factory_overrides_trip_id() -> None:
    generator, _ = make_generator(id_factory=uuid.uuid4)
    ids = {generator.generate(NOW).trip_id for _ in range(30)}
    assert len(ids) == 30


def test_non_completed_trips_have_zero_money_and_rating() -> None:
    generator, _ = make_generator(seed=7)
    trips = [generator.generate(NOW) for _ in range(300)]
    non_completed = [t for t in trips if t.status_id != TripStatus.COMPLETED]

    assert any(t.status_id == TripStatus.CANCELLED for t in non_completed)
    assert any(t.status_id == TripStatus.NO_SHOW for t in non_completed)
    for trip in non_completed:
        assert trip.fare == 0.0
        assert trip.tip == 0.0
        assert trip.trip_rating == 0


def test_fraud_trip_anomaly() -> None:
    generator, _ = make_generator(policy=FixedAnomalyPolicy(AnomalyKind.FRAUD_TRIP, strength=3.0))
    for _ in range(20):
        trip = generator.generate(NOW)
        assert trip.is_anomaly is True
        assert trip.status_id == TripStatus.COMPLETED
        assert 0.3 <= trip.distance_km <= 1.0
        assert 3.0 <= trip.duration_min <= 8.0
        assert trip.fare > 0


def test_impossible_speed_anomaly() -> None:
    generator, _ = make_generator(
        policy=FixedAnomalyPolicy(AnomalyKind.IMPOSSIBLE_SPEED, strength=3.0)
    )
    for _ in range(20):
        trip = generator.generate(NOW)
        assert trip.is_anomaly is True
        assert trip.status_id == TripStatus.COMPLETED
        assert speed_kmh(trip.distance_km, trip.duration_min) > MAX_SPEED_KMH
        assert trip.fare > 0


def test_surge_spike_anomaly() -> None:
    generator, _ = make_generator(policy=FixedAnomalyPolicy(AnomalyKind.SURGE_SPIKE, strength=3.0))
    for _ in range(20):
        trip = generator.generate(NOW)
        assert trip.is_anomaly is True
        assert trip.status_id == TripStatus.COMPLETED
        assert trip.surge >= 3.5
        assert trip.fare > 0
