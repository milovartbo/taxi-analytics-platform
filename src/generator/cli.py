from __future__ import annotations

import argparse
import logging
import random
import signal
import threading
import uuid
import zoneinfo
from collections.abc import Sequence
from datetime import datetime, UTC

from generator.config import Settings, get_settings
from generator.generation import drivers
from generator.generation.anomalies import AnomalyPolicy
from generator.generation.catalog import CityCatalog, service_types, trip_statuses
from generator.generation.drivers import generate_drivers
from generator.generation.seasonality import demand_multiplier
from generator.generation.trips import BatchGenerator, TripGenerator
from generator.repository.base import Repository, ReferenceData
from generator.repository.clickhouse import ClickHouseRepository
from generator.repository.in_memory import InMemoryRepository
from generator.service.generator import build_service

logger = logging.getLogger(__name__)
_DRIVERS_REFERENCE_DATE = datetime(2026, 1, 1, tzinfo=UTC)

_DRIVERS_SEED = 44

def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )


def install_signal_handlers(stop_event: threading.Event) -> None:
    """Переводит SIGINT/SIGTERM в установку stop_event (корректное завершение).

    Внутри обработчика нельзя логировать и брать блокировки, он лишь помечает событие.
    """

    def handler(signum: int, frame: object) -> None:
        del signum, frame
        stop_event.set()

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="taxi-generator",
        description="Генератор потока поездок такси / доставки",
    )
    parser.add_argument(
        "--repository",
        choices=("in-memory", "clickhouse"),
        default="in-memory",
        help="Куда писать данные (по умолчанию in-memory, без БД)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Записать одну пачку и выйти (быстрая проверка)",
    )
    return parser.parse_args(argv)


def _make_repository(kind: str, settings: Settings) -> Repository:
    if kind == "clickhouse":
        return ClickHouseRepository(settings)
    return InMemoryRepository()


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    settings = get_settings()
    setup_logging(settings.log_level)

    data_rng = random.Random(settings.seed)
    policy_rng = random.Random(settings.seed + 1)
    # При смене seed поездок ID водителей сохраняют своё значение.
    drivers_rng = random.Random(_DRIVERS_SEED)

    catalog = CityCatalog(settings.city_list)
    drivers = generate_drivers(
        settings.drivers_count, catalog, drivers_rng, _DRIVERS_REFERENCE_DATE
    )
    reference_data = ReferenceData(
        cities=catalog.cities(),
        zones=catalog.zones(),
        service_types=service_types(),
        trip_statuses=trip_statuses(),
        drivers=drivers,
    )

    anomaly_policy = AnomalyPolicy(
        settings.anomaly_probability, settings.anomaly_strength, policy_rng
    )
    trip_generator = TripGenerator(
        catalog, drivers, service_types(), anomaly_policy, data_rng, demand_multiplier,
        id_factory=uuid.uuid4 if args.repository == "clickhouse" else None,
    )
    batch_generator = BatchGenerator(
        trip_generator,
        catalog.cities(),
        demand_multiplier,
        data_rng,
        settings.batch_size,
        settings.interval_seconds,
    )
    logger.info(
        "Генератор готов: городов %d, водителей %d, пачка %d поездок, seed %d",
        len(catalog.cities()), len(drivers), settings.batch_size, settings.seed,
    )

    repository = _make_repository(args.repository, settings)
    stop_event = threading.Event()
    install_signal_handlers(stop_event)

    service = build_service(
        settings=settings,
        batch_generator=batch_generator,
        repository=repository,
        reference_data=reference_data,
        stop_event=stop_event,
    )

    try:
        if args.once:
            service.run_once()
        else:
            service.run()
    finally:
        repository.close()
    return 0


# Подсказка: random и logger пригодятся на шагах выше.
_ = (random, logger)

if __name__ == "__main__":
    raise SystemExit(main())
