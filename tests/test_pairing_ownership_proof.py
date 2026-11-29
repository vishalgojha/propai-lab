import pairing_ownership_proof as pop
from pairing_ownership_proof import OwnershipProofs


class Clock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t


def issue(p, **kw):
    a = dict(card_id=1, org_id="o", user_id="u", phone="+91 9000000000"); a.update(kw)
    return p.issue(**a)


def test_happy_path_single_use():
    p = OwnershipProofs(Clock()); t = issue(p)
    assert t.startswith("PROPAI-") and len(t) == 15
    assert p.observe_inbound(sender="919000000000", text=f"hi {t} thanks")
    assert p.consume(card_id=1, phone="919000000000") is True
    assert p.consume(card_id=1, phone="919000000000") is False


def test_wrong_sender_proves_nothing_and_token_survives():
    p = OwnershipProofs(Clock()); t = issue(p)
    assert not p.observe_inbound(sender="918779250260", text=t)
    assert p.consume(card_id=1, phone="919000000000") is False
    assert p.observe_inbound(sender="919000000000", text=t)


def test_token_expires():
    c = Clock(); p = OwnershipProofs(c); t = issue(p)
    c.t += pop.TOKEN_TTL_SECONDS + 1
    assert not p.observe_inbound(sender="919000000000", text=t)


def test_proof_expires():
    c = Clock(); p = OwnershipProofs(c); t = issue(p)
    p.observe_inbound(sender="919000000000", text=t)
    c.t += pop.PROOF_TTL_SECONDS + 1
    assert p.consume(card_id=1, phone="919000000000") is False


def test_proof_is_bound_to_card_and_number():
    p = OwnershipProofs(Clock()); t = issue(p)
    p.observe_inbound(sender="919000000000", text=t)
    assert p.consume(card_id=2, phone="919000000000") is False
    assert p.consume(card_id=1, phone="919000000000") is False
    assert p.consume(card_id=1, phone="919000000000") is True


def test_new_token_replaces_old_for_same_card():
    p = OwnershipProofs(Clock()); t1 = issue(p); t2 = issue(p)
    assert not p.observe_inbound(sender="919000000000", text=t1)
    assert p.observe_inbound(sender="919000000000", text=t2)


def test_unrelated_and_empty_text_ignored():
    p = OwnershipProofs(Clock()); issue(p)
    assert not p.observe_inbound(sender="919000000000", text="hello")
    assert not p.observe_inbound(sender="919000000000", text=None)
    assert not p.observe_inbound(sender="919000000000", text="PROPAI-AAAAAAAA")


def test_missing_details_refused():
    import pytest
    with pytest.raises(ValueError):
        issue(OwnershipProofs(Clock()), phone="")
