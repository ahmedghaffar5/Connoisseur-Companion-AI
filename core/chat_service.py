"""Stateless Gemini interactions and bounded MCP tool orchestration."""
from __future__ import annotations

import asyncio
import json
import time
from email.utils import parsedate_to_datetime
from typing import Any
from uuid import uuid4

# Interactions API errors use a separate hierarchy from the legacy SDK errors.
from google.genai._interactions_errors import (
    APIConnectionError as InteractionsAPIConnectionError,
)
from google.genai._interactions_errors import APIError as InteractionsAPIError
from google.genai._interactions_errors import APITimeoutError
from google.genai.errors import APIError as GenAIAPIError

from core.config import Settings
from core.model_router import select_model
from core.prompts import DINING_SYSTEM_INSTRUCTION, GENERAL_SYSTEM_INSTRUCTION
from core.quota import QuotaManager, estimate_tokens, quota_manager
from providers.google_provider import GoogleProvider
from services.mcp_service import MCPToolError, TracedMCPClient, tool_declarations

_PROVIDER_API_ERRORS = (InteractionsAPIError, GenAIAPIError)


class ChatServiceError(RuntimeError):
    """A safe-to-display model request failure."""


def _value(obj: Any, name: str, default: Any = None) -> Any:
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def _step_type(step: Any) -> str:
    value = _value(step, "type", "")
    return getattr(value, "value", value)


def _step_dict(step: Any) -> dict[str, Any]:
    if isinstance(step, dict):
        return step
    return step.model_dump(exclude_none=True)


def _text_input(text: str) -> dict[str, Any]:
    return {"type": "user_input", "content": [{"type": "text", "text": text}]}


def _model_output(text: str) -> dict[str, Any]:
    return {"type": "model_output", "content": [{"type": "text", "text": text}]}


def _build_history(
    history: list[dict[str, Any]],
    question: str,
    max_messages: int,
    max_tokens: int,
) -> list[dict[str, Any]]:
    valid = []
    for message in history[-max_messages:]:
        role = message.get("role")
        content = message.get("content")
        if role not in {"user", "assistant"} or not isinstance(content, str):
            continue
        if message.get("failed"):
            continue
        content = content[:6000]
        valid.append(_text_input(content) if role == "user" else _model_output(content))
    current = _text_input(question)
    while valid and estimate_tokens(json.dumps(valid, ensure_ascii=False) + question) > max_tokens:
        valid.pop(0)
    return valid + [current]


def _function_calls(interaction: Any) -> list[Any]:
    return [
        step for step in (_value(interaction, "steps", []) or [])
        if _step_type(step) == "function_call"
    ]


def _api_status(error: Exception) -> Any:
    status = getattr(error, "status_code", None)
    return status if status is not None else getattr(error, "code", None)


def _safe_api_error_message(error: Exception) -> str:
    if isinstance(error, APITimeoutError):
        return "The request timed out. Please try again."
    if isinstance(error, InteractionsAPIConnectionError):
        return "The AI service could not be reached. Please try again."
    if _api_status(error) == 429:
        return "The AI service is temporarily rate-limited. Please try again shortly."
    return "The AI provider could not complete this request. Please retry later."


def _retry_delay(error: Exception, retry_number: int) -> float | None:
    if isinstance(error, InteractionsAPIConnectionError):
        return min(0.5 * (2 ** retry_number), 4.0)

    status = _api_status(error)
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", {}) or {}
    retry_after = headers.get("Retry-After") if hasattr(headers, "get") else None
    if status == 429:
        if not retry_after:
            return None
        try:
            return max(0.0, float(retry_after))
        except ValueError:
            try:
                target = parsedate_to_datetime(retry_after)
                return max(0.0, (target - target.now(target.tzinfo)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                return None
    if status in {408, 500, 502, 503, 504, 529}:
        return min(0.5 * (2 ** retry_number), 4.0)
    return None


async def _create_interaction(
    provider: GoogleProvider,
    request: dict[str, Any],
    settings: Settings,
    session_id: str,
    quota: QuotaManager,
    deadline: float,
) -> Any:
    model = request["model"]
    request_size = json.dumps(request, ensure_ascii=False, default=str)
    for retry_number in range(settings.ai_max_retries + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ChatServiceError("The request timed out. Please try again.")
        reservation_id = quota.reserve(
            model,
            estimate_tokens(request_size) + settings.standard_output_tokens,
            session_id,
        )
        try:
            response = await asyncio.wait_for(
                asyncio.to_thread(
                    provider.create_interaction,
                    timeout=remaining,
                    **request,
                ),
                timeout=remaining + 0.5,
            )
        except _PROVIDER_API_ERRORS as exc:
            delay = _retry_delay(exc, retry_number)
            if delay is None or retry_number >= settings.ai_max_retries:
                raise ChatServiceError(
                    _safe_api_error_message(exc)
                ) from exc
            remaining = deadline - time.monotonic()
            if delay >= remaining:
                raise ChatServiceError(
                    _safe_api_error_message(exc)
                ) from exc
            await asyncio.sleep(delay)
            continue
        except TimeoutError as exc:
            raise ChatServiceError("The request timed out. Please try again.") from exc

        usage = _value(response, "usage")
        actual_tokens = (
            (_value(usage, "total_input_tokens", 0) or 0)
            + (_value(usage, "total_output_tokens", 0) or 0)
        )
        if actual_tokens:
            quota.record_usage(model, reservation_id, actual_tokens)
        return response
    raise ChatServiceError("The AI provider could not complete this request.")


async def answer_with_gemini(
    question: str,
    history: list[dict[str, Any]],
    route: str,
    settings: Settings,
    session_id: str | None = None,
    mcp_client: TracedMCPClient | None = None,
    quota: QuotaManager = quota_manager,
) -> tuple[str, list[dict[str, Any]]]:
    if route not in {"auto", "general", "dining"}:
        raise ValueError("Unsupported assistant mode.")
    if not settings.live_ai_enabled:
        raise ChatServiceError(
            "Live AI is not enabled. Configure credentials and access protection, or choose Offline Demo."
        )

    session_id = session_id or uuid4().hex
    profile = select_model(route, settings.gemini_model)
    fallback_profile = (
        select_model(route, settings.gemini_fallback_model)
        if settings.gemini_fallback_model
        else None
    )
    system_instruction = (
        DINING_SYSTEM_INSTRUCTION if route == "dining" else GENERAL_SYSTEM_INSTRUCTION
    )
    declarations: list[dict[str, Any]] = []
    if route != "general":
        if mcp_client is None:
            raise ChatServiceError("Dining tools are unavailable right now.")
        declarations = tool_declarations(await mcp_client.list_tools())

    deadline = time.monotonic() + settings.ai_timeout_seconds
    input_steps = _build_history(
        history,
        question,
        settings.max_history_messages,
        settings.max_context_tokens,
    )
    provider = GoogleProvider(settings.gemini_api_key, settings.ai_timeout_seconds)
    fallback_attempted = False
    interaction_completed = False
    tool_rounds = 0
    try:
        while True:
            request: dict[str, Any] = {
                "model": profile.model_id,
                "input": input_steps,
                "system_instruction": system_instruction,
                "generation_config": {
                    "max_output_tokens": settings.standard_output_tokens,
                },
                "store": False,
                "automatic_continuation": False,
            }
            if declarations:
                request["tools"] = declarations
            try:
                interaction = await _create_interaction(
                    provider, request, settings, session_id, quota, deadline
                )
            except ChatServiceError:
                if (
                    not interaction_completed
                    and not fallback_attempted
                    and fallback_profile is not None
                ):
                    profile = fallback_profile
                    fallback_attempted = True
                    continue
                raise
            interaction_completed = True
            calls = _function_calls(interaction)
            if not calls:
                answer = _value(interaction, "output_text", "")
                if not isinstance(answer, str) or not answer.strip():
                    raise ChatServiceError("The AI provider returned an empty response.")
                return answer.strip(), mcp_client.trace if mcp_client else []
            if tool_rounds >= settings.max_tool_rounds:
                raise ChatServiceError(
                    "I reached the restaurant-tool limit before completing the answer. Please narrow the request."
                )

            input_steps.extend(_step_dict(step) for step in (_value(interaction, "steps", []) or []))
            results = []
            for call in calls:
                name = _value(call, "name")
                call_id = _value(call, "id")
                arguments = _value(call, "arguments")
                if not isinstance(call_id, str) or not call_id:
                    raise ChatServiceError("The AI provider returned an invalid tool call.")
                try:
                    result = await mcp_client.execute_model_call(name, arguments, call_id)
                except MCPToolError:
                    result = {"error": "The requested restaurant tool could not complete the search."}
                results.append({
                    "type": "function_result",
                    "name": name,
                    "call_id": call_id,
                    "result": result,
                })
            input_steps.extend(results)
            tool_rounds += 1
    finally:
        await asyncio.to_thread(provider.close)
