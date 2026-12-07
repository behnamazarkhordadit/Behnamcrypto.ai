from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "Behnam Crypto AI API"
    environment: str = "development"
    host: str = "0.0.0.0"
    port: int = 8000
    cors_origins: str = "http://localhost:3000,http://10.0.2.2:8000"
    default_exchange: str = "binance"
    request_timeout_ms: int = 15000
    data_dir: str = ""  # folder for the SQLite journal and backups (default: backend/data)
    journal_rate_limit_per_min: int = 60
    journal_backups_to_keep: int = 14
    api_key: str = ""  # if set, journal endpoints require header X-API-Key
    markets_cache_seconds: int = 600
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]

settings = Settings()
