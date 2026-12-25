"""Safe allowlisted access to the read-only restaurant MCP tools."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from fastmcp.client import Client, PythonStdioTransport

SERVER_SCRIPT = str(Path(__file__).resolve().parents[1] / "server.py")
SERVER_ENVIRONMENT_NAMES = {
    "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATHEXT", "COMSPEC",
    "TMPDIR", "LANG", "LC_ALL", "PYTHONUTF8", "PYTHONIOENCODING",
}
TOOL_ARGUMENTS = {
    "get_restaurant_info": "restaurant_name",
    "recommend_by_vibe": "vibe",
    "get_review": "restaurant_name",
}


class MCPToolError(RuntimeError):
    """A safe MCP tool error for the chat service."""


def mcp_server_environment() -> dict[str, str]:
    return {
        name: value
        for name, value in os.environ.items()
        if name.upper() in SERVER_ENVIRONMENT_NAMES
    }


def validate_arguments(name: str, arguments: Any) -> dict[str, str]:
    if name not in TOOL_ARGUMENTS or not isinstance(arguments, dict):
        raise MCPToolError("The requested restaurant tool is not available.")
    field = TOOL_ARGUMENTS[name]
    if set(arguments) != {field}:
        raise MCPToolError("The restaurant tool arguments were invalid.")
    value = arguments[field]
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise MCPToolError("The restaurant tool query must contain 1 to 200 characters.")
    return {field: value.strip()}


def tool_declarations(tools: list[Any]) -> list[dict[str, Any]]:
    declarations = []
    for tool in tools:
        if tool.name not in TOOL_ARGUMENTS:
            continue
        schema = tool.inputSchema
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise MCPToolError("A restaurant tool has an invalid input schema.")
        declarations.append({
            "type": "function",
            "name": tool.name,
            "description": str(tool.description or "")[:500],
            "parameters": schema,
        })
    if {item["name"] for item in declarations} != set(TOOL_ARGUMENTS):
        raise MCPToolError("The restaurant MCP server is missing a required tool.")
    return declarations


class TracedMCPClient:
    def __init__(self, client: Any) -> None:
        self.client = client
        self.trace: list[dict[str, Any]] = []

    async def list_tools(self) -> list[Any]:
        return await self.client.list_tools()

    async def call_tool(
        self,
        name: str,
        arguments: Any,
        call_id: str | None = None,
    ) -> Any:
        started = time.monotonic()
        status = "error"
        try:
            validated = validate_arguments(name, arguments)
            result = await self.client.call_tool(name, validated)
            if getattr(result, "is_error", False):
                raise MCPToolError("The restaurant service could not complete that search.")
            if not any(getattr(item, "text", None) for item in result.content):
                raise MCPToolError("The restaurant service returned no usable result.")
            status = "ok"
            return result
        finally:
            self.trace.append({
                "tool": name,
                "call_id": call_id,
                "status": status,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
            })

    async def execute_model_call(self, name: str, arguments: Any, call_id: str) -> Any:
        result = await self.call_tool(name, arguments, call_id)
        try:
            return json.loads("\n".join(
                item.text for item in result.content if getattr(item, "text", None)
            ))
        except (TypeError, json.JSONDecodeError) as exc:
            raise MCPToolError("The restaurant service returned malformed data.") from exc


def open_mcp_client() -> Client:
    return Client(
        PythonStdioTransport(
            script_path=SERVER_SCRIPT,
            env=mcp_server_environment(),
        )
    )
