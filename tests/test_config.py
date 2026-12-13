import pytest
from pydantic import SecretStr, ValidationError

from generator.config import Settings

@pytest.fixture
def clickhouse_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GENERATOR_CLICKHOUSE_USER", "default")
    monkeypatch.setenv("GENERATOR_CLICKHOUSE_PASSWORD", "test-password")

@pytest.mark.parametrize("configured_seed", [None, ""])
def test_settings_defaults(
    configured_seed: str | None,
    monkeypatch: pytest.MonkeyPatch,
    clickhouse_env: None,
) -> None:
    monkeypatch.setattr("generator.config.randbits", lambda _: 123456)
    if configured_seed is None:
        monkeypatch.delenv("GENERATOR_SEED", raising=False)
    else:
        monkeypatch.setenv("GENERATOR_SEED", configured_seed)
    settings = Settings(_env_file=None)
    assert settings.seed == 123456
    assert settings.city_list == [
        "Vladivostok",
        "Moscow",
        "Novosibirsk",
        "Kazan",
        "Yekaterinburg"
    ]
    assert settings.drivers_count == 200
    assert settings.interval_seconds == 1.0
    assert settings.batch_size == 5
    assert settings.anomaly_probability == 0.02
    assert settings.anomaly_strength == 3.0
    assert settings.log_level == "INFO"
    assert settings.retry_max_attempts == 5
    assert settings.retry_base_delay == 1.0
    assert settings.retry_max_delay == 30.0
    assert settings.clickhouse_host == "clickhouse"
    assert settings.clickhouse_port == 8123
    assert settings.clickhouse_user == "default"
    assert settings.clickhouse_database == "taxi"

def test_settings_environment_override(
    monkeypatch: pytest.MonkeyPatch,
    clickhouse_env: None,
) -> None:
    monkeypatch.setenv("GENERATOR_SEED", "123")
    monkeypatch.setenv("GENERATOR_DRIVERS_COUNT", "500")
    monkeypatch.setenv("GENERATOR_INTERVAL_SECONDS", "2.5")
    monkeypatch.setenv("GENERATOR_LOG_LEVEL", "DEBUG")
    settings = Settings(_env_file=None)
    assert settings.seed == 123
    assert settings.drivers_count == 500
    assert settings.interval_seconds == 2.5
    assert settings.log_level == "DEBUG"

def test_settings_city_list_from_comma_separated_string(
    monkeypatch: pytest.MonkeyPatch,
    clickhouse_env: None,
) -> None:
    monkeypatch.setenv(
        "GENERATOR_CITY_LIST",
        "Vladivostok,Moscow"
    )
    settings = Settings(_env_file=None)
    assert settings.city_list == ["Vladivostok", "Moscow"]

@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("GENERATOR_INTERVAL_SECONDS", "0"),
        ("GENERATOR_INTERVAL_SECONDS", "-1"),
        ("GENERATOR_BATCH_SIZE", "0"),
        ("GENERATOR_BATCH_SIZE", "-10"),
        ("GENERATOR_ANOMALY_PROBABILITY", "-0.1"),
        ("GENERATOR_ANOMALY_PROBABILITY", "1.1"),
        ("GENERATOR_ANOMALY_STRENGTH", "0"),
        ("GENERATOR_ANOMALY_STRENGTH", "-1"),
        ("GENERATOR_RETRY_MAX_ATTEMPTS", "0"),
        ("GENERATOR_RETRY_MAX_ATTEMPTS", "-1")
    ],
)
def test_settings_invalid_values(
    variable: str,
    value: str,
    monkeypatch: pytest.MonkeyPatch,
    clickhouse_env: None,
) -> None:
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_settings_without_clickhouse_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GENERATOR_CLICKHOUSE_USER", "default")
    monkeypatch.delenv("GENERATOR_CLICKHOUSE_PASSWORD", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)

def test_settings_password_is_secret(
    clickhouse_env: None,
) -> None:
    settings = Settings(_env_file=None)
    assert isinstance(settings.clickhouse_password, SecretStr)
    assert "test-password" not in repr(settings)
    assert "**********" in repr(settings)
