"""JSON lines on stdout."""
import json
import logging
import sys
import time
import uuid

from flask import Flask, g, has_request_context, request

log = logging.getLogger(__name__)


class JsonFormatter(logging.Formatter):
    converter = time.gmtime

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "time": self.formatTime(record, "%Y-%m-%dT%H:%M:%SZ"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if has_request_context() and "request_id" in g:
            entry["request_id"] = g.request_id
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("app")
    root.handlers = [handler]
    root.propagate = False
    root.setLevel(level)


def register_request_logging(app: Flask) -> None:
    @app.before_request
    def start():
        g.request_id = uuid.uuid4().hex
        g.started = time.perf_counter()

    @app.after_request
    def finish(response):
        response.headers["X-Request-ID"] = g.request_id
        # Evaluations are too frequent to log each success: it cost more than the evaluation itself.
        quiet = request.blueprint == "evaluate" and response.status_code < 400
        log.log(logging.DEBUG if quiet else logging.INFO, "request", extra={"fields": {
            "method": request.method,
            "route": request.url_rule.rule if request.url_rule else None,
            "status": response.status_code,
            "duration_ms": round((time.perf_counter() - g.started) * 1000, 1),
        }})
        return response
