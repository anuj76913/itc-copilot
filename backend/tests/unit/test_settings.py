from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.settings import Settings


def test_defaults_match_architecture() -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.amount_tolerance == Decimal("10.00")
    assert settings.small_diff_max_abs == Decimal("1000.00")
    assert settings.small_diff_max_pct == Decimal("1.0")
    assert settings.max_upload_mb == 25
    assert settings.max_rows_per_file == 50_000
    assert settings.groq_primary_model == "openai/gpt-oss-120b"
    assert settings.groq_secondary_model == "openai/gpt-oss-20b"
    assert settings.ai_enabled is False


def test_api_key_is_never_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "gsk_not_a_real_key")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert "gsk_not_a_real_key" not in repr(settings)
    assert settings.groq_api_key is not None
    assert settings.groq_api_key.get_secret_value() == "gsk_not_a_real_key"


def test_invalid_share_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UNMATCHED_WARNING_SHARE", "1.5")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_empty_auth_settings_mean_automatic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_ENABLED", "")
    monkeypatch.setenv("COOKIE_SECURE", "")
    local = Settings(_env_file=None)  # type: ignore[call-arg]
    assert local.auth_required is False and local.secure_cookies is False
    production = Settings(_env_file=None, app_env="production")  # type: ignore[call-arg]
    assert production.auth_required is True and production.secure_cookies is True
