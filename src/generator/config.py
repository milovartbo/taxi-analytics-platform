from functools import lru_cache
from secrets import randbits
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Настройки генератора. Читаются из переменных окружения и файла .env.

    Все переменные имеют префикс GENERATOR_ (например, GENERATOR_BATCH_SIZE).
    Пользователь и пароль ClickHouse значений по умолчанию НЕ имеют: учётные данные
    живут только в .env, а не в коде.
    """

    model_config = SettingsConfigDict(
        env_prefix="GENERATOR_",
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    seed: int = Field(default_factory=lambda: randbits(64))

    city_list: Annotated[list[str], NoDecode] = [
        "Vladivostok",
        "Moscow",
        "Novosibirsk",
        "Kazan",
        "Yekaterinburg",
    ]

    drivers_count: int = Field(default=200, gt=0)

    # Интенсивность: batch_size поездок за interval_seconds при среднем спросе.
    # 5 поездок в секунду это около 430 тысяч поездок в сутки: достаточно для живых
    # графиков и быстрого заполнения истории.
    interval_seconds: float = Field(default=1.0, gt=0)
    batch_size: int = Field(default=5, gt=0)

    anomaly_probability: float = Field(default=0.02, ge=0, le=1)
    anomaly_strength: float = Field(default=3.0, gt=0)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # История: за сколько суток заполнить данные при старте (0 = не заполнять)
    # и на какой отрезок времени приходится одно окно генерации.
    backfill_days: int = Field(default=3, ge=0)
    backfill_step_seconds: int = Field(default=60, gt=0)

    retry_max_attempts: int = Field(default=5, ge=1)
    retry_base_delay: float = Field(default=1.0, ge=0)
    retry_max_delay: float = Field(default=30.0, ge=0)

    clickhouse_host: str = "clickhouse"
    clickhouse_port: int = Field(default=8123, ge=1, le=65535)
    clickhouse_user: str
    clickhouse_database: str = "taxi"
    clickhouse_password: SecretStr

    @field_validator("city_list", mode="before")
    @classmethod
    def parse_city_list(cls, value: str | list[str]) -> list[str]:
        """GENERATOR_CITY_LIST=Moscow,Kazan превращается в список строк."""
        cities = (
            [city.strip() for city in value.split(",") if city.strip()]
            if isinstance(value, str)
            else value
        )
        if not cities:
            raise ValueError("city_list must not be empty")
        return cities

    @field_validator("log_level", mode="before")
    @classmethod
    def normalize_log_level(cls, value: object) -> object:
        """Принимает уровень в любом регистре: info, Info, INFO."""
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def check_retry_delays(self) -> "Settings":
        if self.retry_max_delay < self.retry_base_delay:
            raise ValueError("retry_max_delay must not be less than retry_base_delay")
        return self


@lru_cache
def get_settings() -> Settings:
    # Обязательные поля (пользователь и пароль ClickHouse) приходят из окружения,
    # поэтому mypy без плагина pydantic ругается на пропущенные аргументы.
    return Settings()  # type: ignore[call-arg]
