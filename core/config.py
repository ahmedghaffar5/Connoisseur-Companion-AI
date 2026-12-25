"""Validated application settings with environment-over-Streamlit precedence."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from core.model_router import (
    DEFAULT_FALLBACK_MODEL,
    DEFAULT_PRIMARY_MODEL,
    MODEL_REGISTRY,
)


class ConfigurationError(ValueError):
    """A safe-to-display configuration error."""


def _setting(name: str, env: Mapping[str, str], secrets: Mapping[str, str]) -> str:
    value = env.get(name)
    if value is None or not value.strip():
        value = secrets.get(name, "")
    return str(value).strip() if value is not None else ""


def _positive_int(name: str, value: str, default: int, maximum: int) -> int:
    if not value:
        return default
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be a whole number.") from exc
    if not 1 <= parsed <= maximum:
        raise ConfigurationError(f"{name} must be between 1 and {maximum}.")
    return parsed


@dataclass(frozen=True)
class Settings:
    app_mode: str
    gemini_api_key: str = field(repr=False)
    gemini_model: str
    gemini_fallback_model: str
    app_password: str = field(repr=False)
    allow_public_llm: bool
    max_history_messages: int
    max_context_tokens: int
    max_tool_rounds: int
    max_concurrent_requests: int
    ai_timeout_seconds: int
    ai_max_retries: int
    standard_output_tokens: int

    @property
    def live_ai_enabled(self) -> bool:
        return bool(
            self.app_mode == "gemini"
            and self.gemini_api_key
            and (self.app_password or self.allow_public_llm)
        )

    @classmethod
    def from_sources(
        cls,
        env: Mapping[str, str] | None = None,
        secrets: Mapping[str, str] | None = None,
    ) -> Settings:
        env = env or {}
        secrets = secrets or {}

        def get(name: str) -> str:
            return _setting(name, env, secrets)

        app_mode = get("APP_MODE").lower() or "demo"
        if app_mode not in {"demo", "gemini"}:
            raise ConfigurationError("APP_MODE must be demo or gemini.")

        gemini_model = get("GEMINI_MODEL") or DEFAULT_PRIMARY_MODEL
        primary_profile = MODEL_REGISTRY.get(gemini_model)
        if primary_profile is None or not primary_profile.enabled:
            raise ConfigurationError(
                "The configured primary Gemini model is not enabled."
            )

        fallback_model = get("GEMINI_FALLBACK_MODEL")
        if not fallback_model and gemini_model != DEFAULT_FALLBACK_MODEL:
            fallback_model = DEFAULT_FALLBACK_MODEL
        if fallback_model:
            fallback_profile = MODEL_REGISTRY.get(fallback_model)
            if fallback_profile is None or not fallback_profile.enabled:
                raise ConfigurationError(
                    "The configured Gemini fallback model is not enabled."
                )
            if fallback_model == gemini_model:
                raise ConfigurationError(
                    "The primary and fallback Gemini models must be different."
                )

        allow_public = get("ALLOW_PUBLIC_LLM") == "1"
        return cls(
            app_mode=app_mode,
            gemini_api_key=get("GEMINI_API_KEY"),
            gemini_model=gemini_model,
            gemini_fallback_model=fallback_model,
            app_password=get("APP_PASSWORD"),
            allow_public_llm=allow_public,
            max_history_messages=_positive_int(
                "MAX_HISTORY_MESSAGES", get("MAX_HISTORY_MESSAGES"), 10, 50
            ),
            max_context_tokens=_positive_int(
                "MAX_CONTEXT_TOKENS", get("MAX_CONTEXT_TOKENS"), 8000, 32_000
            ),
            max_tool_rounds=_positive_int(
                "MAX_TOOL_ROUNDS", get("MAX_TOOL_ROUNDS"), 3, 5
            ),
            max_concurrent_requests=_positive_int(
                "MAX_CONCURRENT_REQUESTS",
                get("MAX_CONCURRENT_REQUESTS"),
                3,
                10,
            ),
            ai_timeout_seconds=_positive_int(
                "AI_TIMEOUT_SECONDS", get("AI_TIMEOUT_SECONDS"), 60, 180
            ),
            ai_max_retries=_positive_int("AI_MAX_RETRIES", get("AI_MAX_RETRIES"), 2, 2),
            standard_output_tokens=_positive_int(
                "AI_STANDARD_OUTPUT_TOKENS",
                get("AI_STANDARD_OUTPUT_TOKENS"),
                1024,
                4096,
            ),
        )


def secrets_as_strings(secrets: Mapping[str, object]) -> dict[str, str]:
    """Copy only recognized configuration keys; never serialize all secrets."""
    names = {
        "APP_MODE", "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_FALLBACK_MODEL",
        "APP_PASSWORD", "ALLOW_PUBLIC_LLM", "MAX_HISTORY_MESSAGES",
        "MAX_CONTEXT_TOKENS", "MAX_TOOL_ROUNDS", "MAX_CONCURRENT_REQUESTS", "AI_TIMEOUT_SECONDS",
        "AI_MAX_RETRIES", "AI_STANDARD_OUTPUT_TOKENS",
    }
    return {
        name: str(secrets[name])
        for name in names
        if name in secrets
    }
