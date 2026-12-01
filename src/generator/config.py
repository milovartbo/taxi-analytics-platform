from typing import Annotated

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GENERATOR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    seed: int = 42

    city_list: Annotated[list[str], NoDecode] = [
        "Vladivostok",
        "Moscow",
        "Novosibirsk",
        "Kazan",
        "Yekaterinburg"
    ]

    drivers_count: int = 200
    interval_seconds: float = Field(default=1.0, gt=0)
    batch_size: int = Field(default=50, gt=0)
    anomaly_probability: float = Field(default=0.02, ge=0, le=1)
    anomaly_strength: float = Field(default=3.0, gt=0)
    log_level: str = "INFO"
    retry_max_attempts: int = Field(default=5, ge=1)
    retry_base_delay: float = 1.0
    retry_max_delay: float = 30.0
    clickhouse_host: str = "clickhouse"
    clickhouse_port: int = 8123
    clickhouse_user: str
    clickhouse_database: str = "taxi"
    clickhouse_password: SecretStr

    @field_validator("city_list", mode="before")
    @classmethod
    def parse_city_list(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [
                city.strip()
                for city in value.split(",")
                if city.strip()
            ]
        return value
