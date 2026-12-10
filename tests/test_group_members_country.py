"""Group member numbers carry no country; the jid does. Never infer a prefix."""
from routers.groups_market import _member_phone_international


def test_country_comes_from_phone_jid():
    assert _member_phone_international("7304718187", "917304718187@s.whatsapp.net") == "917304718187"


def test_lid_jid_never_supplies_a_country():
    # LID digits are a WhatsApp-internal id, not a country code.
    assert _member_phone_international("3160065214", "40833160065214@lid") == ""


def test_no_jid_means_unknown_country():
    assert _member_phone_international("7304718187", "") == ""


def test_already_international_passes_through():
    assert _member_phone_international("917304718187", "") == "917304718187"


def test_jid_country_must_match_the_stored_number():
    assert _member_phone_international("9876543210", "447000000000@s.whatsapp.net") == ""
