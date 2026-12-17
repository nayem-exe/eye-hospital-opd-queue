"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for FastAPI and MySQL connection pooling."""

    app_name: str = "VisionCare Eye Hospital — OPD Queue & Appointment System"
    app_env: str = "development"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    db_host: str = "127.0.0.1"
    db_port: int = 3306
    db_user: str = "opd_user"
    db_password: str = "CareQueue#2026!"
    db_name: str = "hospital_opd"
    db_pool_name: str = "opd_pool"
    db_pool_size: int = 10

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
