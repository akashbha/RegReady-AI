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
                    "SUPABASE_URL and client key configured; "
                    "live DB queries activate in Phase 2+."
                ),
                required_env_vars=["SUPABASE_URL", "SUPABASE_ANON_KEY"],
            )
        return ServiceStatusItem(
            service_name="supabase_platform",
            provider="supabase",
            status=ProviderState.UNCONFIGURED,
            detail="SUPABASE_URL and Supabase keys are not set.",
            required_env_vars=["SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY"],
        )

    def get_auth_status(self) -> ServiceStatusItem:
        if self._settings.is_supabase_auth_configured:
            return ServiceStatusItem(
                service_name="supabase_auth_jwt",
                provider="supabase-jwt",
                status=ProviderState.CONFIGURED,
                detail="SUPABASE_JWT_SECRET configured for Bearer RBAC verification.",
                required_env_vars=["SUPABASE_JWT_SECRET"],
            )
        return ServiceStatusItem(
            service_name="supabase_auth_jwt",
            provider="supabase-jwt",
            status=ProviderState.UNCONFIGURED,
            detail="SUPABASE_JWT_SECRET is not set; protected endpoints fail closed (503).",
            required_env_vars=["SUPABASE_JWT_SECRET"],
        )
