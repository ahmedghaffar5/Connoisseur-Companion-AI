import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from google.genai._interactions_errors import (
    APIConnectionError as InteractionsAPIConnectionError,
)
from google.genai._interactions_errors import APIError as InteractionsAPIError
from google.genai._interactions_errors import APITimeoutError
from google.genai.errors import APIError

from core.chat_service import ChatServiceError, _create_interaction, answer_with_gemini
from core.config import Settings


class FakeStep:
    def __init__(self, step_type, **values):
        self.type = step_type
        self.__dict__.update(values)

    def model_dump(self, exclude_none=True):
        return {"type": self.type, **{key: value for key, value in self.__dict__.items() if key != "type"}}


class FakeProvider:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []
        self.closed = False

    def create_interaction(self, *, timeout, **request):
        self.requests.append((timeout, request))
        return next(self.responses)

    def close(self):
        self.closed = True


class FakeMCP:
    def __init__(self):
        self.trace = []
        self.executed = []

    async def list_tools(self):
        return [
            SimpleNamespace(
                name=name,
                description="Read-only sample restaurant lookup.",
                inputSchema={
                    "type": "object",
                    "properties": {field: {"type": "string"}},
                    "required": [field],
                    "additionalProperties": False,
                },
            )
            for name, field in (
                ("get_restaurant_info", "restaurant_name"),
                ("recommend_by_vibe", "vibe"),
                ("get_review", "restaurant_name"),
            )
        ]

    async def execute_model_call(self, name, arguments, call_id):
        self.executed.append((name, arguments, call_id))
        self.trace.append({"tool": name, "status": "ok", "elapsed_ms": 1})
        return {"status": "found", "name": "Cinder & Coast"}


class FakeQuota:
    def __init__(self):
        self.reservations = []
        self.usage = []

    def reserve(self, model, estimate, session_id):
        token = f"reservation-{len(self.reservations)}"
        self.reservations.append((token, model, estimate, session_id))
        return token

    def record_usage(self, model, reservation_id, actual_tokens):
        self.usage.append((model, reservation_id, actual_tokens))


def settings(**overrides):
    values = {
        "APP_MODE": "gemini",
        "GEMINI_API_KEY": "not-a-real-key",
        "APP_PASSWORD": "local-test-password",
    }
    values.update(overrides)
    return Settings.from_sources(values)


@pytest.mark.asyncio
async def test_gemini_tool_calls_preserve_step_metadata_and_call_ids():
    model_step = FakeStep(
        "function_call",
        id="call-1",
        name="get_restaurant_info",
        arguments={"restaurant_name": "Cinder & Coast"},
        thought_signature="signature-metadata",
    )
    thought_step = FakeStep("thought", signature="thought-metadata")
    provider = FakeProvider(
        [
            SimpleNamespace(steps=[thought_step, model_step], output_text=""),
            SimpleNamespace(
                steps=[],
                output_text="Cinder & Coast is a fictional sample.",
                usage=SimpleNamespace(total_input_tokens=12, total_output_tokens=8),
            ),
        ]
    )
    mcp = FakeMCP()
    quota = FakeQuota()

    with patch("core.chat_service.GoogleProvider", return_value=provider):
        answer, trace = await answer_with_gemini(
            "Tell me about Cinder & Coast",
            [{"role": "user", "content": "I like quiet places."}],
            "auto",
            settings(),
            session_id="session-a",
            mcp_client=mcp,
            quota=quota,
        )

    assert answer.startswith("Cinder & Coast")
    assert trace == mcp.trace
    assert mcp.executed == [
        ("get_restaurant_info", {"restaurant_name": "Cinder & Coast"}, "call-1")
    ]
    assert len(provider.requests) == 2
    first_request = provider.requests[0][1]
    second_request = provider.requests[1][1]
    assert "general-purpose assistant" in first_request["system_instruction"]
    assert first_request["store"] is False
    assert first_request["automatic_continuation"] is False
    assert len(first_request["tools"]) == 3
    assert second_request["input"][-1] == {
        "type": "function_result",
        "name": "get_restaurant_info",
        "call_id": "call-1",
        "result": {"status": "found", "name": "Cinder & Coast"},
    }
    assert any(
        step.get("signature") == "thought-metadata"
        or step.get("thought_signature") == "signature-metadata"
        for step in second_request["input"]
    )
    assert len(quota.reservations) == 2
    assert quota.reservations[0][2] >= settings().standard_output_tokens
    assert quota.usage == [("gemini-3.1-flash-lite", "reservation-1", 20)]
    assert provider.closed


@pytest.mark.asyncio
async def test_general_mode_never_starts_or_receives_mcp_tools():
    provider = FakeProvider([
        SimpleNamespace(
            steps=[],
            output_text="Here is a general answer.",
            usage=SimpleNamespace(total_input_tokens=5, total_output_tokens=4),
        )
    ])

    with patch("core.chat_service.GoogleProvider", return_value=provider):
        answer, trace = await answer_with_gemini(
            "Explain recursion",
            [],
            "general",
            settings(),
            quota=FakeQuota(),
        )

    assert answer == "Here is a general answer."
    assert trace == []
    assert "tools" not in provider.requests[0][1]
    assert provider.requests[0][1]["store"] is False
    assert provider.requests[0][1]["automatic_continuation"] is False


@pytest.mark.asyncio
async def test_missing_protected_access_fails_before_provider_initialization():
    locked_settings = settings(APP_PASSWORD="", ALLOW_PUBLIC_LLM="0")

    with (
        patch("core.chat_service.GoogleProvider") as provider,
        pytest.raises(ChatServiceError, match="not enabled"),
    ):
        await answer_with_gemini("Hello", [], "general", locked_settings)
    provider.assert_not_called()


@pytest.mark.asyncio
async def test_unbounded_tool_loop_stops_at_configured_round_limit():
    request = FakeStep(
        "function_call",
        id="call-1",
        name="get_restaurant_info",
        arguments={"restaurant_name": "Cinder & Coast"},
    )
    provider = FakeProvider([
        SimpleNamespace(steps=[request], output_text=""),
        SimpleNamespace(steps=[request], output_text=""),
    ])
    mcp = FakeMCP()
    quota = FakeQuota()

    with (
        patch("core.chat_service.GoogleProvider", return_value=provider),
        pytest.raises(ChatServiceError, match="tool limit"),
    ):
        await answer_with_gemini(
            "Find a restaurant",
            [],
            "dining",
            settings(MAX_TOOL_ROUNDS="1"),
            mcp_client=mcp,
            quota=quota,
        )

    assert len(provider.requests) == 2
    assert len(mcp.executed) == 1
    assert len(quota.reservations) == 2


@pytest.mark.asyncio
async def test_transient_retry_is_reserved_as_a_separate_provider_attempt(monkeypatch):
    class RetryingProvider:
        def __init__(self):
            self.calls = 0

        def create_interaction(self, *, timeout, **request):
            self.calls += 1
            if self.calls == 1:
                raise APIError(503, {"message": "temporary"})
            return SimpleNamespace(output_text="Recovered.")

    async def no_wait(_delay):
        return None

    provider = RetryingProvider()
    quota = FakeQuota()
    monkeypatch.setattr("core.chat_service.asyncio.sleep", no_wait)

    response = await _create_interaction(
        provider,
        {"model": "gemini-3.5-flash-lite", "input": []},
        settings(),
        "session-a",
        quota,
        time.monotonic() + 10,
    )

    assert response.output_text == "Recovered."
    assert provider.calls == 2
    assert len(quota.reservations) == 2


@pytest.mark.parametrize("error_kind", ["timeout", "connection", "server"])
@pytest.mark.asyncio
async def test_interactions_errors_retry_and_reserve_each_attempt(monkeypatch, error_kind):
    request = SimpleNamespace()
    if error_kind == "timeout":
        failure = APITimeoutError(request)
    elif error_kind == "connection":
        failure = InteractionsAPIConnectionError(
            message="sensitive connection details",
            request=request,
        )
    else:
        failure = InteractionsAPIError(
            "sensitive provider details",
            request,
            body={"message": "sensitive provider details"},
        )
        failure.status_code = 503

    class RetryingProvider:
        def __init__(self):
            self.calls = 0

        def create_interaction(self, *, timeout, **request):
            self.calls += 1
            if self.calls == 1:
                raise failure
            return SimpleNamespace(
                output_text="Recovered.",
                usage=SimpleNamespace(total_input_tokens=5, total_output_tokens=2),
            )

    async def no_wait(_delay):
        return None

    provider = RetryingProvider()
    quota = FakeQuota()
    monkeypatch.setattr("core.chat_service.asyncio.sleep", no_wait)

    response = await _create_interaction(
        provider,
        {"model": "gemini-3.1-flash-lite", "input": []},
        settings(AI_MAX_RETRIES="1"),
        "session-a",
        quota,
        time.monotonic() + 10,
    )

    assert response.output_text == "Recovered."
    assert provider.calls == 2
    assert len(quota.reservations) == 2
    assert quota.usage == [("gemini-3.1-flash-lite", "reservation-1", 7)]


def test_interactions_timeout_is_sanitized_and_a_later_turn_recovers():
    import asyncio

    from streamlit_app import handle_event, new_session

    class TimeoutThenRecoveryProvider(FakeProvider):
        def create_interaction(self, *, timeout, **request):
            self.requests.append((timeout, request))
            response = next(self.responses)
            if isinstance(response, BaseException):
                raise response
            return response

    provider = TimeoutThenRecoveryProvider([
        APITimeoutError(SimpleNamespace()),
        APITimeoutError(SimpleNamespace()),
        APITimeoutError(SimpleNamespace()),
        APITimeoutError(SimpleNamespace()),
        SimpleNamespace(output_text="The next turn succeeded."),
    ])
    quota = FakeQuota()
    test_settings = settings(AI_MAX_RETRIES="1", GEMINI_FALLBACK_MODEL="")

    def runner(question, history, route, mode):
        return asyncio.run(
            answer_with_gemini(
                question,
                history,
                route,
                test_settings,
                quota=quota,
            )
        )

    with patch("core.chat_service.GoogleProvider", return_value=provider):
        state = new_session()
        first_id = state["active"]
        state = handle_event(
            state,
            {
                "id": "timeout-send",
                "type": "send",
                "question": "First question",
                "route": "general",
                "chat": first_id,
            },
            runner,
            "gemini",
            live_enabled=True,
        )

        failed_reply = state["chats"][0]["messages"][-1]
        assert state["ack"] == "timeout-send"
        assert failed_reply["failed"] is True
        assert failed_reply["content"] == "The request timed out. Please try again."
        assert "sensitive" not in failed_reply["content"]

        state = handle_event(
            state,
            {
                "id": "recovery-send",
                "type": "send",
                "question": "Try again",
                "route": "general",
                "chat": first_id,
            },
            runner,
            "gemini",
            live_enabled=True,
        )

    recovered_reply = state["chats"][0]["messages"][-1]
    assert state["ack"] == "recovery-send"
    assert recovered_reply["content"] == "The next turn succeeded."
    assert not recovered_reply.get("failed", False)
    assert [request["model"] for _, request in provider.requests] == [
        "gemini-3.1-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ]
    assert len(quota.reservations) == 5


@pytest.mark.asyncio
async def test_fallback_runs_after_primary_failure_before_any_interaction(monkeypatch):
    class FallbackProvider:
        def __init__(self):
            self.models = []
            self.requests = []

        def create_interaction(self, *, timeout, **request):
            self.models.append(request["model"])
            self.requests.append(request)
            if request["model"] == "gemini-3.1-flash-lite":
                raise APIError(503, {"message": "redacted"})
            return SimpleNamespace(
                output_text="Fallback answer.",
                usage=SimpleNamespace(total_input_tokens=7, total_output_tokens=3),
            )

        def close(self):
            return None

    async def no_wait(_delay):
        return None

    provider = FallbackProvider()
    quota = FakeQuota()
    monkeypatch.setattr("core.chat_service.asyncio.sleep", no_wait)

    with patch("core.chat_service.GoogleProvider", return_value=provider):
        answer, _ = await answer_with_gemini(
            "Explain recursion",
            [{"role": "user", "content": "I am learning Python."}],
            "general",
            settings(),
            session_id="session-fallback",
            quota=quota,
        )

    assert answer == "Fallback answer."
    assert provider.models == ["gemini-3.1-flash-lite"] * 3 + ["gemini-3.5-flash-lite"]
    assert provider.requests[0]["input"] == provider.requests[-1]["input"]
    assert [item[1] for item in quota.reservations] == [
        "gemini-3.1-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-3.1-flash-lite",
        "gemini-3.5-flash-lite",
    ]


@pytest.mark.asyncio
async def test_fallback_does_not_replay_after_mcp_tool_execution(monkeypatch):
    call = FakeStep(
        "function_call",
        id="call-1",
        name="get_restaurant_info",
        arguments={"restaurant_name": "Cinder & Coast"},
    )

    class FailingContinuationProvider:
        def __init__(self):
            self.models = []

        def create_interaction(self, *, timeout, **request):
            self.models.append(request["model"])
            if len(self.models) == 1:
                return SimpleNamespace(steps=[call], output_text="")
            raise APITimeoutError(SimpleNamespace())

        def close(self):
            return None

    async def no_wait(_delay):
        return None

    provider = FailingContinuationProvider()
    mcp = FakeMCP()
    monkeypatch.setattr("core.chat_service.asyncio.sleep", no_wait)

    with (
        patch("core.chat_service.GoogleProvider", return_value=provider),
        pytest.raises(ChatServiceError, match="timed out"),
    ):
        await answer_with_gemini(
            "Tell me about Cinder & Coast",
            [],
            "dining",
            settings(),
            mcp_client=mcp,
            quota=FakeQuota(),
        )

    assert mcp.executed == [
        ("get_restaurant_info", {"restaurant_name": "Cinder & Coast"}, "call-1")
    ]
    assert provider.models == ["gemini-3.1-flash-lite"] * 4
