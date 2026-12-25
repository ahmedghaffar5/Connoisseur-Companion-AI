"""Opt-in, bounded Gemini verification. Never run from CI or the app."""
from __future__ import annotations

import argparse
import asyncio
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import dotenv_values
from google import genai
from google.genai import types
from google.genai.errors import APIError

from core.prompts import DINING_SYSTEM_INSTRUCTION, GENERAL_SYSTEM_INSTRUCTION
from services.mcp_service import (
    TracedMCPClient,
    open_mcp_client,
    tool_declarations,
)

ROOT = Path(__file__).resolve().parent
PRIMARY_MODEL = "gemini-3.5-flash-lite"
OPTIONAL_MODELS = (
    "gemma-4-26b-a4b-it",
    "gemma-4-31b-it",
    "gemini-3.1-flash-lite",
)
MAX_API_REQUESTS = 20
MAX_TOOL_ROUNDS = 2
MAX_TRANSIENT_RETRIES = 2
RETRY_BACKOFF_SECONDS = 0.5
REQUEST_TIMEOUT_SECONDS = 45
OUTPUT_TOKEN_LIMIT = 512
CHECKS = (
    "general_generation",
    "contextual_follow_up",
    "restaurant_mcp_function_call",
)


class RequestBudgetExceeded(RuntimeError):
    """Raised before any API request beyond the hard request cap."""


@dataclass
class RequestBudget:
    limit: int = MAX_API_REQUESTS
    used: int = 0

    def claim(self) -> None:
        if self.used >= self.limit:
            raise RequestBudgetExceeded
        self.used += 1


@dataclass
class CheckStats:
    model: str
    name: str
    optional: bool = False
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    usage_responses: int = 0
    started: float = field(default_factory=time.perf_counter)
    tool_events: list[dict[str, Any]] = field(default_factory=list)

    @property
    def latency_ms(self) -> int:
        return round((time.perf_counter() - self.started) * 1000)


def _value(obj: Any, name: str, default: Any = None) -> Any:
    return obj.get(name, default) if isinstance(obj, dict) else getattr(obj, name, default)


def _text_step(kind: str, text: str) -> dict[str, Any]:
    return {
        "type": kind,
        "content": [{"type": "text", "text": text}],
    }


def _step_dict(step: Any) -> dict[str, Any]:
    if isinstance(step, dict):
        return step
    return step.model_dump(exclude_none=True)


def _step_type(step: Any) -> str:
    value = _value(step, "type", "")
    return getattr(value, "value", value)


def _calls(response: Any) -> list[Any]:
    return [
        step
        for step in (_value(response, "steps", []) or [])
        if _step_type(step) == "function_call"
    ]


def _text(response: Any) -> str:
    result = _value(response, "output_text", "")
    return result.strip() if isinstance(result, str) else ""


def _api_code(error: APIError) -> str:
    code = getattr(error, "code", None)
    return str(code) if code is not None else "unknown"


def _status_for_error(error: Exception, optional: bool) -> tuple[str, str]:
    category = type(error).__name__
    if isinstance(error, APIError):
        code = _api_code(error)
        if optional and code == "404":
            return "UNSUPPORTED", f"http_status={code} error_category={category}"
        return "FAILED", f"http_status={code} error_category={category}"
    if isinstance(error, RequestBudgetExceeded):
        return "FAILED", f"http_status=not-applicable error_category={category}"
    return "FAILED", f"http_status=not-applicable error_category={category}"


def _report(stats: CheckStats, status: str, detail: str = "") -> None:
    tools = ",".join(
        f"{item['tool']}:{item['status']}:{item['elapsed_ms']}ms"
        for item in stats.tool_events
    ) or "none"
    suffix = f" detail={detail}" if detail else ""
    print(
        f"{status} model={stats.model} check={stats.name} "
        f"latency_ms={stats.latency_ms} requests={stats.requests} "
        f"usage_responses={stats.usage_responses}/{stats.requests} "
        f"input_tokens={stats.input_tokens} output_tokens={stats.output_tokens} "
        f"tools={tools}{suffix}"
    )


async def _request(
    client: Any,
    budget: RequestBudget,
    stats: CheckStats,
    model: str,
    input_steps: list[dict[str, Any]],
    **options: Any,
) -> Any:
    for retry_number in range(MAX_TRANSIENT_RETRIES + 1):
        budget.claim()
        stats.requests += 1
        try:
            response = await asyncio.wait_for(
                asyncio.to_thread(
                    client.interactions.create,
                    model=model,
                    input=input_steps,
                    store=False,
                    automatic_continuation=False,
                    timeout=REQUEST_TIMEOUT_SECONDS,
                    generation_config={"max_output_tokens": OUTPUT_TOKEN_LIMIT},
                    **options,
                ),
                timeout=REQUEST_TIMEOUT_SECONDS + 2,
            )
            break
        except APIError as error:
            if (
                _api_code(error) not in {"500", "503"}
                or retry_number >= MAX_TRANSIENT_RETRIES
                or budget.used >= budget.limit
            ):
                raise
            await asyncio.sleep(RETRY_BACKOFF_SECONDS * (2 ** retry_number))
    usage = _value(response, "usage")
    if usage is not None:
        stats.usage_responses += 1
        stats.input_tokens += _value(usage, "total_input_tokens", 0) or 0
        stats.output_tokens += _value(usage, "total_output_tokens", 0) or 0
    return response


async def _general_check(
    client: Any,
    budget: RequestBudget,
    model: str,
    optional: bool = False,
) -> tuple[str, CheckStats]:
    stats = CheckStats(model, "general_generation", optional)
    try:
        response = await _request(
            client,
            budget,
            stats,
            model,
            [_text_step("user_input", "In one short sentence, explain what an MCP tool is.")],
            system_instruction=GENERAL_SYSTEM_INSTRUCTION,
        )
        if not _text(response):
            raise ValueError("empty model response")
        _report(stats, "PASSED")
        return "PASSED", stats
    # Keep independent manual checks running, while reporting only sanitized failure details.
    except Exception as error:  # noqa: BLE001
        status, detail = _status_for_error(error, optional)
        _report(stats, status, detail)
        return status, stats


async def _context_check(
    client: Any,
    budget: RequestBudget,
    model: str,
    optional: bool = False,
) -> str:
    stats = CheckStats(model, "contextual_follow_up")
    try:
        first_question = "Remember this exact word for my next question: cedar-orbit."
        first = await _request(
            client, budget, stats, model, [_text_step("user_input", first_question)],
            system_instruction=GENERAL_SYSTEM_INSTRUCTION,
        )
        first_answer = _text(first)
        if not first_answer:
            raise ValueError("empty initial response")
        follow_up = await _request(
            client,
            budget,
            stats,
            model,
            [
                _text_step("user_input", first_question),
                _text_step("model_output", first_answer),
                _text_step("user_input", "What exact word did I ask you to remember?"),
            ],
            system_instruction=GENERAL_SYSTEM_INSTRUCTION,
        )
        if "cedar-orbit" not in _text(follow_up).casefold():
            raise ValueError("follow-up did not use supplied conversation history")
        _report(stats, "PASSED")
        return "PASSED"
    except Exception as error:  # noqa: BLE001
        status, detail = _status_for_error(error, optional)
        _report(stats, status, detail)
        return status


async def _restaurant_tool_check(
    client: Any,
    budget: RequestBudget,
    model: str,
    optional: bool = False,
) -> str:
    stats = CheckStats(model, "restaurant_mcp_function_call", optional)
    traced: TracedMCPClient | None = None
    try:
        async with open_mcp_client() as mcp:
            traced = TracedMCPClient(mcp)
            tools = tool_declarations(await traced.list_tools())
            input_steps = [
                _text_step(
                    "user_input",
                    "Use the restaurant catalog tool to find Cinder & Coast, then summarize the result.",
                )
            ]
            executed = 0
            for round_number in range(MAX_TOOL_ROUNDS + 1):
                response = await _request(
                    client,
                    budget,
                    stats,
                    model,
                    input_steps,
                    system_instruction=DINING_SYSTEM_INSTRUCTION,
                    tools=tools,
                )
                calls = _calls(response)
                if not calls:
                    answer = _text(response)
                    if executed and "cinder & coast" in answer.casefold():
                        stats.tool_events.extend(traced.trace)
                        _report(stats, "PASSED")
                        return "PASSED"
                    stats.tool_events.extend(traced.trace)
                    if not executed and optional:
                        _report(stats, "UNSUPPORTED", "model did not emit a function call")
                        return "UNSUPPORTED"
                    if not executed:
                        _report(stats, "UNSUPPORTED", "no MCP function call was emitted")
                        return "UNSUPPORTED"
                    raise ValueError("final response did not summarize the restaurant result")
                if round_number == MAX_TOOL_ROUNDS:
                    raise ValueError("function-call round limit reached")

                input_steps.extend(
                    _step_dict(step) for step in (_value(response, "steps", []) or [])
                )
                results = []
                for call in calls:
                    name = _value(call, "name")
                    call_id = _value(call, "id")
                    arguments = _value(call, "arguments")
                    if not isinstance(call_id, str) or not call_id:
                        raise ValueError("function call omitted its call ID")
                    result = await traced.execute_model_call(name, arguments, call_id)
                    executed += 1
                    results.append({
                        "type": "function_result",
                        "name": name,
                        "call_id": call_id,
                        "result": result,
                    })
                input_steps.extend(results)
            raise ValueError("function-call round limit reached")
    except Exception as error:  # noqa: BLE001
        if traced is not None:
            stats.tool_events.extend(traced.trace)
        status, detail = _status_for_error(error, optional)
        _report(stats, status, detail)
        return status


def _selection(value: str) -> tuple[str, str]:
    model, separator, check = value.partition(":")
    models = {PRIMARY_MODEL, *OPTIONAL_MODELS}
    if not separator or model not in models or check not in CHECKS:
        raise argparse.ArgumentTypeError(
            "Use MODEL:CHECK with an enabled verifier model and one of: "
            + ", ".join(CHECKS)
        )
    return model, check


async def _run_suite(selections: list[tuple[str, str]]) -> int:
    budget = RequestBudget()
    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"],
        http_options=types.HttpOptions(
            timeout=REQUEST_TIMEOUT_SECONDS * 1000,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )
    outcomes: list[tuple[str, str, str]] = []
    try:
        for model, check in selections:
            optional = model != PRIMARY_MODEL
            if budget.used >= budget.limit:
                stats = CheckStats(model, check, optional)
                status, detail = _status_for_error(RequestBudgetExceeded(), optional)
                _report(stats, status, detail)
            elif check == "general_generation":
                status, _ = await _general_check(client, budget, model, optional)
            elif check == "contextual_follow_up":
                status = await _context_check(client, budget, model, optional)
            else:
                status = await _restaurant_tool_check(client, budget, model, optional)
            outcomes.append((model, check, status))
    finally:
        client.close()

    print(f"TOTAL api_requests={budget.used}/{budget.limit}")
    failed_primary = any(
        model == PRIMARY_MODEL and status != "PASSED"
        for model, _, status in outcomes
    )
    failed_optional = any(
        model != PRIMARY_MODEL and status == "FAILED"
        for model, _, status in outcomes
    )
    return 1 if failed_primary or failed_optional else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--confirm-free-tier-only",
        action="store_true",
        help="confirm billing is disabled and the project is eligible for free-tier-only use",
    )
    parser.add_argument(
        "--only",
        dest="selections",
        type=_selection,
        action="append",
        metavar="MODEL:CHECK",
        help="run only this model/check; repeat to select checks without rerunning successful stages",
    )
    args = parser.parse_args()
    if not args.confirm_free_tier_only:
        print("No requests sent. Verify billing is disabled, then pass --confirm-free-tier-only.")
        return 2

    if not os.environ.get("GEMINI_API_KEY", "").strip():
        local_key = dotenv_values(ROOT / ".env").get("GEMINI_API_KEY")
        if local_key:
            os.environ["GEMINI_API_KEY"] = local_key
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        print("GEMINI_API_KEY is not configured; no request sent.")
        return 2

    print(
        "Live verification is opt-in. No billing settings are changed; "
        "the script cannot inspect or enforce project billing state."
    )
    selections = args.selections or [
        (PRIMARY_MODEL, check) for check in CHECKS
    ]
    try:
        return asyncio.run(_run_suite(selections))
    except Exception as error:  # noqa: BLE001
        print(
            f"FAILED model=verification check=setup "
            f"http_status={_api_code(error) if isinstance(error, APIError) else 'not-applicable'} "
            f"error_category={type(error).__name__}"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
