"""Controls for the shared pairing code (default OFF).

The shared code removes the per-request secret a random code gives. These
controls limit who can start a request and what else is pending for the same
number. They do NOT prove the person typing owns the number, and they cannot
see link requests made outside PropAI. Fail closed means the request is
refused with a retry message, never a silent random code.
"""
from __future__ import annotations

import os
import re
import time
from collections import deque

PENDING_TTL_SECONDS = 180
RATE_WINDOW_SECONDS = 600
MAX_PER_USER = 5
MAX_PER_NUMBER = 3


class FixedCodeRefused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def enabled() -> bool:
    return os.getenv("PROPAI_FIXED_PAIRING_CODE_API", "").strip() == "1"


def digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


class FixedCodeControls:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._pending: dict[str, tuple[str, float]] = {}
        self._by_user: dict[str, deque] = {}
        self._by_number: dict[str, deque] = {}

    def _hit(self, table: dict, key: str, limit: int, now: float) -> bool:
        q = table.setdefault(key, deque())
        while q and now - q[0] > RATE_WINDOW_SECONDS:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    def authorize(self, *, user_id, org_id, broker_id, phone, other_org_holders) -> None:
        """Raise FixedCodeRefused unless every control passes.

        other_org_holders: number of cards in OTHER organizations that hold this
        number, or None when that lookup failed (treated as a refusal).
        """
        num = digits(phone)
        if not (user_id and org_id and broker_id and num):
            raise FixedCodeRefused(400, "Missing details for this pairing request.")
        if other_org_holders is None:
            raise FixedCodeRefused(503, "Could not check this number right now. Try again in a minute.")
        if other_org_holders > 0:
            raise FixedCodeRefused(
                409, "This number is already linked in another PropAI workspace. Ask PropAI support to link it."
            )
        now = self._clock()
        holder = self._pending.get(num)
        if holder and now - holder[1] < PENDING_TTL_SECONDS and holder[0] != broker_id:
            raise FixedCodeRefused(409, "A pairing request for this number is already open. Try again in a few minutes.")
        if not self._hit(self._by_user, str(user_id), MAX_PER_USER, now):
            raise FixedCodeRefused(429, "Too many pairing requests. Try again in a few minutes.")
        if not self._hit(self._by_number, num, MAX_PER_NUMBER, now):
            raise FixedCodeRefused(429, "Too many pairing requests for this number. Try again in a few minutes.")
        self._pending[num] = (broker_id, now)

    def release(self, phone) -> None:
        self._pending.pop(digits(phone), None)


controls = FixedCodeControls()
