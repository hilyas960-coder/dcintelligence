"""Application configuration.

Loaded once at startup from environment variables (and .env in dev).
Single source of truth — never read os.environ directly elsewhere.
"""

from pathlib import Path

from pydantic import Field, PostgresDsn
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment / .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Database
    database_url: PostgresDsn = Field(
        default="postgresql+psycopg://dcintel:dcintel_local_dev@localhost:5432/dcintel"
    )

    # API keys
    eia_api_key: str = Field(default="")

    # App
    log_level: str = Field(default="INFO")
    environment: str = Field(default="development")
    raw_data_dir: Path = Field(default=Path("./data/raw"))

    @property
    def is_development(self) -> bool:
        return self.environment == "development"


# Singleton instance — import this everywhere else
settings = Settings()
