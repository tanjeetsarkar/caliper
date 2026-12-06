import re
from functools import lru_cache

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER_SECRET = "replace-this-local-development-secret"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", populate_by_name=True)

    # Core
    environment: str = Field(default="local", alias="ENV")
    public_url: str = "http://localhost:8000"
    static_dir: str | None = None
    cors_origins: str = "http://localhost:5173"

    # Metadata database (charts, dashboards, drafts, audit)
    metadata_db_url: str = (
        "postgresql+asyncpg://caliper:localdevpassword@localhost:5432/caliper_meta"
    )

    # Warehouse. Connections are declared in project.yaml; secrets come from
    # CALIPER_DS_<NAME>_URL environment variables (read by the adapter registry).
    duckdb_path: str = "../data/local_warehouse.duckdb"

    # Git
    semantic_repo_url: str = ""
    semantic_repo_branch: str = "main"
    semantic_root: str = "semantic_models"
    semantic_repo_cache: str = "../data/semantic-repo.git"
    semantic_dir: str = "../semantic_models"
    git_author_name: str = "Caliper"
    git_author_email: str = "caliper@localhost"
    git_ssh_key_path: str | None = None
    git_https_username: str = "oauth2"
    git_https_token: SecretStr | None = None
    semantic_sync_interval: int = Field(default=0, ge=0)

    # Identity. JWT_SECRET only signs demo sign-in tokens, which are accepted in ENV=local only.
    jwt_secret: SecretStr = SecretStr(_PLACEHOLDER_SECRET)
    jwt_algorithm: str = "HS256"
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_client_id: str | None = None
    oidc_scopes: str = "openid profile email"
    oidc_tenant_claim: str = "tenant_id"
    oidc_default_tenant: str = "default"
    oidc_roles_claim: str = "roles"
    oidc_role_prefix: str = ""
    oidc_default_role: str = "viewer"
    oidc_org_units_claim: str = "rls_attributes.allowed_org_units"
    oidc_name_claim: str = "name"

    # Development helpers
    chaos_latency_ms: int = Field(default=0, ge=0)

    @field_validator(
        "oidc_issuer", "oidc_audience", "oidc_client_id", "git_ssh_key_path", "static_dir",
        mode="before",
    )
    @classmethod
    def blank_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("git_https_token", mode="before")
    @classmethod
    def blank_secret_to_none(cls, value: object) -> object:
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("semantic_root")
    @classmethod
    def validate_semantic_root(cls, value: str) -> str:
        cleaned = value.strip().strip("/")
        if cleaned in {"", "."}:
            return ""
        if not re.fullmatch(r"[A-Za-z0-9._/-]+", cleaned) or any(
            part in {"", ".", ".."} for part in cleaned.split("/")
        ):
            raise ValueError("SEMANTIC_ROOT must be a relative path inside the repository")
        return cleaned

    @field_validator("oidc_default_role")
    @classmethod
    def validate_default_role(cls, value: str) -> str:
        if value not in {"viewer", "analyst", "steward", "admin"}:
            raise ValueError("OIDC_DEFAULT_ROLE must be viewer, analyst, steward or admin")
        return value

    @model_validator(mode="after")
    def require_production_settings(self) -> "Settings":
        if self.environment == "local":
            return self
        if not self.oidc_issuer:
            raise ValueError("OIDC_ISSUER is required outside local development (ENV=local)")
        if not self.oidc_audience:
            raise ValueError(
                "OIDC_AUDIENCE is required outside local development, so tokens issued "
                "for other applications are rejected"
            )
        if not self.semantic_repo_url:
            raise ValueError("SEMANTIC_REPO_URL is required outside local development")
        return self

    @property
    def auth_mode(self) -> str:
        return "oidc" if self.oidc_issuer else "local"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
