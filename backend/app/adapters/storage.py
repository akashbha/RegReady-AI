"""FastAPI-controlled private document storage adapters (Supabase Storage & dev memory)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

import httpx
from pydantic import BaseModel

from app.core.config import Settings
from app.core.exceptions import (
    EnvironmentIsolationError,
    ExternalProviderError,
    InvalidUploadError,
    ProviderUnconfiguredError,
)
from app.core.security import redact_secrets


def _canonical_uuid_segment(value: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"regready:{value}"))


def build_case_document_object_path(
    *,
    owner_user_id: str,
    case_id: str,
    document_id: str,
    safe_filename: str,
) -> str:
    """Construct an immutable server-controlled, case-scoped storage object key.

    Clients can never supply arbitrary paths; path separators and traversal tokens are
    rejected strictly before normalization.
    """
    raw = (safe_filename or "").strip()
    if (
        not raw
        or "\x00" in raw
        or "/" in raw
        or "\\" in raw
        or ".." in raw
        or "%2e" in raw.lower()
    ):
        raise InvalidUploadError("Document filename contains disallowed path characters.")

    basename = Path(raw).name.strip()
    sanitized = re.sub(r"[^A-Za-z0-9._-]", "_", basename).lstrip(".")
    if not sanitized:
        sanitized = "document.bin"
    sanitized = sanitized[:120]

    owner_seg = _canonical_uuid_segment(owner_user_id)
    case_seg = _canonical_uuid_segment(case_id)
    doc_seg = _canonical_uuid_segment(document_id)
    return f"{owner_seg}/{case_seg}/{doc_seg}/{sanitized}"


class SignedDownloadUrl(BaseModel):
    """Short-lived signed URL response (never logged with token)."""

    signed_url: str
    expires_in_seconds: int
    expires_at: datetime


class StoredObjectData(BaseModel):
    """Downloaded object payload streamed strictly via authorized FastAPI endpoint."""

    content: bytes
    content_type: str


class PrivateDocumentStorage(Protocol):
    """Interface isolating backend storage operations behind FastAPI authorization."""

    def upload_object(
        self,
        *,
        bucket: str,
        object_path: str,
        content: bytes,
        content_type: str,
    ) -> None:
        """Upload validated bytes into a private bucket without permitting overwrite."""
        ...

    def delete_object(self, *, bucket: str, object_path: str) -> None:
        """Delete an uploaded object strictly for compensating rollback cleanup."""
        ...

    def create_signed_download_url(
        self,
        *,
        bucket: str,
        object_path: str,
        expires_in_seconds: int = 30,
    ) -> SignedDownloadUrl:
        """Issue a short-lived signed URL for an already-authorized private object."""
        ...

    def download_object(self, *, bucket: str, object_path: str) -> StoredObjectData:
        """Fetch raw private bytes for authenticated FastAPI download proxy streaming."""
        ...


class SupabasePrivateStorageAdapter:
    """Server-side Supabase private bucket client using backend secret key strictly."""

    MIN_SIGNED_TTL = 5
    MAX_SIGNED_TTL = 60

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
    ):
        self._settings = settings
        self._transport = transport

    def _require_credentials(self) -> tuple[str, str]:
        base_url = self._settings.supabase_url.strip().rstrip("/")
        secret_key = ""
        if self._settings.supabase_secret_key:
            secret_key = self._settings.supabase_secret_key.get_secret_value().strip()
        elif self._settings.supabase_service_role_key:
            secret_key = self._settings.supabase_service_role_key.get_secret_value().strip()
        if not base_url or not secret_key:
            raise ProviderUnconfiguredError(
                "supabase_storage",
                "SUPABASE_URL and SUPABASE_SECRET_KEY",
            )
        return base_url, secret_key

    def _secret_headers(self, secret_key: str) -> dict[str, str]:
        return {
            "apikey": secret_key,
            "Authorization": f"Bearer {secret_key}",
        }

    def upload_object(
        self,
        *,
        bucket: str,
        object_path: str,
        content: bytes,
        content_type: str,
    ) -> None:
        base_url, secret_key = self._require_credentials()
        headers = {
            **self._secret_headers(secret_key),
            "Content-Type": content_type,
            "x-upsert": "false",
        }
        try:
            with httpx.Client(timeout=20.0, transport=self._transport) as client:
                resp = client.post(
                    f"{base_url}/storage/v1/object/{bucket}/{object_path}",
                    headers=headers,
                    content=content,
                )
        except httpx.TimeoutException as exc:
            raise ExternalProviderError(
                "supabase_storage",
                "Private storage upload timed out.",
                status_code=504,
            ) from exc
        except httpx.HTTPError as exc:
            raise ExternalProviderError(
                "supabase_storage",
                redact_secrets(f"Private storage upload transport error: {exc}", self._settings),
                status_code=502,
            ) from exc

        if resp.status_code not in {200, 201}:
            safe_detail = redact_secrets(resp.text[:240], self._settings)
            raise ExternalProviderError(
                "supabase_storage",
                f"Private storage upload failed (HTTP {resp.status_code}): {safe_detail}",
                status_code=502 if resp.status_code >= 500 else 400,
            )

    def delete_object(self, *, bucket: str, object_path: str) -> None:
        base_url, secret_key = self._require_credentials()
        try:
            with httpx.Client(timeout=15.0, transport=self._transport) as client:
                client.delete(
                    f"{base_url}/storage/v1/object/{bucket}/{object_path}",
                    headers=self._secret_headers(secret_key),
                )
        except httpx.HTTPError:
            return

    def create_signed_download_url(
        self,
        *,
        bucket: str,
        object_path: str,
        expires_in_seconds: int = 30,
    ) -> SignedDownloadUrl:
        base_url, secret_key = self._require_credentials()
        bounded_ttl = max(self.MIN_SIGNED_TTL, min(int(expires_in_seconds), self.MAX_SIGNED_TTL))
        try:
            with httpx.Client(timeout=15.0, transport=self._transport) as client:
                resp = client.post(
                    f"{base_url}/storage/v1/object/sign/{bucket}/{object_path}",
                    headers={
                        **self._secret_headers(secret_key),
                        "Content-Type": "application/json",
                    },
                    json={"expiresIn": bounded_ttl},
                )
        except httpx.TimeoutException as exc:
            raise ExternalProviderError(
                "supabase_storage",
                "Signed download URL request timed out.",
                status_code=504,
            ) from exc
        except httpx.HTTPError as exc:
            raise ExternalProviderError(
                "supabase_storage",
                redact_secrets(f"Signed URL transport error: {exc}", self._settings),
                status_code=502,
            ) from exc

        if resp.status_code != 200:
            safe_detail = redact_secrets(resp.text[:240], self._settings)
            raise ExternalProviderError(
                "supabase_storage",
                f"Signed download URL creation failed (HTTP {resp.status_code}): {safe_detail}",
                status_code=502 if resp.status_code >= 500 else 404,
            )

        signed_path = str((resp.json() or {}).get("signedURL") or "").strip()
        if not signed_path:
            raise ExternalProviderError(
                "supabase_storage",
                "Storage provider omitted signedURL in signing response.",
                status_code=502,
            )
        full_url = (
            signed_path
            if signed_path.startswith("http")
            else f"{base_url}/storage/v1{signed_path}"
        )
        return SignedDownloadUrl(
            signed_url=full_url,
            expires_in_seconds=bounded_ttl,
            expires_at=datetime.now(UTC) + timedelta(seconds=bounded_ttl),
        )

    def download_object(self, *, bucket: str, object_path: str) -> StoredObjectData:
        base_url, secret_key = self._require_credentials()
        try:
            with httpx.Client(timeout=20.0, transport=self._transport) as client:
                resp = client.get(
                    f"{base_url}/storage/v1/object/{bucket}/{object_path}",
                    headers=self._secret_headers(secret_key),
                )
        except httpx.TimeoutException as exc:
            raise ExternalProviderError(
                "supabase_storage",
                "Private storage download timed out.",
                status_code=504,
            ) from exc
        except httpx.HTTPError as exc:
            raise ExternalProviderError(
                "supabase_storage",
                redact_secrets(f"Private storage download error: {exc}", self._settings),
                status_code=502,
            ) from exc

        if resp.status_code != 200:
            raise ExternalProviderError(
                "supabase_storage",
                f"Private storage object fetch failed (HTTP {resp.status_code}).",
                status_code=404 if resp.status_code in {400, 404} else 502,
            )
        content_type = resp.headers.get("content-type", "application/octet-stream")
        return StoredObjectData(content=resp.content, content_type=content_type)


class DevInMemoryPrivateStorageAdapter:
    """Explicit dev/test memory object store; never used when Supabase is configured."""

    def __init__(self) -> None:
        self._objects: dict[tuple[str, str], StoredObjectData] = {}

    def upload_object(
        self,
        *,
        bucket: str,
        object_path: str,
        content: bytes,
        content_type: str,
    ) -> None:
        key = (bucket, object_path)
        if key in self._objects:
            raise ExternalProviderError(
                "dev_memory_storage",
                "Object already exists; overwrite is disabled.",
                status_code=400,
            )
        self._objects[key] = StoredObjectData(content=content, content_type=content_type)

    def delete_object(self, *, bucket: str, object_path: str) -> None:
        self._objects.pop((bucket, object_path), None)

    def create_signed_download_url(
        self,
        *,
        bucket: str,
        object_path: str,
        expires_in_seconds: int = 30,
    ) -> SignedDownloadUrl:
        if (bucket, object_path) not in self._objects:
            raise ExternalProviderError(
                "dev_memory_storage",
                "Requested private storage object was not found.",
                status_code=404,
            )
        bounded_ttl = max(5, min(int(expires_in_seconds), 60))
        return SignedDownloadUrl(
            signed_url=f"memory-signed://{bucket}/{object_path}?token=dev-only",
            expires_in_seconds=bounded_ttl,
            expires_at=datetime.now(UTC) + timedelta(seconds=bounded_ttl),
        )

    def download_object(self, *, bucket: str, object_path: str) -> StoredObjectData:
        found = self._objects.get((bucket, object_path))
        if found is None:
            raise ExternalProviderError(
                "dev_memory_storage",
                "Requested private storage object was not found.",
                status_code=404,
            )
        return found


_DEV_MEMORY_STORAGE = DevInMemoryPrivateStorageAdapter()


def get_private_storage_adapter(settings: Settings) -> PrivateDocumentStorage:
    """Resolve active private document storage backend; fail closed in prod/Supabase mode."""
    if settings.is_supabase_configured:
        return SupabasePrivateStorageAdapter(settings)
    if settings.is_dev_memory_repository_active:
        return _DEV_MEMORY_STORAGE
    if settings.is_production_like:
        raise EnvironmentIsolationError(
            "Production/staging mode requires configured Supabase private storage."
        )
    raise ProviderUnconfiguredError(
        "supabase_storage",
        "SUPABASE_URL + SUPABASE_SECRET_KEY (or DEV_REPOSITORY_MODE=memory in dev)",
    )


def reset_dev_memory_storage() -> None:
    """Clear in-memory dev storage strictly between test cases."""
    _DEV_MEMORY_STORAGE._objects.clear()
