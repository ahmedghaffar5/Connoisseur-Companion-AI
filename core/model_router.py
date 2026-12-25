"""Capabilities for the models currently permitted by application policy."""
from __future__ import annotations

from dataclasses import dataclass

DEFAULT_PRIMARY_MODEL = "gemini-3.1-flash-lite"
DEFAULT_FALLBACK_MODEL = "gemini-3.5-flash-lite"


@dataclass(frozen=True)
class ModelProfile:
    model_id: str
    capabilities: frozenset[str]
    enabled: bool
    verification: str


MODEL_REGISTRY = {
    "gemini-3.5-flash-lite": ModelProfile(
        model_id="gemini-3.5-flash-lite",
        capabilities=frozenset({"general", "function_calling"}),
        enabled=True,
        verification=(
            "Owner live verification passed general generation, contextual follow-up, "
            "and restaurant MCP function calling."
        ),
    ),
    "gemini-3.1-flash-lite": ModelProfile(
        model_id="gemini-3.1-flash-lite",
        capabilities=frozenset({"general", "function_calling"}),
        enabled=True,
        verification=(
            "Owner live verification passed general generation, contextual follow-up, "
            "and restaurant MCP function calling."
        ),
    ),
    "gemma-4-26b-a4b-it": ModelProfile(
        model_id="gemma-4-26b-a4b-it",
        capabilities=frozenset(),
        enabled=False,
        verification=(
            "Owner reported InternalServerError for general generation; contextual "
            "follow-up passed. Disabled pending further validation."
        ),
    ),
    "gemma-4-31b-it": ModelProfile(
        model_id="gemma-4-31b-it",
        capabilities=frozenset(),
        enabled=False,
        verification=(
            "Owner reported InternalServerError for general generation and "
            "APITimeoutError for contextual follow-up. Disabled pending validation."
        ),
    ),
}


class ModelSelectionError(ValueError):
    """Raised when no enabled model has the requested capabilities."""


def select_model(route: str, requested_model: str) -> ModelProfile:
    profile = MODEL_REGISTRY.get(requested_model)
    if profile is None or not profile.enabled:
        raise ModelSelectionError("The configured AI model is not enabled.")
    required = "general" if route == "general" else "function_calling"
    if required not in profile.capabilities:
        raise ModelSelectionError("No enabled model supports this assistant mode.")
    return profile
