import re
from functools import lru_cache

from pydantic import Field, SecretStr, field_validator, model_validator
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
    github_token: SecretStr | None = None
    github_webhook_secret: SecretStr | None = None
    github_repository: str | None = None
    github_base_branch: str = "main"
    github_semantic_root: str = "semantic_models"
    github_governance_token: SecretStr | None = None
    github_check_app_id: int | None = Field(default=None, ge=1)
    chaos_latency_ms: int = Field(default=0, ge=0)
    disable_external_telemetry: bool = True

    @field_validator(
        "github_token",
        "github_webhook_secret",
        "github_repository",
        "github_governance_token",
        mode="before",
    )
    @classmethod
    def normalize_optional_github_settings(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        if not isinstance(value, str):
            return value
        normalized = value.strip()
        return normalized or None

    @field_validator("github_check_app_id", mode="before")
    @classmethod
    def normalize_optional_github_app_id(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("github_semantic_root")
    @classmethod
    def validate_github_semantic_root(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9._/-]+", value) or any(
            part in {"", ".", ".."} for part in value.split("/")
        ):
            raise ValueError("GITHUB_SEMANTIC_ROOT must be a relative repository path")
        return value

    @model_validator(mode="after")
    def require_production_secret(self) -> "Settings":
        secret = self.jwt_secret.get_secret_value()
        if self.environment != "local" and (
            secret == "replace-this-local-development-secret" or len(secret) < 32
        ):
            raise ValueError("JWT_SECRET must be a non-placeholder value of at least 32 characters")
        if (
            self.github_governance_token
            and len(self.github_governance_token.get_secret_value()) < 32
        ):
            raise ValueError("GITHUB_GOVERNANCE_TOKEN must contain at least 32 characters")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
