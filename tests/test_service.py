import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, cast

import pytest

from generator.retry import RetryError
from generator.service.generator import GeneratorService, build_service

FIXED_NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)


class FakeBatchGenerator:
    def __init__(self, size: int = 3, window_size: int = 2) -> None:
        self.size = size
        self.window_size = window_size
        self.calls: list[datetime] = []
        self.windows: list[tuple[datetime, float]] = []

    def generate_batch(self, at: datetime) -> list[Any]:
        self.calls.append(at)
        return [object()] * self.size

    def generate_window(self, start: datetime, seconds: float) -> list[Any]:
        self.windows.append((start, seconds))
        return [object()] * self.window_size


class RecordingRepository:
    """Запоминает порядок вызовов и останавливает сервис после N записей."""

    def __init__(
        self,
        stop_event: threading.Event,
        stop_after: int | None = None,
        last: datetime | None = None,
    ) -> None:
        self.events: list[str] = []
        self._stop_event = stop_event
        self._stop_after = stop_after
        self._last = last
        self._writes = 0

    def upsert_reference_data(self, data: Any) -> None:
        self.events.append("reference")

    def insert_trips(self, trips: list[Any]) -> None:
        self._writes += 1
        self.events.append(f"trips:{len(trips)}")
        if self._stop_after is not None and self._writes >= self._stop_after:
            self._stop_event.set()

    def max_started_at(self) -> datetime | None:
        return self._last

    def close(self) -> None:
        pass


class PassThroughRetry:
    def execute(self, fn: Any) -> Any:
        return fn()


class FailingRetry:
    def execute(self, fn: Any) -> Any:
        raise RetryError("boom")


def make_service(
    stop_after: int | None = None,
    retry: Any = None,
    interval: float = 0.001,
    batch_size: int = 3,
    window_size: int = 2,
    preset_stop: bool = False,
    backfill_days: int = 0,
    backfill_step: int = 3600,
    last: datetime | None = None,
) -> tuple[GeneratorService, RecordingRepository, FakeBatchGenerator, threading.Event]:
    stop_event = threading.Event()
    if preset_stop:
        stop_event.set()
    repo = RecordingRepository(stop_event, stop_after, last)
    batch = FakeBatchGenerator(batch_size, window_size)
    settings = SimpleNamespace(
        interval_seconds=interval,
        backfill_days=backfill_days,
        backfill_step_seconds=backfill_step,
    )
    reference = SimpleNamespace(cities=[1], zones=[1, 2], drivers=[1, 2, 3])
    service = GeneratorService(
        settings=cast(Any, settings),
        batch_generator=cast(Any, batch),
        repository=cast(Any, repo),
        reference_data=cast(Any, reference),
        retry=cast(Any, retry or PassThroughRetry()),
        stop_event=stop_event,
        clock=lambda: FIXED_NOW,
    )
    return service, repo, batch, stop_event


# ---------- обычный цикл ----------

def test_reference_data_is_written_once_before_the_first_batch() -> None:
    service, repo, _, _ = make_service(stop_after=3)
    service.run()
    assert repo.events[0] == "reference"
    assert repo.events.count("reference") == 1


def test_loop_writes_batches_until_stop() -> None:
    service, repo, _, _ = make_service(stop_after=3)
    service.run()
    assert repo.events.count("trips:3") == 3


def test_preset_stop_event_writes_no_batches() -> None:
    service, repo, batch, _ = make_service(preset_stop=True)
    service.run()
    assert repo.events == ["reference"]
    assert batch.calls == []


def test_run_once_writes_reference_and_one_batch() -> None:
    service, repo, _, _ = make_service()
    service.run_once()
    assert repo.events == ["reference", "trips:3"]


def test_run_survives_exhausted_retries_and_logs_the_error(caplog: Any) -> None:
    caplog.set_level(logging.INFO)
    service, _, _, _ = make_service(retry=FailingRetry())
    service.run()  # не должно бросать исключение
    assert "Запись данных не удалась" in caplog.text
    assert "Генератор остановлен" in caplog.text


def test_run_once_propagates_retry_error() -> None:
    service, _, _, _ = make_service(retry=FailingRetry())
    with pytest.raises(RetryError):
        service.run_once()


def test_batches_use_time_from_the_injected_clock() -> None:
    service, _, batch, _ = make_service(stop_after=2)
    service.run()
    assert batch.calls == [FIXED_NOW, FIXED_NOW]


def test_pause_between_batches_follows_the_interval() -> None:
    service, _, _, _ = make_service(stop_after=3, interval=0.05)
    started = time.monotonic()
    service.run()
    assert time.monotonic() - started >= 0.08  # две паузы по ~0.05 с


def test_stop_interrupts_the_pause_immediately() -> None:
    service, _, _, stop_event = make_service(interval=30.0)
    worker = threading.Thread(target=service.run)
    worker.start()
    time.sleep(0.1)
    stop_event.set()
    worker.join(timeout=2.0)
    assert not worker.is_alive()  # без wait() на выходе пришлось бы ждать 30 секунд


def test_build_service_returns_a_configured_service() -> None:
    settings = SimpleNamespace(
        interval_seconds=1.0, retry_max_attempts=5, retry_base_delay=1.0, retry_max_delay=30.0
    )
    service = build_service(
        settings=cast(Any, settings),
        batch_generator=cast(Any, FakeBatchGenerator()),
        repository=cast(Any, RecordingRepository(threading.Event())),
        reference_data=cast(Any, SimpleNamespace(cities=[], zones=[], drivers=[])),
        stop_event=threading.Event(),
    )
    assert isinstance(service, GeneratorService)


# ---------- история (backfill) ----------

def test_backfill_is_skipped_when_days_is_zero() -> None:
    service, _, batch, _ = make_service(stop_after=1, backfill_days=0)
    service.run()
    assert batch.windows == []


def test_backfill_covers_the_period_without_gaps() -> None:
    service, _, batch, _ = make_service(stop_after=2, backfill_days=1, backfill_step=3600)
    service.run()
    starts = [start for start, _ in batch.windows]
    assert len(batch.windows) == 24
    assert starts[0] == FIXED_NOW - timedelta(days=1)
    for (start, seconds), next_start in zip(batch.windows, starts[1:]):
        assert start + timedelta(seconds=seconds) == next_start
    last_start, last_seconds = batch.windows[-1]
    assert last_start + timedelta(seconds=last_seconds) == FIXED_NOW


def test_backfill_last_window_is_cut_at_now() -> None:
    # сутки истории окнами по 7 часов: три полных окна и последнее на 3 часа
    service, _, batch, _ = make_service(stop_after=2, backfill_days=1, backfill_step=7 * 3600)
    service.run()
    assert [seconds for _, seconds in batch.windows] == [25200, 25200, 25200, 10800]


def test_backfill_resumes_from_the_last_stored_trip() -> None:
    last = FIXED_NOW - timedelta(hours=2)
    service, _, batch, _ = make_service(stop_after=2, backfill_days=3, backfill_step=3600, last=last)
    service.run()
    assert batch.windows[0][0] == last
    assert sum(seconds for _, seconds in batch.windows) == 2 * 3600


def test_backfill_is_skipped_when_storage_is_up_to_date() -> None:
    last = FIXED_NOW + timedelta(seconds=1)
    service, _, batch, _ = make_service(stop_after=1, backfill_days=1, last=last)
    service.run()
    assert batch.windows == []


def test_backfill_ignores_data_older_than_the_window() -> None:
    last = FIXED_NOW - timedelta(days=30)
    service, _, batch, _ = make_service(stop_after=2, backfill_days=1, backfill_step=3600, last=last)
    service.run()
    assert batch.windows[0][0] == FIXED_NOW - timedelta(days=1)


def test_backfill_is_written_before_realtime_in_one_chunk() -> None:
    service, repo, _, _ = make_service(
        stop_after=2, backfill_days=1, backfill_step=3600, window_size=2
    )
    service.run()
    # 24 окна по 2 поездки = 48 в одной записи, затем обычная пачка из 3
    assert repo.events == ["reference", "trips:48", "trips:3"]


def test_backfill_is_written_in_chunks(monkeypatch: Any) -> None:
    monkeypatch.setattr("generator.service.generator._BACKFILL_CHUNK", 10)
    service, repo, _, _ = make_service(backfill_days=1, backfill_step=3600, window_size=3)
    service._backfill()  # только история, без обычного цикла
    writes = [int(e.split(":")[1]) for e in repo.events if e.startswith("trips:")]
    assert len(writes) > 1
    assert all(count <= 12 for count in writes)  # запись при накоплении 10 и более
    assert sum(writes) == 24 * 3
