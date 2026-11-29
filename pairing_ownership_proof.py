"""Number-ownership proof for the shared pairing code (default OFF).

Flow: the signed-in member asks for a proof for (card, number). PropAI returns
a one-time token. The number's owner sends that token to PropAI's WhatsApp
Business number. WhatsApp authenticates the sender number on the inbound Cloud
API message, so a matching message proves control of that number. A proof is
good for one pairing request on that card within 10 minutes.

State is in memory: a restart loses open proofs and the member simply asks for
a new token. Never store message content; only a matching token is read.
"""
from __future__ import annotations

import hmac
import re
import secrets
import time

TOKEN_TTL_SECONDS = 600
PROOF_TTL_SECONDS = 600
TOKEN_RE = re.compile(r"\bPROPAI-([A-Z2-9]{8})\b")
_ALPHABET = "ABCDEFGHJKLMNPQRSTVWXYZ23456789"


def digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


class OwnershipProofs:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._open: dict[str, dict] = {}   # token -> request
        self._proven: dict[tuple, float] = {}  # (card, number) -> proven_at

    def issue(self, *, card_id, org_id, user_id, phone) -> str:
        num = digits(phone)
        if not (card_id and org_id and user_id and num):
            raise ValueError("missing details")
        now = self._clock()
        self._open = {t: r for t, r in self._open.items() if now - r["at"] <= TOKEN_TTL_SECONDS}
        # one open token per card
        self._open = {t: r for t, r in self._open.items() if r["card"] != card_id}
        token = "".join(secrets.choice(_ALPHABET) for _ in range(8))
        self._open[token] = {"card": card_id, "org": org_id, "user": user_id, "num": num, "at": now}
        return f"PROPAI-{token}"

    def observe_inbound(self, *, sender, text) -> bool:
        """Record a proof when `sender` (WhatsApp-authenticated number) sent a live token.
        Returns True only when a proof was recorded. Reads nothing else from the text."""
        m = TOKEN_RE.search(str(text or "").upper())
        if not m:
            return False
        now = self._clock()
        for token, req in list(self._open.items()):
            if hmac.compare_digest(token, m.group(1)):
                if now - req["at"] > TOKEN_TTL_SECONDS:
                    self._open.pop(token, None)
                    return False
                if digits(sender) != req["num"]:
                    return False  # token sent from a different number proves nothing
                self._open.pop(token, None)
                self._proven[(req["card"], req["num"])] = now
                return True
        return False

    def consume(self, *, card_id, phone) -> bool:
        key = (card_id, digits(phone))
        at = self._proven.pop(key, None)
        return at is not None and self._clock() - at <= PROOF_TTL_SECONDS


proofs = OwnershipProofs()
