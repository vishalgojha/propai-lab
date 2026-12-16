"""Regression tests for external-agent permission disclosure and scope grants."""

from routers.external_agent import (
    TOOL_WRITE_SCOPES,
    WRITE_SCOPES,
    _new_key_scopes,
)
from routers.integrations_agent import _check_url


def test_read_only_connection_has_no_write_scopes():
    scopes = set(_new_key_scopes(False))
    assert not (scopes & WRITE_SCOPES)
    assert not (scopes & TOOL_WRITE_SCOPES)


def test_write_connection_grants_only_the_declared_write_bundle():
    scopes = set(_new_key_scopes(True))
    assert WRITE_SCOPES <= scopes
    assert TOOL_WRITE_SCOPES <= scopes


def test_instinct_browser_check_uses_public_reachability_url():
    url = _check_url("instinct")
    assert url.endswith("/api/external/v1/contract")
    assert not url.endswith("/api/external/v1/health")
