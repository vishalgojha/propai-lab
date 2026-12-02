import card_match as cm

CARD = {"id": 63, "building_name": "Sky Forest", "location": "", "tower": "A3", "bhk": "3", "quote": "3.50 lac per month",
        "notes": "Available for Rent 3BHK Duplex Sky Forest A3 1910 3.50 lac per month Lower Parel"}


def req(**k):
    base = {"source": "group_parsed", "id": 1, "bhks": {3}, "intent": "rent", "lo": 300000, "hi": 400000, "areas": ["Lower Parel"]}
    base.update(k)
    return base


def test_price_and_intent():
    assert cm.price_of(CARD) == 350000
    assert cm.intent_of(CARD["quote"] + " " + CARD["notes"]) == "rent"
    assert cm.price_of({"quote": "2.5 cr"}) == 25000000


def test_strict_possible_and_rejects():
    assert cm.compare(CARD, req())[0] == "strict"
    assert cm.compare({**CARD, "notes": "3BHK rent Sky Forest 3.5 lac per month"}, req())[0] == "possible"
    assert cm.compare(CARD, req(bhks={2})) is None
    assert cm.compare(CARD, req(intent="sale")) is None
    assert cm.compare(CARD, req(hi=300000)) is None
    assert cm.compare(CARD, req(lo=None, hi=None)) is None
