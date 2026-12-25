from types import SimpleNamespace

import pytest

from services.mcp_service import (
    MCPToolError,
    TracedMCPClient,
    mcp_server_environment,
    validate_arguments,
)


@pytest.mark.parametrize(
    "name,arguments",
    [
        ("not_a_tool", {"restaurant_name": "Cinder & Coast"}),
        ("get_restaurant_info", {"restaurant_name": "Cinder & Coast", "extra": "x"}),
        ("get_restaurant_info", {"restaurant_name": ""}),
        ("get_review", {"restaurant_name": "x" * 201}),
    ],
)
def test_tool_calls_are_allowlisted_and_argument_bounded(name, arguments):
    with pytest.raises(MCPToolError):
        validate_arguments(name, arguments)


class FakeClient:
    async def call_tool(self, name, arguments):
        return SimpleNamespace(
            is_error=False,
            content=[SimpleNamespace(text='{"status":"found"}')],
        )


@pytest.mark.asyncio
async def test_tool_trace_keeps_provider_call_id_and_parsed_result():
    client = TracedMCPClient(FakeClient())

    result = await client.execute_model_call(
        "get_restaurant_info",
        {"restaurant_name": " Cinder & Coast "},
        "call-7",
    )

    assert result == {"status": "found"}
    assert client.trace == [{
        "tool": "get_restaurant_info",
        "call_id": "call-7",
        "status": "ok",
        "elapsed_ms": client.trace[0]["elapsed_ms"],
    }]


def test_mcp_subprocess_environment_excludes_application_credentials(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("APP_PASSWORD", "test-password")
    monkeypatch.setenv("PATH", "system-path")

    environment = mcp_server_environment()

    assert environment["PATH"] == "system-path"
    assert "GEMINI_API_KEY" not in environment
    assert "APP_PASSWORD" not in environment
