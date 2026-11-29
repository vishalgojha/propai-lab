import urllib.parse

import pytest

from whatsapp_handoff import EXCERPT_NOTE, build_link, candidate_numbers, handoff_for

POST = "Urgent requirement\nBar and restaurant\nBudget 15 lakh\nCall 93261 88289"


def body_of(out):
    return urllib.parse.unquote(out["whatsapp_link"].split("?text=", 1)[1])


def test_single_number_quotes_original_then_reply():
    out = handoff_for(POST, "919326188289", "Is this still active? I have a space.", None)
    assert out["whatsapp_link"].startswith("https://wa.me/919326188289?text=")
    assert body_of(out) == "> Urgent requirement\n> Bar and restaurant\n> Budget 15 lakh\n> Call 93261 88289\n\nIs this still active? I have a space."
    assert out["sent"] is False and out["original_truncated"] is False


def test_multiple_numbers_need_choice_and_no_link():
    out = handoff_for("Call 9326188289 or 9000000002", "919000000001", "Hi", None)
    assert out["needs_choice"] is True and out["whatsapp_link"] is None
    assert len(out["number_choices"]) == 3
    assert "digits" not in out["number_choices"][0]


def test_number_index_picks_offered_number_only():
    out = handoff_for("Call 9326188289 or 9000000002", None, "Hi", 2)
    assert out["to"] == "+919000000002"
    with pytest.raises(IndexError):
        handoff_for("Call 9326188289", None, "Hi", 2)


def test_no_number_gives_no_link():
    assert handoff_for("No contact here", None, "Hi", None)["whatsapp_link"] is None


def test_no_hardcoded_country_code_for_foreign_sender():
    assert candidate_numbers("x", "+14155550123")[0]["phone"] == "+14155550123"
    assert candidate_numbers("x 9000000002", None)[0]["phone"] == "+919000000002"


def test_long_original_is_labelled_excerpt_and_link_stays_short():
    long = "Need space\n" + "line of requirement details. " * 200 + "9326188289"
    out = build_link("919326188289", long, "Still active?")
    text = body_of(out)
    assert out["original_truncated"] is True
    assert text.startswith("> " + EXCERPT_NOTE)
    assert text.endswith("Still active?")
    assert len(text) <= 1800


def test_fits_means_full_original_not_labelled():
    out = build_link("919326188289", "Need 1000 sqft", "Active?")
    assert EXCERPT_NOTE not in body_of(out)


def test_reply_too_long_rejected():
    with pytest.raises(ValueError):
        build_link("919326188289", "x", "y" * 1790)


def test_market_contact_handoff_uses_only_disclosed_numbers_and_needs_choice():
    from fastapi import HTTPException
    from routers.broker_market import _whatsapp_handoff
    two = [{"phone": "+919326188289", "label": "a"}, {"phone": "+919000000002", "label": "b"}]
    out = _whatsapp_handoff(two, "Need space", "Still active?", None)
    assert out["needs_choice"] and out["whatsapp_link"] is None
    one = _whatsapp_handoff(two, "Need space", "Still active?", 2)
    assert one["to"] == "+919000000002" and one["sent"] is False
    with pytest.raises(HTTPException):
        _whatsapp_handoff(two, "x", "y", 3)
    assert _whatsapp_handoff([], "x", "y", None)["whatsapp_link"] is None
