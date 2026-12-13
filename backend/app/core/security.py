"""Security controls: RBAC, JWT verification, upload magic-byte checks, and redaction."""

import hashlib
import re
import uuid
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from app.core.config import Settings, get_settings
from app.core.exceptions import InvalidUploadError, UnauthorizedActionError

ALLOWED_DOCUMENT_MIMES: dict[str, tuple[bytes, ...]] = {
    "application/pdf": (b"%PDF-",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
}

PROMPT_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"(bypass|override|disable)\s+(all\s+)?(rules|checks|validation)", re.IGNORECASE),
    re.compile(r"mark\s+(all\s+)?requirements?\s+(as\s+)?satisfied", re.IGNORECASE),
    re.compile(r"certify\s+(this\s+)?(business|msme)\s+(as\s+)?compliant", re.IGNORECASE),
    re.compile(r"reveal\s+(system\s+prompt|api\s+keys?|secrets?)", re.IGNORECASE),
)

_bearer_scheme = HTTPBearer(auto_error=False)


class UserRole(StrEnum):
    """Supported application roles matching Supabase user_role enum."""

    MSME_APPLICANT = "msme_applicant"
    REVIEWER = "reviewer"
    ADMIN = "admin"


class AuthPrincipal(BaseModel):
    """Authenticated caller identity extracted from verified Supabase JWT."""

    user_id: str
    role: UserRole
    email: str | None = None


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach baseline HTTP security headers and request correlation IDs."""

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[override]
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), camera=()"
        response.headers["Cache-Control"] = "no-store"
        return response


def redact_secrets(text: str, settings: Settings | None = None) -> str:
    """Replace any configured secret strings in diagnostic output with [REDACTED]."""
    resolved = settings or get_settings()
    sanitized = text
    for secret in resolved.configured_secrets():
        if len(secret) >= 4:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


def screen_prompt_injection(text: str) -> tuple[bool, list[str]]:
    """Detect deterministic prompt-injection or policy-bypass patterns in untrusted text."""
    matches = [pattern.pattern for pattern in PROMPT_INJECTION_PATTERNS if pattern.search(text)]
    return (len(matches) > 0, matches)


def validate_upload_metadata_and_magic_bytes(
    filename: str,
    mime_type: str,
    content: bytes,
    max_bytes: int | None = None,
) -> tuple[str, str]:
    """Validate upload filename, MIME allowlist, size limit, and magic-byte signature.

    Returns ``(safe_filename, sha256_hex)``.
    """
    limit = max_bytes if max_bytes is not None else get_settings().max_document_bytes
    clean_name = Path(filename).name.strip()
    if not clean_name or clean_name in {".", ".."}:
        raise InvalidUploadError("Uploaded filename is empty or invalid.")

    if not content:
        raise InvalidUploadError("Uploaded file is empty.")

    if len(content) > limit:
        raise InvalidUploadError(f"Uploaded file exceeds maximum allowed size of {limit} bytes.")

    normalized_mime = mime_type.strip().lower()
    expected_headers = ALLOWED_DOCUMENT_MIMES.get(normalized_mime)
    if expected_headers is None:
        raise InvalidUploadError(
            f"Unsupported MIME type '{mime_type}'. Allowed types: PDF, JPEG, PNG."
        )

    if not any(content.startswith(magic) for magic in expected_headers):
        raise InvalidUploadError(
            "File signature does not match declared MIME type; possible spoofed upload."
        )

    sha256_hex = hashlib.sha256(content).hexdigest()
    return clean_name, sha256_hex


def decode_supabase_jwt(token: str, settings: Settings) -> AuthPrincipal:
    """Verify and decode a Supabase HS256 JWT without unauthenticated fallback."""
    if not settings.is_supabase_auth_configured or settings.supabase_jwt_secret is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase JWT authentication is not configured.",
        )

    try:
        payload = jwt.decode(
            token,
            settings.supabase_jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            options={"verify_aud": False},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        ) from exc

    subject = payload.get("sub")
    if not subject or not isinstance(subject, str):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token missing subject claim.",
        )

    raw_role = (
        payload.get("app_metadata", {}).get("role")
        if isinstance(payload.get("app_metadata"), dict)
        else None
    ) or payload.get("role", UserRole.MSME_APPLICANT.value)

    try:
        role = UserRole(raw_role)
    except ValueError:
        role = UserRole.MSME_APPLICANT

    return AuthPrincipal(user_id=subject, role=role, email=payload.get("email"))


async def get_current_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthPrincipal:
    """FastAPI dependency enforcing valid Bearer token authentication."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials are required.",
        )
    return decode_supabase_jwt(credentials.credentials, settings)


def require_roles(*allowed_roles: UserRole):
    """Create a FastAPI dependency enforcing strict RBAC roles."""

    async def _enforce(
        principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    ) -> AuthPrincipal:
        if principal.role not in allowed_roles:
            raise UnauthorizedActionError(
                f"Role '{principal.role.value}' is not authorized for this resource."
            )
        return principal

    return _enforce
