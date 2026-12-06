import pytest
from pydantic import ValidationError

from app.config import Settings


def test_blank_optional_values_are_treated_as_unset() -> None:
    settings = Settings(oidc_issuer="", git_https_token="  ", static_dir="")
    assert settings.oidc_issuer is None
    assert settings.git_https_token is None
    assert settings.static_dir is None
    assert settings.auth_mode == "local"


def test_production_requires_sign_in_git_and_a_real_secret() -> None:
    secret = "x" * 40
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(ENV="production", oidc_issuer="https://id.example", semantic_repo_url="r")
    with pytest.raises(ValidationError, match="OIDC_ISSUER"):
        Settings(ENV="production", jwt_secret=secret, semantic_repo_url="r")
    with pytest.raises(ValidationError, match="SEMANTIC_REPO_URL"):
        Settings(ENV="production", jwt_secret=secret, oidc_issuer="https://id.example")
    settings = Settings(
        ENV="production",
        jwt_secret=secret,
        oidc_issuer="https://id.example",
        semantic_repo_url="git@git.example:data/semantic.git",
        cors_origins="https://bi.example, https://admin.example",
    )
    assert settings.auth_mode == "oidc"
    assert settings.cors_origin_list == ["https://bi.example", "https://admin.example"]


def test_semantic_root_must_stay_inside_the_repository() -> None:
    assert Settings(semantic_root="/semantic_models/").semantic_root == "semantic_models"
    assert Settings(semantic_root=".").semantic_root == ""
    with pytest.raises(ValidationError, match="SEMANTIC_ROOT"):
        Settings(semantic_root="../outside")
