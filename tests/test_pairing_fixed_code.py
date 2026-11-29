import pytest
import pairing_fixed_code as pfc
from pairing_fixed_code import FixedCodeControls, FixedCodeRefused


class Clock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


def ok(c, **kw):
    args = dict(user_id="u1", org_id="o1", broker_id="b1", phone="+91 9000000000", other_org_holders=0)
    args.update(kw)
    c.authorize(**args)


def test_default_off(monkeypatch):
    monkeypatch.delenv("PROPAI_FIXED_PAIRING_CODE_API", raising=False)
    assert pfc.enabled() is False
    monkeypatch.setenv("PROPAI_FIXED_PAIRING_CODE_API", "1")
    assert pfc.enabled() is True


def test_allows_clean_request():
    ok(FixedCodeControls(Clock()))


@pytest.mark.parametrize("kw", [{"user_id": ""}, {"org_id": ""}, {"broker_id": ""}, {"phone": "abc"}])
def test_missing_inputs_refused(kw):
    with pytest.raises(FixedCodeRefused) as e:
        ok(FixedCodeControls(Clock()), **kw)
    assert e.value.status == 400


def test_lookup_failure_fails_closed():
    with pytest.raises(FixedCodeRefused) as e:
        ok(FixedCodeControls(Clock()), other_org_holders=None)
    assert e.value.status == 503


def test_number_in_other_org_refused():
    with pytest.raises(FixedCodeRefused) as e:
        ok(FixedCodeControls(Clock()), other_org_holders=1)
    assert e.value.status == 409


def test_second_workspace_same_number_refused_while_pending():
    clock = Clock(); c = FixedCodeControls(clock)
    ok(c, broker_id="b1", user_id="u1")
    with pytest.raises(FixedCodeRefused) as e:
        ok(c, broker_id="b2", user_id="u2", org_id="o2", phone="919000000000")
    assert e.value.status == 409
    clock.t += pfc.PENDING_TTL_SECONDS + 1
    ok(c, broker_id="b2", user_id="u2", org_id="o2", phone="919000000000")


def test_same_card_may_retry_same_number():
    c = FixedCodeControls(Clock())
    ok(c, broker_id="b1"); ok(c, broker_id="b1")


def test_release_clears_pending():
    c = FixedCodeControls(Clock())
    ok(c, broker_id="b1"); c.release("919000000000")
    ok(c, broker_id="b2", user_id="u2")


def test_per_user_rate_limit_and_window():
    clock = Clock(); c = FixedCodeControls(clock)
    for i in range(pfc.MAX_PER_USER):
        ok(c, phone=f"9198200000{i:02d}", broker_id="b1")
    with pytest.raises(FixedCodeRefused) as e:
        ok(c, phone="919820000099", broker_id="b1")
    assert e.value.status == 429
    clock.t += pfc.RATE_WINDOW_SECONDS + 1
    ok(c, phone="919820000099", broker_id="b1")


def test_per_number_rate_limit():
    c = FixedCodeControls(Clock())
    for i in range(pfc.MAX_PER_NUMBER):
        ok(c, user_id=f"u{i}", broker_id="b1")
    with pytest.raises(FixedCodeRefused) as e:
        ok(c, user_id="u9", broker_id="b1")
    assert e.value.status == 429
