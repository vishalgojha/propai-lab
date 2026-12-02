"""Strict automatic matching of a broker's own inventory cards against requirements.

Runs only inside one workspace: the broker's cards against (a) requirements parsed
from that workspace's own groups and (b) the broker's saved CRM requirements.
Nothing is sent to anyone. Results are stored for the broker's own assistant to
show them. Strict means: same BHK, same rent/sale, price inside the requirement's
budget, and the requirement's building or area named on the card. If everything
fits except that the card does not name the area, the match is kept as "possible".
"""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Optional

log = logging.getLogger(__name__)

_RENT = re.compile(r"\b(rent|rental|lease|leave and license|l&l|per month|/\s*month|p\.?m\.?|monthly)\b", re.I)
_SALE = re.compile(r"\b(sale|sell|selling|resale|buy|purchase|outright|ownership)\b", re.I)
_PRICE = re.compile(r"(?:₹|rs\.?|inr)?\s*(\d+(?:[.,]\d+)?)\s*(cr(?:ore)?s?|crs?|lacs?|lakhs?|l|k|thousand)?\b", re.I)
_BHK = re.compile(r"\b(\d)\s*(?:\+\s*\d\s*)?bhk\b", re.I)
_MULT = {"cr": 1e7, "crore": 1e7, "crores": 1e7, "crs": 1e7, "lac": 1e5, "lacs": 1e5, "lakh": 1e5, "lakhs": 1e5, "l": 1e5, "k": 1e3, "thousand": 1e3}


def _text(card: dict) -> str:
    return " ".join(str(card.get(k) or "") for k in ("building_name", "location", "tower", "notes")).lower()


def intent_of(text: str) -> Optional[str]:
    rent, sale = bool(_RENT.search(text)), bool(_SALE.search(text))
    if rent and not sale:
        return "rent"
    if sale and not rent:
        return "sale"
    return None


def price_of(card: dict) -> Optional[float]:
    for src in (str(card.get("quote") or ""), str(card.get("notes") or "")):
        for m in _PRICE.finditer(src):
            unit = (m.group(2) or "").lower()
            if not unit:
                continue
            try:
                return float(m.group(1).replace(",", "")) * _MULT.get(unit, 1)
            except (ValueError, KeyError):
                continue
        # plain rupee amount in the quote field, e.g. "350000"
        if src and src is card.get("quote"):
            digits = re.sub(r"[^\d]", "", src)
            if len(digits) >= 5:
                return float(digits)
    return None


def bhk_of(card: dict) -> Optional[int]:
    v = re.search(r"\d", str(card.get("bhk") or ""))
    if v:
        return int(v.group(0))
    m = _BHK.search(str(card.get("notes") or ""))
    return int(m.group(1)) if m else None


def _bhks(value: Any) -> set[int]:
    if isinstance(value, (list, tuple)):
        raw = " ".join(str(x) for x in value)
    else:
        raw = str(value or "")
    return {int(x) for x in re.findall(r"\d", raw)}


def _fmt(n: float) -> str:
    return f"{n / 1e7:.2f} Cr" if n >= 1e7 else f"{n / 1e5:.2f} L" if n >= 1e5 else f"{n:,.0f}"


def compare(card: dict, req: dict) -> Optional[tuple[str, str]]:
    """Return (tier, reason) or None. req: bhks:set, intent:str|None, lo, hi, areas:list[str]."""
    c_bhk, c_intent, c_price = bhk_of(card), intent_of(str(card.get("quote") or "") + " " + str(card.get("notes") or "")), price_of(card)
    if c_bhk is None or c_intent is None or c_price is None:
        return None
    if c_bhk not in req["bhks"] or req["intent"] != c_intent:
        return None
    lo, hi = req.get("lo"), req.get("hi")
    if lo is None and hi is None:
        return None
    if (lo is not None and c_price < lo) or (hi is not None and c_price > hi):
        return None
    areas = [a.lower() for a in req.get("areas") or [] if a]
    text = _text(card)
    hit = next((a for a in areas if a and a in text), None)
    budget = f"{_fmt(lo) if lo else '0'} to {_fmt(hi) if hi else 'open'}"
    base = f"{c_bhk} BHK, {c_intent}, {_fmt(c_price)} within budget {budget}"
    if hit:
        return "strict", f"{base}, area/building \"{hit}\" is on the card"
    return "possible", base + (", but the card does not name the area" if areas else ", requirement names no area")


def _group_reqs(client, tenant: str) -> list[dict]:
    rows = client.table("requirements_unified").select(
        "id,req_type,building_name,micro_market,bhk_options,budget_min,budget_max,status,created_at"
    ).eq("tenant_id", tenant).order("created_at", desc=True).limit(600).execute().data or []
    out = []
    for r in rows:
        t = str(r.get("req_type") or "")
        if not t.startswith("residential"):
            continue
        if str(r.get("status") or "").lower() in ("closed", "fulfilled", "expired", "inactive"):
            continue
        out.append({"source": "group_parsed", "id": r["id"], "bhks": _bhks(r.get("bhk_options")),
                    "intent": "rent" if t.endswith("rent") else "sale",
                    "lo": r.get("budget_min"), "hi": r.get("budget_max"),
                    "areas": [r.get("building_name"), r.get("micro_market")]})
    return out


def _crm_reqs(client, tenant: str) -> list[dict]:
    rows = client.table("client_requirements").select(
        "id,bhk,price_min,price_max,micro_market,notes").eq("tenant_id", tenant).order("id", desc=True).limit(300).execute().data or []
    out = []
    for r in rows:
        intent = intent_of(str(r.get("notes") or ""))
        out.append({"source": "crm", "id": r["id"], "bhks": _bhks(r.get("bhk")) or _bhks(_BHK.findall(str(r.get("notes") or ""))),
                    "intent": intent, "lo": r.get("price_min"), "hi": r.get("price_max"),
                    "areas": [r.get("micro_market")]})
    return out


_last_run: dict[str, float] = {}
_lock = threading.Lock()


def refresh(client, tenant: str, *, min_interval: float = 45.0) -> int:
    """Compare this workspace's cards with its requirements; store new matches. Returns new match count."""
    with _lock:
        now = time.monotonic()
        if now - _last_run.get(tenant, 0) < min_interval:
            return 0
        _last_run[tenant] = now
    cards = client.table("crm_inventory").select("*").eq("tenant_id", tenant).order("id", desc=True).limit(300).execute().data or []
    if not cards:
        return 0
    reqs = _group_reqs(client, tenant) + _crm_reqs(client, tenant)
    existing = client.table("card_requirement_matches").select("inventory_id,requirement_source,requirement_id").eq("tenant_id", tenant).limit(5000).execute().data or []
    seen = {(e["inventory_id"], e["requirement_source"], e["requirement_id"]) for e in existing}
    new_rows = []
    for card in cards:
        for req in reqs:
            if not req["bhks"] or not req["intent"]:
                continue
            res = compare(card, req)
            if not res:
                continue
            key = (card["id"], req["source"], req["id"])
            if key in seen:
                continue
            seen.add(key)
            new_rows.append({"tenant_id": tenant, "inventory_id": card["id"], "requirement_source": req["source"],
                             "requirement_id": req["id"], "tier": res[0], "reason": res[1][:400]})
    for i in range(0, len(new_rows), 100):
        client.table("card_requirement_matches").insert(new_rows[i:i + 100]).execute()
    return len(new_rows)


def refresh_safe(client, tenant: str, **kw) -> int:
    try:
        return refresh(client, tenant, **kw)
    except Exception:
        log.exception("card match refresh failed for tenant %s", tenant)
        return 0


def refresh_in_background(client, tenant: str) -> None:
    threading.Thread(target=refresh_safe, args=(client, tenant), kwargs={"min_interval": 0.0}, daemon=True).start()


def list_matches(client, tenant: str, *, status: str = "new", tier: str = "", limit: int = 20) -> list[dict]:
    q = client.table("card_requirement_matches").select("*").eq("tenant_id", tenant)
    if status:
        q = q.eq("status", status)
    if tier:
        q = q.eq("tier", tier)
    rows = q.order("id", desc=True).limit(max(1, min(limit, 50))).execute().data or []
    if not rows:
        return []
    ids = sorted({r["inventory_id"] for r in rows})
    cards = {c["id"]: c for c in (client.table("crm_inventory").select("id,building_name,location,bhk,quote,notes").eq("tenant_id", tenant).in_("id", ids).execute().data or [])}
    out = []
    for r in rows:
        c = cards.get(r["inventory_id"]) or {}
        out.append({"match_id": r["id"], "tier": r["tier"], "reason": r["reason"], "status": r["status"], "created_at": r.get("created_at"),
                    "card": {"id": r["inventory_id"], "title": c.get("building_name") or (c.get("notes") or "")[:80], "bhk": c.get("bhk"), "quote": c.get("quote")},
                    "requirement": {"source": r["requirement_source"], "id": r["requirement_id"]}})
    return out


def set_status(client, tenant: str, match_id: int, status: str) -> dict:
    if status not in ("seen", "dismissed", "new"):
        raise ValueError("status must be seen, dismissed or new")
    row = (client.table("card_requirement_matches").update({"status": status}).eq("id", match_id).eq("tenant_id", tenant).execute().data or [None])[0]
    if not row:
        raise LookupError("Match not found in your workspace")
    return row
