"""Thread-safe, process-local provider request and token reservations."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime
from threading import Lock
from time import monotonic
from uuid import uuid4
from zoneinfo import ZoneInfo


class QuotaExceeded(RuntimeError):
    """Raised before a request would exceed a configured local safety limit."""


@dataclass(frozen=True)
class ModelQuota:
    requests_per_minute: int
    tokens_per_minute: int
    requests_per_day: int

    @property
    def safe_rpm(self) -> int:
        return max(1, int(self.requests_per_minute * 0.8))

    @property
    def safe_tpm(self) -> int:
        return max(1, int(self.tokens_per_minute * 0.9))

    @property
    def safe_rpd(self) -> int:
        return max(1, int(self.requests_per_day * 0.9))


DEFAULT_MODEL_QUOTAS = {
    # Dashboard limits use the existing 80% RPM and 90% TPM/RPD safety buffers.
    "gemini-3.5-flash-lite": ModelQuota(15, 250_000, 500),
    "gemini-3.1-flash-lite": ModelQuota(15, 250_000, 500),
}


class QuotaManager:
    def __init__(
        self,
        limits: dict[str, ModelQuota] | None = None,
        session_rpm: int = 10,
    ) -> None:
        self._limits = limits or DEFAULT_MODEL_QUOTAS
        self._session_rpm = session_rpm
        self._lock = Lock()
        self._minute: dict[str, deque[tuple[float, str, int]]] = defaultdict(deque)
        self._session_minute: dict[str, deque[float]] = defaultdict(deque)
        self._daily_requests: dict[tuple[str, str], int] = defaultdict(int)

    def reserve(self, model: str, estimated_tokens: int, session_id: str) -> str:
        limit = self._limits.get(model)
        if limit is None:
            raise QuotaExceeded("This model is not enabled for local quota tracking.")
        if not session_id:
            raise ValueError("A session identifier is required for quota tracking.")
        estimated_tokens = max(1, estimated_tokens)
        now = monotonic()
        cutoff = now - 60
        day = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
        reservation_id = uuid4().hex
        with self._lock:
            requests = self._minute[model]
            while requests and requests[0][0] <= cutoff:
                requests.popleft()
            used_tokens = sum(tokens for _, _, tokens in requests)
            for key in list(self._daily_requests):
                if key[1] != day:
                    del self._daily_requests[key]
            for other_session in list(self._session_minute):
                if other_session != session_id and not self._session_minute[other_session]:
                    del self._session_minute[other_session]
            session_requests = self._session_minute[session_id]
            while session_requests and session_requests[0] <= cutoff:
                session_requests.popleft()
            if len(requests) >= limit.safe_rpm:
                raise QuotaExceeded("The assistant is receiving requests too quickly. Please wait a minute.")
            if used_tokens + estimated_tokens > limit.safe_tpm:
                raise QuotaExceeded("The model's local token safety limit is reached. Please try later.")
            if self._daily_requests[(model, day)] >= limit.safe_rpd:
                raise QuotaExceeded("The model's local daily safety limit is reached.")
            if len(session_requests) >= self._session_rpm:
                raise QuotaExceeded("This conversation is sending requests too quickly. Please wait a minute.")
            requests.append((now, reservation_id, estimated_tokens))
            session_requests.append(now)
            self._daily_requests[(model, day)] += 1
        return reservation_id

    def record_usage(self, model: str, reservation_id: str, actual_tokens: int) -> None:
        """Replace a request's estimate when provider usage is available."""
        if actual_tokens < 0:
            return
        with self._lock:
            requests = self._minute.get(model)
            if requests:
                for index, (timestamp, current_id, _) in enumerate(requests):
                    if current_id == reservation_id:
                        requests[index] = (timestamp, current_id, actual_tokens)
                        break


quota_manager = QuotaManager()


def estimate_tokens(text: str) -> int:
    """Conservative text-only estimate; provider usage corrects it after a reply."""
    return max(1, (len(text) + 2) // 3)
