"""Domain errors and their JSON representation."""
import logging

from flask import Flask, jsonify
from werkzeug.exceptions import HTTPException

log = logging.getLogger(__name__)


class ApiError(Exception):
    status = 500
    code = "INTERNAL_ERROR"

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class ValidationError(ApiError):
    status, code = 400, "VALIDATION_ERROR"

    def __init__(self, details: dict):
        super().__init__("The request is invalid.", details)


class TenantLimitExceeded(ApiError):
    status, code = 400, "TENANT_LIMIT_EXCEEDED"


class Unauthenticated(ApiError):
    status, code = 401, "UNAUTHENTICATED"


class Forbidden(ApiError):
    status, code = 403, "FORBIDDEN"


class FlagNotFound(ApiError):
    status, code = 404, "FLAG_NOT_FOUND"

    def __init__(self):
        super().__init__("This flag does not exist.")


class EnvironmentNotFound(ApiError):
    status, code = 404, "ENVIRONMENT_NOT_FOUND"

    def __init__(self):
        super().__init__("This environment does not exist.")


class RegionNotFound(ApiError):
    status, code = 404, "REGION_NOT_FOUND"

    def __init__(self):
        super().__init__("This region does not exist.")


class FlagAlreadyExists(ApiError):
    status, code = 409, "FLAG_ALREADY_EXISTS"

    def __init__(self):
        super().__init__("A flag with this key already exists.")


class AlreadyExists(ApiError):
    status, code = 409, "ALREADY_EXISTS"

    def __init__(self, kind: str):
        super().__init__(f"This {kind} already exists.")


class SettingsChanged(ApiError):
    status, code = 409, "SETTINGS_CHANGED"

    def __init__(self):
        super().__init__("The environments or regions changed in the meantime. Try again.")


class VersionConflict(ApiError):
    status, code = 409, "VERSION_CONFLICT"

    def __init__(self, current_version: int, subject: str = "environment"):
        super().__init__(
            f"This {subject} was changed by someone else.",
            {"current_version": current_version},
        )


class FlagEnabledInProd(ApiError):
    status, code = 409, "FLAG_ENABLED_IN_PROD"

    def __init__(self):
        super().__init__("Turn this flag off in prod before deleting it.")


class StorageUnavailable(ApiError):
    status, code = 503, "STORAGE_UNAVAILABLE"

    def __init__(self):
        super().__init__("Storage is temporarily unavailable.")


_HTTP_CODES = {
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    413: "PAYLOAD_TOO_LARGE",
}


def error_response(status: int, code: str, message: str, details: dict | None = None):
    body = {"error": {"code": code, "message": message, "details": details or {}}}
    return jsonify(body), status


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(ApiError)
    def handle_api_error(error: ApiError):
        if error.status >= 500:
            log.error("request failed: %s", error.code, exc_info=error)
        return error_response(error.status, error.code, error.message, error.details)

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        status = error.code or 500
        if status < 400:  # redirects
            return error
        fallback = "VALIDATION_ERROR" if status < 500 else "INTERNAL_ERROR"
        return error_response(status, _HTTP_CODES.get(status, fallback), error.description or error.name)

    @app.errorhandler(Exception)
    def handle_unexpected(error: Exception):
        log.error("unhandled exception", exc_info=error)
        return error_response(500, "INTERNAL_ERROR", "Something went wrong.")
