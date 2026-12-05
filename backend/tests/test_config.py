from app.config import Settings


def test_empty_optional_github_environment_values_are_treated_as_unset() -> None:
    settings = Settings(
        github_token="",
        github_webhook_secret="",
        github_repository="",
    )

    assert settings.github_token is None
    assert settings.github_webhook_secret is None
    assert settings.github_repository is None
