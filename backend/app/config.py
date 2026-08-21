"""Application configuration.

All settings are read from environment variables (or a local ``.env`` file)
so the same image can run in dev, staging and production unchanged.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- Application -----------------------------------------------------
    app_name: str = "ConvoSphere"
    environment: str = "development"
    debug: bool = True

    # --- Persistence -----------------------------------------------------
    # SQLite by default so the project runs with zero infrastructure.
    # docker-compose overrides this with a PostgreSQL DSN.
    database_url: str = "sqlite+aiosqlite:///./convosphere.db"

    # --- Broker / presence ----------------------------------------------
    # When unset, an in-process broker is used (single-node development).
    # When set, Redis Pub/Sub fans messages out across every backend replica.
    redis_url: str | None = None
    presence_ttl_seconds: int = 60

    # --- Security --------------------------------------------------------
    jwt_secret: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 30

    # --- Limits ----------------------------------------------------------
    max_group_members: int = 5000
    message_rate_limit_per_minute: int = 120
    max_message_length: int = 8000

    # --- CORS ------------------------------------------------------------
    cors_origins: str = "http://localhost:3000,http://localhost:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            origin.strip() for origin in self.cors_origins.split(",") if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
