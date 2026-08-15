from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    postgres_db: str = "signalforge"
    postgres_user: str = "signalforge"
    postgres_password: str = "signalforge"
    postgres_host: str = "postgres"
    postgres_port: int = 5432

    redis_url: str = "redis://redis:6379/0"

    clickhouse_host: str = "clickhouse"
    clickhouse_port: int = 8123
    clickhouse_db: str = "signalforge"
    clickhouse_user: str = "signalforge"
    clickhouse_password: str = "signalforge_dev_password"

    stream_name: str = "signalforge:observations"
    consumer_group: str = "signalforge-workers"

    source_user_agent: str = "SignalForge/0.3.3.1 demo-contact@example.com"
    github_token: str | None = None
    companies_house_api_key: str | None = None
    companies_house_company_numbers: str = ""
    open_corporates_api_token: str | None = None

    # Public connectors that work without commercial private-market credentials are enabled by default.
    # Companies House and OpenCorporates are available but remain idle until credentials/targets exist.
    ingestion_sources: str = "gdelt,sec_edgar,github,greenhouse,lever,ashby,rss,statuspage,first_party_web"
    ingestion_limit_per_source: int = 160

    gdelt_interval_seconds: int = 600
    sec_edgar_interval_seconds: int = 300
    github_interval_seconds: int = 900
    companies_house_interval_seconds: int = 600
    greenhouse_interval_seconds: int = 900
    lever_interval_seconds: int = 900
    ashby_interval_seconds: int = 900
    rss_interval_seconds: int = 300
    statuspage_interval_seconds: int = 180
    first_party_interval_seconds: int = 900
    opencorporates_interval_seconds: int = 1800

    gdelt_request_interval_seconds: float = 1.35
    sec_edgar_request_interval_seconds: float = 0.18
    github_request_interval_seconds: float = 0.60
    companies_house_request_interval_seconds: float = 0.35
    greenhouse_request_interval_seconds: float = 0.35
    lever_request_interval_seconds: float = 0.35
    ashby_request_interval_seconds: float = 0.35
    rss_request_interval_seconds: float = 0.5
    statuspage_request_interval_seconds: float = 0.35
    first_party_request_interval_seconds: float = 0.75
    opencorporates_request_interval_seconds: float = 0.75

    source_max_attempts: int = 4
    source_base_backoff_seconds: float = 0.8
    source_max_backoff_seconds: float = 20.0
    circuit_failure_threshold: int = 3
    circuit_cooldown_seconds: int = 900

    intelligence_interval_seconds: int = 30
    intelligence_window_days: int = 14

    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [value.strip() for value in self.cors_origins.split(",") if value.strip()]

    @property
    def companies_house_company_number_list(self) -> list[str]:
        return [value.strip() for value in self.companies_house_company_numbers.split(",") if value.strip()]

    @property
    def ingestion_source_list(self) -> list[str]:
        return [value.strip() for value in self.ingestion_sources.split(",") if value.strip()]

    @property
    def sqlalchemy_url(self) -> str:
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
