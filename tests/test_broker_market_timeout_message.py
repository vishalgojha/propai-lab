"""A market search timeout must tell the caller what actually changes the cost."""
from storage.base import STATEMENT_TIMEOUT, StorageError

from routers.broker_market import market_failure


def _body():
    error = market_failure(StorageError("Database query failed", code=STATEMENT_TIMEOUT))
    return error


def test_timeout_next_step_leads_with_criteria_not_the_window():
    error = _body()
    next_step = error.next_step
    assert "fewer criteria" in next_step
    # The criteria come before the window, because criteria are what dominate.
    assert next_step.index("fewer criteria") < next_step.index("1 to 2 day window")
    assert "7 days" not in next_step
    assert error.extra["suggested_days"] == 1
    assert error.retryable is True
    assert error.code == "search_timeout"
    assert error.status_code == 503


def test_timeout_message_still_says_it_is_not_an_empty_market():
    assert "not an empty market" in _body().next_step
