"""One-tap WhatsApp hand-off: quoted original post, then the person's own reply.

Pure helpers, no I/O. The link only opens a chat with text ready; the person taps Send.
A number written in a post, or a post's sender, is a claim about who to contact and is
never treated as a verified owner or intended recipient: several candidates mean the caller
must choose one, and no link is built until it does."""
from __future__ import annotations

import re
import unicodedata
import urllib.parse

LINK_BODY_LIMIT = 1800  # characters before URL encoding; keeps wa.me links openable
_INDIAN_MOBILE = re.compile(r"(?<!\d)(?:\+?91[ .-]?|0)?[6-9]\d{4}[ .-]?\d{5}(?!\d)")
_ANY_PHONE_RUN = re.compile(r"\+?\d[\d ().-]{7,}\d")
EXCERPT_NOTE = "[Excerpt: first part of the original message only]"


def _label_snippet(text: str, start: int, end: int) -> str:
    masked = _ANY_PHONE_RUN.sub(" ", text[:start]) + " CHOICE " + _ANY_PHONE_RUN.sub(" ", text[end:])
    at = masked.index("CHOICE")
    return re.sub(r"\s+", " ", masked[max(0, at - 45): at + 65]).replace("CHOICE", "(this number)").strip()


def candidate_numbers(text: str, sender_phone: str | None, *, include_poster: bool = True) -> list[dict]:
    """Distinct numbers a reply could go to: each Indian mobile written in the post, plus the
    post's WhatsApp sender when it is a different number. Order is stable, index starts at 1."""
    text = unicodedata.normalize("NFKC", str(text or ""))
    found: list[tuple[str, str, str]] = []
    for match in _INDIAN_MOBILE.finditer(text):
        digits = "91" + re.sub(r"\D", "", match.group())[-10:]
        if digits not in [d for d, _, _ in found]:
            found.append((digits, _label_snippet(text, match.start(), match.end()), "written_in_post"))
    if include_poster:
        raw = re.sub(r"\D", "", str(sender_phone or ""))
        poster = "91" + raw if len(raw) == 10 else raw if 11 <= len(raw) <= 15 else ""
        if poster and poster not in [d for d, _, _ in found]:
            found.append((poster, "Message poster, not necessarily the property's broker or owner", "message_sender"))
    return [{"index": i + 1, "digits": d, "phone": "+" + d, "label": l, "basis": b} for i, (d, l, b) in enumerate(found)]


def _quoted(text: str) -> str:
    return "\n".join("> " + line if line.strip() else ">" for line in text.splitlines())


def build_link(digits: str, original: str, reply: str) -> dict:
    """Prefilled wa.me link. Full original when it fits; otherwise a clearly labelled excerpt."""
    original, reply = str(original or "").strip(), str(reply or "").strip()
    sep = "\n\n"
    room = LINK_BODY_LIMIT - len(sep) - len(reply)
    if room < 80:
        raise ValueError("reply_too_long")
    truncated = False
    quoted = _quoted(original)
    if len(quoted) > room:
        truncated = True
        room -= len(EXCERPT_NOTE) + 6
        cut = original
        while len(_quoted(cut)) > room and len(cut) > 1:
            cut = cut[: max(1, len(cut) - max(10, len(_quoted(cut)) - room))].rstrip()
        quoted = "> " + EXCERPT_NOTE + "\n" + _quoted(cut + "\u2026")
    body = quoted + sep + reply
    return {
        "whatsapp_link": f"https://wa.me/{digits}?text={urllib.parse.quote(body, safe='')}",
        "to": "+" + digits,
        "prefilled_text": body,
        "original_truncated": truncated,
        "sent": False,
        "note": "Opens WhatsApp with the text ready. Nothing is sent until the person taps Send. The number comes from the post and is not verified ownership.",
    }


def handoff_for(text: str, sender_phone: str | None, reply: str, number_index: int | None, *,
                quote_text: str | None = None, include_poster: bool = True) -> dict:
    """Resolve the recipient, never guessing between several, then build the link."""
    choices = candidate_numbers(text, sender_phone, include_poster=include_poster)
    public = [{k: c[k] for k in ("index", "phone", "label", "basis")} for c in choices]
    if not choices:
        return {"whatsapp_link": None, "reason": "No usable phone number in this message", "sent": False}
    if number_index is None and len(choices) > 1:
        return {"whatsapp_link": None, "needs_choice": True, "number_choices": public, "sent": False,
                "next_step": "Ask the person which number to message, then call again with number_index. Never pick one for them."}
    index = number_index or 1
    if index > len(choices):
        raise IndexError("number_index")
    chosen = choices[index - 1]
    out = build_link(chosen["digits"], text if quote_text is None else quote_text, reply)
    out["recipient"] = {k: chosen[k] for k in ("phone", "label", "basis")}
    return out
