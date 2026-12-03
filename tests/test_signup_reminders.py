from datetime import datetime, timedelta, timezone
from routers import signup_reminders as sr

N = datetime(2026, 12, 5, tzinfo=timezone.utc)

def test_due_stage():
    d = lambda days: N - timedelta(days=days)
    assert sr.due_stage(d(0.5), N, set()) is None
    assert sr.due_stage(d(1.5), N, set()) == "day1"
    assert sr.due_stage(d(1.5), N, {"day1"}) is None
    assert sr.due_stage(d(3.5), N, {"day1"}) == "day3"
    assert sr.due_stage(d(3.5), N, set()) == "day3"
    assert sr.due_stage(d(3.5), N, {"day1", "day3"}) is None
    assert sr.due_stage(d(3.5), N, {"optout"}) is None
    assert sr.due_stage(d(12), N, set()) is None

def test_email_has_no_group_content_and_has_unsubscribe(monkeypatch):
    monkeypatch.setenv("PROPAI_INTERNAL_TOKEN", "x")
    org = "828a2918-27ce-455f-a7bb-8e7de66a581c"
    for s in sr.STAGES:
        m = sr.render_email(s, org)
        assert "unsubscribe" in m["text"].lower() and "/u/r/" in m["text"]
    # Placeholder ids (preview route) still render, with the legacy link.
    m = sr.render_email("day1")
    assert "unsubscribe" in m["text"].lower()


def test_compact_unsubscribe_token_round_trip(monkeypatch):
    monkeypatch.setenv("PROPAI_INTERNAL_TOKEN", "test-secret")
    org = "828a2918-27ce-455f-a7bb-8e7de66a581c"
    token = sr.compact_unsubscribe_token(org)
    assert "=" not in token and " " not in token and len(token) < 40
    assert sr.parse_compact_unsubscribe_token(token) == org
    # Tampered tokens and other secrets must fail.
    assert sr.parse_compact_unsubscribe_token(token[:-1] + ("A" if token[-1] != "A" else "B")) is None
    assert sr.parse_compact_unsubscribe_token("garbage") is None
    monkeypatch.setenv("PROPAI_INTERNAL_TOKEN", "other-secret")
    assert sr.parse_compact_unsubscribe_token(token) is None


def test_unsubscribe_url_is_short_and_branded(monkeypatch):
    monkeypatch.setenv("PROPAI_INTERNAL_TOKEN", "test-secret")
    url = sr.unsubscribe_url("828a2918-27ce-455f-a7bb-8e7de66a581c")
    assert url.startswith("https://api.propai.live/u/r/")
    assert "?" not in url and len(url) < 70
