"""Small wrapper around the official Google Gen AI SDK."""
from __future__ import annotations

from typing import Any


class GoogleProvider:
    def __init__(self, api_key: str, timeout_seconds: int) -> None:
        from google import genai
        from google.genai import types

        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=timeout_seconds * 1000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def create_interaction(self, *, timeout: float, **request: Any) -> Any:
        return self._client.interactions.create(timeout=timeout, **request)

    def close(self) -> None:
        self._client.close()
