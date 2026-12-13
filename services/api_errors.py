"""Typed, actionable errors for the external agent API (``/api/external/``).

A connected assistant has to tell four different situations apart from one HTTP
status alone: bad input, a permission it will never get, a limit it should wait
out, and a temporary failure it should retry. Before this module every one of
them arrived as ``{"detail": "..."}``, and an unhandled error arrived as a 500
carrying our own exception text and a traceback line.

Every error on an external path now carries, in addition to the existing
``detail`` key:

``code``                 stable machine code, documented at ``GET /errors``
``message``              the same plain sentence as ``detail``
``retryable``            whether retrying the same request can succeed
``next_step``            what the assistant should do next, in plain words
``retry_after_seconds``  how long to wait, when the server knows
``request_id``           the id in the ``X-Request-Id`` response header

Nothing internal (upstream URL, SQL, stack) reaches a client. The upstream
detail stays in our server log, keyed by the same request id.
"""
from __future__ import annotations

import contextvars
import json
import uuid
from typing import Any

from fastapi import HTTPException
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

EXTERNAL_PREFIX = "/api/external/"

_REQUEST_ID: contextvars.ContextVar[str] = contextvars.ContextVar("propai_request_id", default="")


def is_external(path: str) -> bool:
    return str(path or "").startswith(EXTERNAL_PREFIX)


def new_request_id() -> str:
    return "req_" + uuid.uuid4().hex[:16]


def set_request_id(value: str) -> None:
    _REQUEST_ID.set(value)


def request_id() -> str:
    return _REQUEST_ID.get()


#: Codes an assistant can branch on without reading prose. ``GET /errors``
#: serves this table so a client can discover it instead of hard-coding.
ERROR_CATALOGUE: list[dict[str, Any]] = [
    {
        "code": "invalid_token",
        "status": 401,
        "meaning": "The API key is missing, malformed, revoked or unknown.",
        "retryable": False,
        "next_step": "Stop and ask the workspace owner to reconnect the assistant. Do not retry with the same key.",
    },
    {
        "code": "token_expired",
        "status": 401,
        "meaning": "The API key existed but has passed its expiry.",
        "retryable": False,
        "next_step": "Stop and ask the workspace owner to reconnect the assistant; a new key is needed.",
    },
    {
        "code": "missing_scope",
        "status": 403,
        "meaning": "The key is valid but was not granted this operation's scope.",
        "retryable": False,
        "next_step": "Report the missing scope to the workspace owner. Never retry with a broader key or another endpoint.",
    },
    {
        "code": "not_a_member",
        "status": 403,
        "meaning": "The key's owner is no longer a member of this workspace.",
        "retryable": False,
        "next_step": "Stop and ask the workspace owner to reconnect the assistant.",
    },
    {
        "code": "write_refused",
        "status": 403,
        "meaning": "The deterministic exit check refused an assistant write: it named another workspace, cited another workspace's source record, targeted another entity, carried a publish/send/delete/merge/permission field, or held a role marker copied out of a message.",
        "retryable": False,
        "next_step": "Save nothing. Tell the broker what was refused. Write the record again in your own words, inside your own workspace, without the privileged field.",
    },
    {
        "code": "not_found",
        "status": 404,
        "meaning": "The referenced record does not exist in this workspace, or the reference is invalid.",
        "retryable": False,
        "next_step": "Do not retry the same reference. Re-run the search that produced it, or ask the broker.",
    },
    {
        "code": "conflict",
        "status": 409,
        "meaning": "The write conflicts with current state, or explicit broker confirmation is missing.",
        "retryable": False,
        "next_step": "Re-read the record, confirm with the broker, then retry once with the current state.",
    },
    {
        "code": "invalid_request",
        "status": 422,
        "meaning": "A parameter is invalid or missing.",
        "retryable": False,
        "next_step": "Correct the named parameter once. Do not invent fields or widen the request to get past it.",
    },
    {
        "code": "invalid_date",
        "status": 422,
        "meaning": "since or until is not a valid ISO date.",
        "retryable": False,
        "next_step": "Send an ISO date such as 2026-12-01, or omit the parameter to use the default window.",
    },
    {
        "code": "search_window_too_wide",
        "status": 422,
        "meaning": "The requested window is wider than the 90-day maximum.",
        "retryable": False,
        "next_step": "Split the period into windows of 90 days or less and run the same term in each.",
    },
    {
        "code": "cursor_invalid",
        "status": 400,
        "meaning": "The paging cursor was not produced by this endpoint or is malformed.",
        "retryable": False,
        "next_step": "Drop the cursor and repeat the same query from offset 0.",
    },
    {
        "code": "cursor_conflict",
        "status": 422,
        "meaning": "A cursor and a non-zero offset were sent together.",
        "retryable": False,
        "next_step": "Send either cursor or offset, not both. Keep offset at 0 when you page with a cursor.",
    },
    {
        "code": "rate_limited",
        "status": 429,
        "meaning": "This key has used its request budget for the current window.",
        "retryable": True,
        "next_step": "Wait retry_after_seconds, then resume the same request from the same cursor. Never retry in a loop.",
    },
    {
        "code": "search_timeout",
        "status": 503,
        "meaning": "The search ran past its time limit and returned nothing. The window or the term was too broad.",
        "retryable": True,
        "next_step": "Retry the SAME term with a shorter window (7 days or less) or a narrower q. A timeout is not an empty result: never record zero rows for it.",
    },
    {
        "code": "upstream_unavailable",
        "status": 503,
        "meaning": "PropAI's own message store did not answer. This is temporary.",
        "retryable": True,
        "next_step": "Wait a few seconds and retry the same request. Never present this as an empty result.",
    },
    {
        "code": "search_failed",
        "status": 503,
        "meaning": "The search could not complete for a reason that is not the caller's input.",
        "retryable": True,
        "next_step": "Retry once. If it fails again, report the failure and this request_id to the broker instead of reporting no matches.",
    },
    {
        "code": "market_not_enabled",
        "status": 503,
        "meaning": "Property cross-search is not enabled for this key or this deployment.",
        "retryable": False,
        "next_step": "Do not retry and do not work around it with private endpoints. Tell the broker it is switched off for their account.",
    },
    {
        "code": "internal_error",
        "status": 500,
        "meaning": "PropAI hit an unexpected error on this request.",
        "retryable": True,
        "next_step": "Retry once. If it repeats, report the failure and this request_id to the broker.",
    },
]

_CATALOGUE_BY_CODE = {item["code"]: item for item in ERROR_CATALOGUE}

DEFAULT_CODES = {
    400: "invalid_request",
    401: "invalid_token",
    403: "missing_scope",
    404: "not_found",
    409: "conflict",
    422: "invalid_request",
    429: "rate_limited",
    500: "internal_error",
    502: "upstream_unavailable",
    503: "upstream_unavailable",
    504: "upstream_unavailable",
}


def default_next_step(code: str) -> str:
    return str((_CATALOGUE_BY_CODE.get(code) or {}).get("next_step") or "")


def default_retryable(status_code: int, code: str) -> bool:
    known = _CATALOGUE_BY_CODE.get(code)
    if known is not None:
        return bool(known["retryable"])
    return int(status_code) in {429, 500, 502, 503, 504}


class ApiError(HTTPException):
    """An HTTPException that also says what the caller should do about it."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool | None = None,
        next_step: str = "",
        retry_after_seconds: int = 0,
        headers: dict[str, str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(status_code=status_code, detail=message, headers=headers)
        self.code = code
        self.message = message
        self.retryable = default_retryable(status_code, code) if retryable is None else bool(retryable)
        self.next_step = next_step or default_next_step(code)
        self.retry_after_seconds = int(retry_after_seconds or 0)
        self.extra = dict(extra or {})


def error_body(
    code: str,
    message: str,
    *,
    retryable: bool | None = None,
    next_step: str = "",
    retry_after_seconds: int = 0,
    extra: dict[str, Any] | None = None,
    detail: Any = None,
) -> dict[str, Any]:
    """The external error envelope. Existing keys stay as they are."""
    status_default = int((_CATALOGUE_BY_CODE.get(code) or {}).get("status") or 500)
    body: dict[str, Any] = {
        "detail": message if detail is None else detail,
        "code": code,
        "message": message,
        "retryable": default_retryable(status_default, code) if retryable is None else bool(retryable),
        "next_step": next_step or default_next_step(code),
        "retry_after_seconds": int(retry_after_seconds or 0),
        "request_id": request_id(),
    }
    if extra:
        body.update(extra)
    return body


def _response_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = dict(extra or {})
    rid = request_id()
    if rid:
        headers["X-Request-Id"] = rid
    return headers


def _error_response(
    status_code: int,
    code: str,
    body: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    outgoing = _response_headers(headers)
    outgoing["X-PropAI-Error-Code"] = code
    return JSONResponse(body, status_code=status_code, headers=outgoing)


async def external_http_exception_handler(request: Request, exc: StarletteHTTPException) -> Response:
    """Give every external error a code, a retry flag and a next step."""
    if not is_external(request.url.path):
        return await http_exception_handler(request, exc)

    if isinstance(exc, ApiError):
        body = error_body(
            exc.code,
            exc.message,
            retryable=exc.retryable,
            next_step=exc.next_step,
            retry_after_seconds=exc.retry_after_seconds,
            extra=exc.extra,
        )
        return _error_response(exc.status_code, exc.code, body, dict(exc.headers or {}))

    code = DEFAULT_CODES.get(int(exc.status_code), "request_failed")
    retry_after = 0
    headers = dict(exc.headers or {})
    if headers.get("Retry-After"):
        try:
            retry_after = int(str(headers["Retry-After"]).strip())
        except (TypeError, ValueError):
            retry_after = 0
    body = error_body(
        code,
        str(exc.detail),
        retry_after_seconds=retry_after,
    )
    return _error_response(int(exc.status_code), code, body, headers)


async def external_validation_exception_handler(request: Request, exc: RequestValidationError) -> Response:
    """Keep the existing validation body and add the typed fields to it."""
    if not is_external(request.url.path):
        return await request_validation_exception_handler(request, exc)
    response = await request_validation_exception_handler(request, exc)
    try:
        payload = json.loads(response.body.decode("utf-8"))
    except Exception:  # pragma: no cover - defensive
        return response
    code = "invalid_request"
    payload.update(
        {
            "code": code,
            "message": "One or more parameters are invalid; see detail.",
            "retryable": False,
            "next_step": default_next_step(code),
            "retry_after_seconds": 0,
            "request_id": request_id(),
        }
    )
    return _error_response(422, code, payload, {})


def external_internal_error_response(exc: BaseException) -> JSONResponse:
    """A 500 that never carries our exception text or stack to a client."""
    code = "internal_error"
    body = error_body(
        code,
        "PropAI could not complete this request. Nothing was changed.",
        retryable=True,
    )
    return _error_response(500, code, body)


class RequestIdMiddleware:
    """Give every external request an id, visible in the body and the header.

    A failure an assistant reports back to us is only traceable if the caller
    can quote the same id our log carries.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not is_external(scope.get("path", "")):
            await self.app(scope, receive, send)
            return
        rid = request_id() or new_request_id()
        set_request_id(rid)

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if "x-request-id" not in headers:
                    headers["X-Request-Id"] = rid
            await send(message)

        await self.app(scope, receive, send_with_id)


def install(app) -> None:
    """Register the external error handlers and the request id on the app."""
    app.add_exception_handler(StarletteHTTPException, external_http_exception_handler)
    app.add_exception_handler(RequestValidationError, external_validation_exception_handler)
    app.add_middleware(RequestIdMiddleware)

