"""Deterministic workspace market scope for typed extraction.

Raw WhatsApp ingestion is intentionally broad. Typed extraction is not: it is
limited to the localities explicitly selected in workspace market preferences.

Locality selections are free text from a form, so the same patch of the city
arrives spelled many ways. Two shapes bit us in production on 2026-12-13: a
tenant that stored "khar and santacruz" as one entry (so no message could ever
match it), and tenants who selected Bandra without also selecting BKC (so a
"Ten BKC" post was rejected for a Bandra workspace).
"""

import re
import unicodedata

# People type several areas into one entry: "khar and santacruz", "Khar, Santacruz",
# "Bandra West / Khar West". Split on those connectors before matching. A normal
# two-word locality such as "Bandra West" has no connector and stays whole.
_ENTRY_SPLIT_RE = re.compile(r"\s*(?:[,;/&+]|\band\b|\bor\b|\bplus\b)\s*", re.IGNORECASE)

# A list pasted with no separators at all ("Bandra West Khar West Santacruz West
# Bandra East BKC") only appears as one long entry. Long entries are also split
# after a directional word, which is where those runs break. The length guard
# keeps ordinary multi-word localities ("Bandra Kurla Complex") intact.
_RUN_SPLIT_RE = re.compile(r"\b(?:west|east|central|complex)\b\s+", re.IGNORECASE)
_RUN_TOKEN_LIMIT = 3

# BKC is Bandra Kurla Complex, so those three spellings name the same patch of
# the city and any of them can appear in a post when a tenant selected any of
# them. The expansion is one-way on purpose: selecting BKC does not widen a
# tenant's market to all of Bandra.
_LOCALITY_EXPANSIONS = {
    "bandra": ("bandra", "bkc", "bandra kurla", "bandra kurla complex"),
    "bkc": ("bkc", "bandra kurla", "bandra kurla complex"),
    "bandra kurla": ("bkc", "bandra kurla", "bandra kurla complex"),
    "bandra kurla complex": ("bkc", "bandra kurla", "bandra kurla complex"),
}


def _fold(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _split_run(chunk: str) -> list[str]:
    """Split one long pasted run of area names after its directional words."""
    if len(chunk.split()) <= _RUN_TOKEN_LIMIT:
        return [chunk]
    pieces: list[str] = []
    start = 0
    for match in _RUN_SPLIT_RE.finditer(chunk):
        piece = _fold(chunk[start:match.end()])
        if piece:
            pieces.append(piece)
        start = match.end()
    tail = _fold(chunk[start:])
    if tail:
        pieces.append(tail)
    return pieces


def _entry_localities(value: object) -> list[str]:
    """Fold one stored entry into the localities it actually names."""
    out: list[str] = []
    raw = str(value or "")
    for chunk in _ENTRY_SPLIT_RE.split(raw):
        folded = _fold(chunk)
        if not folded:
            continue
        for piece in _split_run(folded):
            if piece and piece not in out:
                out.append(piece)
    return out


def configured_market_localities(preferences: dict | None) -> list[str]:
    """Return the explicit primary/nearby locality selection.

    An absent or empty selection fails closed: the message remains raw-only.
    """
    if not isinstance(preferences, dict):
        return []
    values: list[str] = []
    for key in ("primary_localities", "nearby_localities"):
        candidates = preferences.get(key) or []
        if isinstance(candidates, str):
            candidates = [candidates]
        for value in candidates:
            for locality in _entry_localities(value):
                if locality not in values:
                    values.append(locality)
    return values


def _match_candidates(locality: str) -> tuple[str, ...]:
    return _LOCALITY_EXPANSIONS.get(locality, (locality,))


def message_matches_market_scope(message: str, localities: list[str]) -> bool:
    """Match selected locality phrases in source text using token boundaries."""
    haystack = _fold(message)
    if not haystack or not localities:
        return False
    for locality in localities:
        for candidate in _match_candidates(locality):
            if re.search(rf"(?<!\w){re.escape(candidate)}(?!\w)", haystack):
                return True
    return False


def market_scope_skip_reason(message: str, preferences: dict | None) -> str | None:
    """Return a stable suppression reason, or ``None`` when extraction is allowed."""
    localities = configured_market_localities(preferences)
    if not localities:
        return "market_scope_unconfigured"
    if not message_matches_market_scope(message, localities):
        return "outside_market_scope"
    return None
