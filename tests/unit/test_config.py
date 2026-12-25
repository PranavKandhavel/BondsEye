"""Tests for configuration loading.

These prove three things about the setup: the package is importable,
settings come from the environment (not from code), and secrets/missing
values are handled safely.
"""

from pathlib import Path

import pytest

import debtwall
from debtwall.config import Settings

CONFIG_VARS = ("SEC_USER_AGENT", "FRED_API_KEY", "DATA_DIR")


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """Remove config variables so tests don't depend on the developer's machine."""
    for name in CONFIG_VARS:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def load_without_dotenv() -> Settings:
    # _env_file=None ignores any real .env file on disk, keeping tests isolated.
    return Settings(_env_file=None)


def test_package_is_importable() -> None:
    assert debtwall.__version__ == "0.0.1"


def test_defaults_when_nothing_configured(clean_env: pytest.MonkeyPatch) -> None:
    settings = load_without_dotenv()
    assert settings.sec_user_agent is None
    assert settings.fred_api_key is None
    assert settings.data_dir == Path("data")


def test_values_are_read_from_environment(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("SEC_USER_AGENT", "TestApp test@example.com")
    clean_env.setenv("FRED_API_KEY", "abc123")
    clean_env.setenv("DATA_DIR", "some/other/dir")

    settings = load_without_dotenv()

    assert settings.sec_user_agent == "TestApp test@example.com"
    assert settings.fred_api_key is not None
    assert settings.fred_api_key.get_secret_value() == "abc123"
    assert settings.data_dir == Path("some/other/dir")


def test_blank_values_are_treated_as_missing(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("SEC_USER_AGENT", "   ")
    clean_env.setenv("FRED_API_KEY", "")

    settings = load_without_dotenv()

    assert settings.sec_user_agent is None
    assert settings.fred_api_key is None


def test_api_key_is_hidden_when_printed(clean_env: pytest.MonkeyPatch) -> None:
    clean_env.setenv("FRED_API_KEY", "super-secret-key")
    settings = load_without_dotenv()

    assert "super-secret-key" not in repr(settings)
    assert "super-secret-key" not in str(settings)
