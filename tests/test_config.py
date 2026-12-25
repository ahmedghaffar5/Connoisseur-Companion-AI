import pytest

from core.config import ConfigurationError, Settings, secrets_as_strings


def test_environment_overrides_streamlit_secrets_and_secrets_override_defaults():
    settings = Settings.from_sources(
        {
            "APP_MODE": "gemini",
            "GEMINI_API_KEY": "environment-key",
            "APP_PASSWORD": "local-password",
        },
        {
            "APP_MODE": "demo",
            "GEMINI_API_KEY": "streamlit-key",
            "MAX_HISTORY_MESSAGES": "8",
        },
    )

    assert settings.app_mode == "gemini"
    assert settings.gemini_api_key == "environment-key"
    assert settings.max_history_messages == 8
    assert settings.live_ai_enabled
    assert "environment-key" not in repr(settings)
    assert "local-password" not in repr(settings)


def test_live_ai_is_locked_unless_password_or_explicit_public_opt_in():
    private = Settings.from_sources(
        {"APP_MODE": "gemini", "GEMINI_API_KEY": "key"}
    )
    public = Settings.from_sources(
        {
            "APP_MODE": "gemini",
            "GEMINI_API_KEY": "key",
            "ALLOW_PUBLIC_LLM": "1",
        }
    )

    assert not private.live_ai_enabled
    assert public.live_ai_enabled


@pytest.mark.parametrize(
    "env",
    [
        {"APP_MODE": "unsupported"},
        {"APP_MODE": "gemini", "GEMINI_MODEL": "gemma-4-26b-a4b-it"},
        {"APP_MODE": "gemini", "GEMINI_FALLBACK_MODEL": "gemini-3.1-flash-lite"},
        {
            "APP_MODE": "gemini",
            "GEMINI_MODEL": "gemini-3.5-flash-lite",
            "GEMINI_FALLBACK_MODEL": "gemini-3.5-flash-lite",
        },
        {"MAX_TOOL_ROUNDS": "0"},
        {"AI_TIMEOUT_SECONDS": "not-a-number"},
    ],
)
def test_invalid_or_unvalidated_configuration_fails_closed(env):
    with pytest.raises(ConfigurationError):
        Settings.from_sources(env)


def test_only_recognized_streamlit_secrets_are_copied():
    settings = secrets_as_strings(
        {
            "GEMINI_API_KEY": "key",
            "DATABASE_PASSWORD": "unrelated",
            "APP_MODE": "gemini",
        }
    )

    assert settings == {"GEMINI_API_KEY": "key", "APP_MODE": "gemini"}


def test_blank_environment_value_falls_back_to_streamlit_secret():
    settings = Settings.from_sources(
        {"GEMINI_API_KEY": ""},
        {"GEMINI_API_KEY": "streamlit-key"},
    )

    assert settings.gemini_api_key == "streamlit-key"


def test_live_model_defaults_are_validated_primary_and_fallback():
    settings = Settings.from_sources(
        {"APP_MODE": "gemini", "GEMINI_API_KEY": "key", "APP_PASSWORD": "password"}
    )

    assert settings.gemini_model == "gemini-3.1-flash-lite"
    assert settings.gemini_fallback_model == "gemini-3.5-flash-lite"
