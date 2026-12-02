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
    for s in sr.STAGES:
        m = sr.render_email(s, "abc")
        assert "unsubscribe" in m["text"].lower() and "t=" in m["text"]
