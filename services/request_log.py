"""One access-log line per external API request, with the duration.

Uvicorn's access log records the method, path and status but not how long the
request took, so a slow endpoint and a fast one look identical in the log and a
503 has no timing next to it. This middleware adds one line per request on
``/api/external/`` only, keeping the rest of the app's log volume unchanged:

    [external] GET /api/external/v1/listings/search status=200 duration_ms=4772 request_id=req_...

The query string is deliberately left out: it carries broker search terms.
"""
from __future__ import annotations

import logging
import time

from starlette.types import ASGIApp, Message, Receive, Scope, Send

EXTERNAL_PREFIX = "/api/external/"
_logger = logging.getLogger("external_request")


class ExternalRequestLogMiddleware:
    """Log method, path, status and duration for external API requests."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http" or not str(scope.get("path", "")).startswith(EXTERNAL_PREFIX):
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status = 500
        request_id = ""

        async def send_with_status(message: Message) -> None:
            nonlocal status, request_id
            if message["type"] == "http.response.start":
                status = int(message.get("status") or 0)
                for name, value in message.get("headers") or []:
                    if name.lower() == b"x-request-id":
                        request_id = value.decode("latin-1")
                        break
            await send(message)

        try:
            await self.app(scope, receive, send_with_status)
        except Exception:
            # The exception handlers turn this into a 500; log the timing here
            # so a failed request still carries one, then let it propagate.
            self._log(scope, status or 500, started, request_id)
            raise
        else:
            self._log(scope, status, started, request_id)

    @staticmethod
    def _log(scope: Scope, status: int, started: float, request_id: str) -> None:
        duration_ms = int((time.perf_counter() - started) * 1000)
        suffix = f" request_id={request_id}" if request_id else ""
        _logger.info(
            "[external] %s %s status=%s duration_ms=%s%s",
            scope.get("method", "-"),
            scope.get("path", "-"),
            status,
            duration_ms,
            suffix,
        )
