"""Supabase PostgreSQL, Auth, Private Storage, and pgvector adapter."""

from app.adapters.base import ProviderState, ServiceStatusItem
from app.core.config import Settings


class SupabaseServiceAdapter:
    """Checks Supabase configuration readiness for database, auth, and private storage."""

    def __init__(self, settings: Settings):
        self._settings = settings

    def get_database_status(self) -> ServiceStatusItem:
        if self._settings.is_supabase_configured:
            return ServiceStatusItem(
                service_name="supabase_platform",
                provider="supabase",
                status=ProviderState.CONFIGURED,
                detail=(
                    "SUPABASE_URL and client/publishable key configured; "
                    "live PostgreSQL queries require active Supabase connection."
                ),
                required_env_vars=["SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY"],
            )
        return ServiceStatusItem(
            service_name="supabase_platform",
            provider="supabase",
            status=ProviderState.UNCONFIGURED,
            detail=(
                "SUPABASE_URL and Supabase keys are not set"
                + (
                    "; development in-memory repository is explicitly active for Phase 2."
                    if self._settings.is_dev_memory_repository_active
                    else "; production mode fails closed."
                )
            ),
            required_env_vars=[
                "SUPABASE_URL",
                "SUPABASE_PUBLISHABLE_KEY",
                "SUPABASE_SECRET_KEY",
            ],
        )

    def get_auth_status(self) -> ServiceStatusItem:
        if self._settings.is_supabase_auth_configured:
            auth_mode = (
                "JWKS asymmetric verification"
                if self._settings.resolved_jwks_url
                else "HS256 secret verification"
            )
            return ServiceStatusItem(
                service_name="supabase_auth_jwt",
                provider="supabase-jwt",
                status=ProviderState.CONFIGURED,
                detail=f"{auth_mode} configured for Bearer RBAC verification.",
                required_env_vars=["SUPABASE_JWKS_URL", "SUPABASE_JWT_SECRET"],
            )
        return ServiceStatusItem(
            service_name="supabase_auth_jwt",
            provider="supabase-jwt",
            status=ProviderState.UNCONFIGURED,
            detail=(
                "Neither SUPABASE_JWKS_URL nor SUPABASE_JWT_SECRET is set; "
                "protected endpoints fail closed (503)."
            ),
            required_env_vars=["SUPABASE_JWKS_URL", "SUPABASE_JWT_SECRET"],
        )
