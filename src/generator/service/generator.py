"""Сервис генерации: справочники один раз, затем поток пачек поездок.

Сервис зависит только от абстракций (Repository, BatchGenerator, RetryPolicy),
а не от деталей конкретной БД. Структура взята за основу из референса
преподавателя (внедрение зависимостей, запись через retry, stop_event).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from generator.config import Settings
from generator.generation.trips import BatchGenerator
from generator.models import Trip
from generator.repository.base import ReferenceData, Repository
from generator.retry import RetryError, RetryPolicy

Clock = Callable[[], datetime]

logger = logging.getLogger(__name__)

# Сколько поездок накопить перед одной записью истории (крупные вставки эффективнее).
_BACKFILL_CHUNK = 5000

# Как часто писать итог в лог (чтобы не засорять его каждую секунду).
_LOG_EVERY_BATCHES = 30


def utc_now() -> datetime:
    return datetime.now(UTC)


class GeneratorService:
    """Основной цикл: записать справочники, затем пачка за пачкой до сигнала остановки."""

    def __init__(
        self,
        *,
        settings: Settings,
        batch_generator: BatchGenerator,
        repository: Repository,
        reference_data: ReferenceData,
        retry: RetryPolicy,
        stop_event: threading.Event,
        clock: Clock = utc_now,
    ) -> None:
        self._settings = settings
        self._batch_generator = batch_generator
        self._repository = repository
        self._reference_data = reference_data
        self._retry = retry
        self._stop_event = stop_event
        self._clock = clock
        self._batches_written = 0
        self._trips_written = 0

    def run(self) -> None:
        """Пишет справочники и гоняет пачки, пока не придёт сигнал остановки."""
        try:
            self._write_reference_data()
            self._backfill()
            self._run_loop()
        except RetryError as exc:
            # Все попытки записи исчерпаны: логируем и выходим. В Docker Compose
            # контейнер перезапустится политикой restart.
            logger.error("Запись данных не удалась: %s", exc)
        finally:
            logger.info(
                "Генератор остановлен. Записано пачек: %d, поездок: %d",
                self._batches_written,
                self._trips_written,
            )

    def run_once(self) -> None:
        """Пишет справочники и одну пачку, затем выходит (флаг --once)."""
        self._write_reference_data()
        batch = self._batch_generator.generate_batch(self._clock())
        self._store(batch)
        logger.info("Одна пачка записана (%d поездок), завершение.", len(batch))

    def _run_loop(self) -> None:
        interval = self._settings.interval_seconds
        while not self._stop_event.is_set():
            started = time.monotonic()
            batch = self._batch_generator.generate_batch(self._clock())
            self._store(batch)
            # Пауза за вычетом времени работы, чтобы период оставался близким к интервалу.
            # wait() вместо sleep(): по сигналу остановки пауза обрывается сразу.
            pause = interval - (time.monotonic() - started)
            self._stop_event.wait(max(0.0, pause))

    def _write_reference_data(self) -> None:
        data = self._reference_data
        self._retry.execute(lambda: self._repository.upsert_reference_data(data))
        logger.info(
            "Справочники записаны: городов %d, районов %d, водителей %d",
            len(data.cities),
            len(data.zones),
            len(data.drivers),
        )

    def _store(self, trips: list[Trip]) -> None:
        self._retry.execute(lambda: self._repository.insert_trips(trips))
        self._batches_written += 1
        self._trips_written += len(trips)
        if self._batches_written % _LOG_EVERY_BATCHES == 0:
            logger.info(
                "Записано пачек: %d, поездок: %d",
                self._batches_written,
                self._trips_written,
            )

    def _backfill(self) -> None:
        """Заполняет историю за последние ``backfill_days`` суток быстрее реального времени.

        Нужна, чтобы с первой минуты на графиках была видна суточная сезонность.
        Возобновление без дублей: если в хранилище уже есть данные, начинаем с
        последней поездки, а не с начала окна.
        """
        settings = self._settings
        if settings.backfill_days <= 0:
            return
        now = self._clock()
        cursor = now - timedelta(days=settings.backfill_days)
        last = self._retry.execute(self._repository.max_started_at)
        if last is not None and last > cursor:
            cursor = last
        if cursor >= now:
            logger.info("История не нужна: данные уже доходят до текущего времени.")
            return

        logger.info("Заполнение истории: с %s по %s", cursor, now)
        step = float(settings.backfill_step_seconds)
        pending: list[Trip] = []
        written = 0
        while cursor < now and not self._stop_event.is_set():
            seconds = min(step, (now - cursor).total_seconds())
            pending.extend(self._batch_generator.generate_window(cursor, seconds))
            cursor += timedelta(seconds=seconds)
            if len(pending) >= _BACKFILL_CHUNK:
                self._store(pending)
                written += len(pending)
                pending = []
                logger.info("История: дошли до %s, записано %d поездок", cursor, written)
        if pending:
            self._store(pending)
            written += len(pending)
        logger.info("История записана: %d поездок", written)

def build_service(
    *,
    settings: Settings,
    batch_generator: BatchGenerator,
    repository: Repository,
    reference_data: ReferenceData,
    stop_event: threading.Event,
) -> GeneratorService:
    """Композиционный корень: собирает политику повторов из настроек и сам сервис."""
    retry = RetryPolicy(
        max_attempts=settings.retry_max_attempts,
        base_delay=settings.retry_base_delay,
        max_delay=settings.retry_max_delay,
    )
    return GeneratorService(
        settings=settings,
        batch_generator=batch_generator,
        repository=repository,
        reference_data=reference_data,
        retry=retry,
        stop_event=stop_event,
    )
