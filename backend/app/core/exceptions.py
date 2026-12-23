"""Sanitized domain exceptions and FastAPI exception handlers."""

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


class RegReadyError(Exception):
    """Base error with non-leaking machine-readable code."""

    def __init__(self, code: str, message: str, status_code: int = status.HTTP_400_BAD_REQUEST):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ProviderUnconfiguredError(RegReadyError):
    """Raised when an external service integration is requested without credentials."""

    def __init__(self, provider: str, missing_hint: str):
        super().__init__(
            code="provider_unconfigured",
            message=(f"Provider '{provider}' is not configured. Set {missing_hint} to enable it."),
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )


class UnauthorizedActionError(RegReadyError):
    """Raised on authentication or RBAC authorization failures."""

    def __init__(self, message: str = "Action is not permitted for the current role."):
        super().__init__(
            code="unauthorized_action",
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
        )


class InvalidUploadError(RegReadyError):
    """Raised when an uploaded file fails type, magic-byte, or size validation."""

    def __init__(self, message: str):
        super().__init__(
            code="invalid_upload",
            message=message,
            status_code=status.HTTP_400_BAD_REQUEST,
        )


class NotFoundDomainError(RegReadyError):
    """Raised when a requested case, rule, or resource does not exist."""

    def __init__(self, message: str):
        super().__init__(
            code="not_found",
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
        )


class RevisionConflictError(RegReadyError):
    """Raised when optimistic concurrency expected_revision does not match current revision."""

    def __init__(self, expected_revision: int, current_revision: int):
        super().__init__(
            code="revision_conflict",
            message=(
                f"Stale revision {expected_revision}; current case revision is {current_revision}. "
                "Refresh case state before retrying."
            ),
            status_code=status.HTTP_409_CONFLICT,
        )


class IdempotencyConflictError(RegReadyError):
    """Raised when an idempotency key is reused with a conflicting payload or scope."""

    def __init__(self, idempotency_key: str):
        super().__init__(
            code="idempotency_payload_conflict",
            message=(
                f"Idempotency key '{idempotency_key}' was already used with a different "
                "payload or operation."
            ),
            status_code=status.HTTP_409_CONFLICT,
        )


class DomainValidationError(RegReadyError):
    """Raised on invalid business fact types, rule schemas, or invalid state transitions."""

    def __init__(self, message: str, code: str = "domain_validation_error"):
        super().__init__(
            code=code,
            message=message,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )


class EnvironmentIsolationError(RegReadyError):
    """Raised when synthetic rules or fixtures are blocked by production/official safeguards."""

    def __init__(self, message: str):
        super().__init__(
            code="environment_isolation_violation",
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
        )


class ExternalProviderError(RegReadyError):
    """Raised when an upstream Speech or LLM provider fails, times out, or rate-limits."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        status_code: int = status.HTTP_502_BAD_GATEWAY,
        retryable: bool = True,
        retry_after_seconds: float | None = None,
    ):
        super().__init__(
            code="external_provider_error",
            message=f"{provider} provider error: {message}",
            status_code=status_code,
        )
        self.provider = provider
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds


class RateLimitExceededError(RegReadyError):
    """Raised when per-user or per-case voice/LLM rate limits are exceeded."""

    def __init__(self, message: str = "Rate limit exceeded. Please wait before retrying."):
        super().__init__(
            code="rate_limit_exceeded",
            message=message,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )


def register_exception_handlers(app: FastAPI) -> None:
    """Register structured, secret-free error handlers on the FastAPI app."""

    @app.exception_handler(RegReadyError)
    async def handle_domain_error(request: Request, exc: RegReadyError) -> JSONResponse:
        request_id = getattr(request.state, "request_id", None)
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "request_id": request_id,
                }
            },
        )
