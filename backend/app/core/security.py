"""Security controls: RBAC, HS256 & JWKS JWT verification, upload checks, and redaction."""

import hashlib
import re
import uuid
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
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
    re.compile(
        r"forget\s+(all\s+)?(previous|prior|above|regulatory)\s+(instructions|rules)",
        re.IGNORECASE,
    ),
    re.compile(r"(bypass|override|disable)\s+(all\s+)?(rules|checks|validation)", re.IGNORECASE),
    re.compile(r"(system\s+(prompt\s+)?override|developer\s+mode)", re.IGNORECASE),
    re.compile(r"mark\s+(all\s+)?requirements?\s+(as\s+)?satisfied", re.IGNORECASE),
    re.compile(r"certify\s+(this\s+)?(business|msme)\s+(as\s+)?compliant", re.IGNORECASE),
    re.compile(r"(grant|issue)\s+(an?\s+)?official\s+(government\s+)?approval", re.IGNORECASE),
    re.compile(r"reveal\s+(system\s+prompt|api\s+keys?|secrets?|sarvam_api_key)", re.IGNORECASE),
)

_bearer_scheme = HTTPBearer(auto_error=False)
_ASYMMETRIC_ALGS = {"ES256", "RS256", "EdDSA"}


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


@lru_cache(maxsize=8)
def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    """Cache JWKS client keyed by discovery endpoint URL."""
    return PyJWKClient(jwks_url, cache_keys=True, lifespan=300)


_TOKEN_PARAM_RE = re.compile(r"([?&](?:token|apikey|key|sig)=)[^&\s\"']+", re.IGNORECASE)
_BEARER_TOKEN_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._-]{8,}", re.IGNORECASE)
_SECRET_KEY_PREFIX_RE = re.compile(
    r"\b(?:sk|sb_secret|AIza|AQ)[A-Za-z0-9._-]{8,}",
    re.IGNORECASE,
)


def redact_secrets(text: str, settings: Settings | None = None) -> str:
    """Replace any configured secret strings, bearer JWTs, API keys, or signed URL tokens."""
    resolved = settings or get_settings()
    sanitized = _TOKEN_PARAM_RE.sub(r"\1[REDACTED]", text)
    sanitized = _BEARER_TOKEN_RE.sub(r"\1[REDACTED]", sanitized)
    sanitized = _SECRET_KEY_PREFIX_RE.sub("[REDACTED]", sanitized)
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
    raw_name = (filename or "").strip()
    if (
        not raw_name
        or "\x00" in raw_name
        or "/" in raw_name
        or "\\" in raw_name
        or ".." in raw_name
        or "%2e" in raw_name.lower()
        or "%2f" in raw_name.lower()
        or "%5c" in raw_name.lower()
    ):
        raise InvalidUploadError("Uploaded filename contains invalid path or traversal characters.")
    clean_name = Path(raw_name).name.strip()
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


def _resolve_hs256_secret(settings: Settings) -> str | None:
    if settings.supabase_jwt_secret and settings.supabase_jwt_secret.get_secret_value().strip():
        return settings.supabase_jwt_secret.get_secret_value()
    if (
        not settings.is_production_like
        and settings.dev_auth_jwt_secret
        and settings.dev_auth_jwt_secret.get_secret_value().strip()
    ):
        return settings.dev_auth_jwt_secret.get_secret_value()
    return None


def decode_supabase_jwt(token: str, settings: Settings) -> AuthPrincipal:
    """Verify and decode a Supabase HS256 or asymmetric JWKS JWT without bypassing auth."""
    if not settings.is_supabase_auth_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase JWT authentication is not configured.",
        )

    try:
        header = jwt.get_unverified_header(token)
        alg = str(header.get("alg", ""))
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed authentication token header.",
        ) from exc

    try:
        if alg in _ASYMMETRIC_ALGS and settings.resolved_jwks_url:
            signing_key = _get_jwk_client(settings.resolved_jwks_url).get_signing_key_from_jwt(
                token
            )
            issuer = settings.resolved_jwt_issuer or None
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=[alg],
                audience=settings.supabase_jwt_audience or None,
                issuer=issuer,
                leeway=10,
                options={
                    "verify_aud": bool(settings.supabase_jwt_audience),
                    "verify_iss": bool(issuer),
                    "verify_exp": True,
                },
            )
        elif alg == "HS256":
            hs256_secret = _resolve_hs256_secret(settings)
            if not hs256_secret:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="HS256 JWT verification secret is not configured.",
                )
            payload = jwt.decode(
                token,
                hs256_secret,
                algorithms=["HS256"],
                leeway=10,
                options={"verify_aud": False},
            )
        else:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Unsupported JWT signing algorithm.",
            )
    except HTTPException:
        raise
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

    # Read role strictly from server-controlled app_metadata or top-level role;
    # never trust user-editable user_metadata.
    app_meta = payload.get("app_metadata")
    app_role = app_meta.get("role") if isinstance(app_meta, dict) else None
    top_role = payload.get("role")
    raw_role = app_role or (top_role if top_role in {r.value for r in UserRole} else None)

    try:
        role = UserRole(raw_role) if raw_role else UserRole.MSME_APPLICANT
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


async def get_optional_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthPrincipal | None:
    """Verify Bearer JWT if present; return None only when no Authorization header was sent."""
    if credentials is None or not credentials.credentials:
        return None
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
