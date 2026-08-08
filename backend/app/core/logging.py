"""Structured logging.

Logs are JSON, one object per line, because the first thing anyone does
with production logs is search them. `grep` on prose works until the
moment you need "every 500 for tenant X in the last hour", and then it
does not work at all.

**Every line from one request carries the same `request_id`.** That is
the whole point: an error is rarely interesting on its own, and the
question is always what else happened while serving that request. The id
is held in a `ContextVar`, which is per-task rather than per-thread, so
concurrent requests cannot read each other's — a plain global would
interleave them into nonsense under load.

The id is also returned in the `X-Request-Id` response header, so a user
reporting "it failed" can hand over the one string that finds it.
"""

import datetime
import json
import logging
import sys
import uuid
from contextvars import ContextVar

# Set per request by the middleware. Empty outside a request — startup
# logs are real logs and should not be dropped for lacking an id.
request_id_var: ContextVar[str] = ContextVar("request_id", default="")
tenant_id_var: ContextVar[str] = ContextVar("tenant_id", default="")

# Attributes LogRecord always carries. Anything else was passed by the
# caller via `extra=` and belongs in the output.
_RESERVED = frozenset(
    logging.LogRecord("", 0, "", 0, "", None, None).__dict__
) | {"message", "asctime", "taskName"}


def new_request_id() -> str:
    return uuid.uuid4().hex[:16]


class JsonFormatter(logging.Formatter):
    """Render a log record as a single JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.datetime.fromtimestamp(
                record.created, datetime.timezone.utc
            ).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }

        request_id = request_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        tenant_id = tenant_id_var.get()
        if tenant_id:
            payload["tenant_id"] = tenant_id

        for key, value in record.__dict__.items():
            if key not in _RESERVED:
                payload[key] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        # default=str so an unexpected type in `extra=` degrades to its
        # repr rather than throwing inside the logger, which would lose
        # the very line being written to explain a failure.
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    """Point the root logger at stdout with the JSON formatter.

    stdout rather than a file: a container's logs belong to whatever is
    collecting them, and a process writing its own files is one more
    thing to rotate and one more way to fill a disk.
    """
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())

    # uvicorn ships its own handlers and would otherwise print a second,
    # unstructured copy of every access line.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True

    # The access log is replaced by this project's own request middleware,
    # which knows the tenant and the request id. Leaving both on would
    # double every line.
    logging.getLogger("uvicorn.access").disabled = True

    # httpx logs every outbound call at INFO. That is one line per
    # request for the test client and for anything calling out, which
    # buries this application's own lines in traffic it did not generate.
    logging.getLogger("httpx").setLevel(logging.WARNING)
