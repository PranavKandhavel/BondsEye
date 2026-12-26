"""Application configuration loaded from environment variables or a `.env` file.

Secrets (API keys, contact details) are never written in code. They are read
at runtime from the environment, so the same code runs on any machine and
nothing private is committed to Git.
"""

from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed settings for Debt Wall Radar.

    Every external credential is optional at this stage: Phase 0 makes no
    network calls. Code that later needs a value must check for it and fail
    with a clear message, rather than sending a blank or invented value.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Identifies us to SEC EDGAR (required by SEC fair-access guidance).
    sec_user_agent: str | None = None
    # SecretStr hides the value in repr()/logs: it prints as '**********'.
    fred_api_key: SecretStr | None = None
    data_dir: Path = Path("data")

    @field_validator("sec_user_agent", "fred_api_key", mode="before")
    @classmethod
    def blank_means_missing(cls, value: object) -> object:
        """Treat an empty or whitespace-only value as missing (None).

        `.env.example` ships with `KEY=` lines. Without this rule, copying it
        unchanged would produce an empty string that *looks* configured.
        This mirrors a project-wide rule: missing must stay visibly missing.
        """
        if isinstance(value, str) and not value.strip():
            return None
        return value


def get_settings() -> Settings:
    """Load settings fresh from the environment and `.env` file."""
    return Settings()


class MissingConfigurationError(RuntimeError):
    """A setting required for the requested operation is not configured."""


def require_sec_user_agent(settings: Settings) -> str:
    """Return the SEC User-Agent, or stop with a clear message.

    SEC fair-access guidance requires automated requests to identify the
    requester, including a contact email. We never send requests without it,
    and never put its value in error messages or logs.
    """
    user_agent = settings.sec_user_agent
    if user_agent is None:
        raise MissingConfigurationError(
            "SEC_USER_AGENT is not set. Copy .env.example to .env and set it to an app name "
            "and contact email, e.g. 'MyApp contact@example.com'."
        )
    if "@" not in user_agent:
        raise MissingConfigurationError(
            "SEC_USER_AGENT must include a contact email address, as SEC guidance requires."
        )
    return user_agent


def require_fred_api_key(settings: Settings) -> str:
    """Return the FRED API key, or stop with a clear message.

    The key is a secret: callers must never log it or store it in a URL that
    is written to disk (the FRED client redacts it before saving metadata).
    """
    if settings.fred_api_key is None:
        raise MissingConfigurationError(
            "FRED_API_KEY is not set. Get a free key at "
            "https://fred.stlouisfed.org/docs/api/api_key.html and put it in .env."
        )
    return settings.fred_api_key.get_secret_value()
