from functools import lru_cache

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = Field(default="local", alias="ENV")
    metadata_db_url: str = (
        "postgresql+asyncpg://caliper:localdevpassword@localhost:5432/caliper_meta"
    )
    duckdb_path: str = "../data/local_warehouse.duckdb"
    semantic_dir: str = "../semantic_models"
    jwt_secret: SecretStr = SecretStr("replace-this-local-development-secret")
    jwt_algorithm: str = "HS256"
    chaos_latency_ms: int = Field(default=0, ge=0)
    disable_external_telemetry: bool = True

    @model_validator(mode="after")
    def require_production_secret(self) -> "Settings":
        secret = self.jwt_secret.get_secret_value()
        if self.environment != "local" and (
            secret == "replace-this-local-development-secret" or len(secret) < 32
        ):
            raise ValueError("JWT_SECRET must be a non-placeholder value of at least 32 characters")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
