"""Per-request logging, correlation and metrics.

One middleware does all three because they need the same two facts — how
long the request took and how it ended — and asking for them twice would
mean two clocks that disagree.

**Nothing here logs credentials or bodies.** No `Authorization` header,
no request body, no query string. A bearer token in a log file is a
valid credential sitting in whatever system ingested that log, readable
by everyone with access to it and outliving the token's own expiry in
backups. Request bodies carry passwords on the signup and login paths.
The route, method, status and duration answer the operational questions
without any of that.
"""

import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.logging import new_request_id, request_id_var, tenant_id_var
from app.core.metrics import metrics

logger = logging.getLogger("smartstock.request")

# Health checks and scrapes run constantly and say nothing. Left in the
# metrics (they are still requests) but kept out of the log, which would
# otherwise be almost entirely probe traffic.
_QUIET_PATHS = frozenset({"/health", "/health/live", "/metrics"})


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        # An id from upstream is reused so a trace survives a proxy or a
        # call from another service; otherwise a fresh one.
        incoming = request.headers.get("x-request-id", "").strip()
        request_id = incoming[:64] if incoming else new_request_id()
        token = request_id_var.set(request_id)
        tenant_token = tenant_id_var.set("")

        started = time.perf_counter()
        method = request.method
        try:
            response = await call_next(request)
        except Exception:
            elapsed = time.perf_counter() - started
            route = _route_of(request)
            metrics.observe_exception(method, route)
            metrics.observe_request(method, route, 500, elapsed)
            # exc_info so the traceback lands on the same line as the
            # request id that produced it.
            logger.exception(
                "request failed",
                extra={
                    "method": method,
                    "route": route,
                    "path": request.url.path,
                    "duration_ms": round(elapsed * 1000, 2),
                },
            )
            request_id_var.reset(token)
            tenant_id_var.reset(tenant_token)
            raise

        elapsed = time.perf_counter() - started
        route = _route_of(request)
        metrics.observe_request(method, route, response.status_code, elapsed)

        if request.url.path not in _QUIET_PATHS:
            # 5xx is the server's fault and deserves attention; 4xx is
            # usually the caller's and is only worth a warning.
            level = (
                logging.ERROR
                if response.status_code >= 500
                else logging.WARNING
                if response.status_code >= 400
                else logging.INFO
            )
            logger.log(
                level,
                "request",
                extra={
                    "method": method,
                    "route": route,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round(elapsed * 1000, 2),
                },
            )

        response.headers["X-Request-Id"] = request_id
        request_id_var.reset(token)
        tenant_id_var.reset(tenant_token)
        return response


def _route_of(request: Request) -> str:
    """The matched route template, not the requested path.

    `/machines/{machine_id}` rather than `/machines/9f3c...`, so one
    endpoint is one time series instead of one per id ever requested.
    Unmatched requests collapse to a single label for the same reason —
    a 404 scan would otherwise mint a series per probed URL.
    """
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if path else "unmatched"
