"""Controlled, migration-aware PostgreSQL deployment script for Supabase.

Default mode is read-only `--dry-run`. Schema mutations execute ONLY when `--apply` is
explicitly passed after reviewing the preflight plan.

Never prints raw passwords, tokens, or full DATABASE_URL values.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.db import open_tls_connection, parse_database_url  # noqa: E402

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "supabase" / "migrations"


@dataclass(frozen=True)
class MigrationFileSpec:
    version: str
    filename: str
    path: Path
    sha256: str
    sql_text: str


def discover_migrations(migrations_dir: Path = MIGRATIONS_DIR) -> list[MigrationFileSpec]:
    """Load ordered SQL migration files and compute SHA-256 digests."""
    files = sorted(migrations_dir.glob("[0-9][0-9][0-9][0-9]_*.sql"))
    specs: list[MigrationFileSpec] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        version = path.name.split("_", 1)[0]
        specs.append(
            MigrationFileSpec(
                version=version,
                filename=path.name,
                path=path,
                sha256=sha,
                sql_text=text,
            )
        )
    return specs


def inspect_remote_preflight() -> dict[str, object]:
    """Inspect remote catalog read-only and return dry-run preflight assessment."""
    settings = get_settings()
    parsed = parse_database_url(settings)
    migrations = discover_migrations()

    conn = open_tls_connection(settings)
    try:
        conn.read_only = True
        with conn, conn.cursor() as cur:
            cur.execute(
                "SELECT version() AS server_version, current_user, current_database()"
            )
            server_row = dict(cur.fetchone() or {})
            client_tls = bool(conn.pgconn.ssl_in_use)

            cur.execute(
                "SELECT e.extname, e.extversion, n.nspname AS schema "
                "FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
                "ORDER BY e.extname"
            )
            installed_extensions = [dict(r) for r in cur.fetchall()]

            cur.execute(
                "SELECT name, default_version, installed_version "
                "FROM pg_available_extensions "
                "WHERE name IN ('pgcrypto', 'vector', 'pg_trgm') ORDER BY name"
            )
            available_extensions = [dict(r) for r in cur.fetchall()]

            cur.execute(
                "SELECT schemaname, tablename, tableowner, rowsecurity "
                "FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
            )
            public_tables = [dict(r) for r in cur.fetchall()]

            cur.execute(
                "SELECT c.relname, r.rolname AS owner, c.relrowsecurity AS rls_enabled "
                "FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "JOIN pg_roles r ON r.oid = c.relowner "
                "WHERE n.nspname = 'storage' AND c.relname IN ('buckets', 'objects') "
                "ORDER BY c.relname"
            )
            storage_tables = [dict(r) for r in cur.fetchall()]

            cur.execute(
                "SELECT pg_has_role(current_user, 'supabase_storage_admin', 'MEMBER') "
                "AS is_storage_admin"
            )
            is_storage_admin = bool((cur.fetchone() or {}).get("is_storage_admin"))

            cur.execute("SELECT to_regclass('public.schema_migrations') AS mig_table")
            has_mig_table = (cur.fetchone() or {}).get("mig_table") is not None

            applied_map: dict[str, dict[str, object]] = {}
            if has_mig_table:
                cur.execute(
                    "SELECT version, filename, checksum_sha256, applied_at::text "
                    "FROM public.schema_migrations ORDER BY version"
                )
                for row in cur.fetchall():
                    applied_map[str(row["version"])] = dict(row)
    finally:
        conn.close()

    plan: list[dict[str, object]] = []
    warnings: list[str] = []

    if parsed.had_outer_brackets_on_password:
        warnings.append(
            "DATABASE_URL wraps the password in outer '[...]' brackets (Supabase template style), "
            "breaking RFC-3986 URI parsers. db module strips outer brackets internally; removing "
            "outer brackets and adding '?sslmode=require' in backend/.env is recommended."
        )
    if not parsed.had_explicit_sslmode_param:
        warnings.append(
            "DATABASE_URL omits '?sslmode=require'; connector enforces sslmode='require' "
            "automatically."
        )
    if not is_storage_admin:
        warnings.append(
            "Current PostgreSQL role is not a member of supabase_storage_admin "
            "(storage.objects owner). Private buckets will be created and storage.objects "
            "remains default-deny (RLS=on, 0 public policies), while 0002's 3 storage.objects "
            "RLS policies will be deferred cleanly with NOTICE for Supabase Dashboard / CLI."
        )

    for m in migrations:
        existing = applied_map.get(m.version)
        if existing is None:
            status = "pending"
        elif existing["checksum_sha256"] != m.sha256:
            status = "checksum_mismatch"
            warnings.append(
                f"Checksum mismatch on applied migration {m.filename}: "
                f"expected {existing['checksum_sha256']}, got {m.sha256}."
            )
        else:
            status = "already_applied"

        plan.append(
            {
                "version": m.version,
                "filename": m.filename,
                "sha256": m.sha256,
                "bytes": len(m.sql_text.encode("utf-8")),
                "status": status,
            }
        )

    return {
        "mode": "dry_run",
        "target": parsed.masked_summary(),
        "client_tls_verified": client_tls,
        "server": server_row,
        "installed_extensions": installed_extensions,
        "available_target_extensions": available_extensions,
        "existing_public_table_count": len(public_tables),
        "storage_tables": storage_tables,
        "is_storage_admin": is_storage_admin,
        "migration_tracking_table_exists": has_mig_table,
        "migrations_plan": plan,
        "preflight_warnings": warnings,
    }


def apply_pending_migrations() -> dict[str, object]:
    """Execute pending migrations inside explicit transactions and record SHA-256 history."""
    settings = get_settings()
    migrations = discover_migrations()
    preflight = inspect_remote_preflight()

    executed: list[dict[str, object]] = []
    skipped: list[str] = []
    notices: list[str] = []

    conn = open_tls_connection(settings)
    conn.add_notice_handler(lambda diag: notices.append(f"{diag.severity}: {diag.message_primary}"))
    lock_key_sql = (
        "SELECT pg_try_advisory_lock(hashtext('regready_ai_schema_migrations')) AS locked"
    )
    unlock_sql = "SELECT pg_advisory_unlock(hashtext('regready_ai_schema_migrations'))"
    locked = False

    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(lock_key_sql)
                locked = bool((cur.fetchone() or {}).get("locked"))
        if not locked:
            raise RuntimeError(
                "Another migration runner holds the PostgreSQL advisory lock; aborting safely."
            )

        # Re-read applied migration table inside lock before applying any file
        applied_versions: dict[str, str] = {}
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.schema_migrations') AS tbl")
                if (cur.fetchone() or {}).get("tbl") is not None:
                    cur.execute("SELECT version, checksum_sha256 FROM public.schema_migrations")
                    for row in cur.fetchall():
                        applied_versions[str(row["version"])] = str(row["checksum_sha256"])

        for m in migrations:
            if m.version in applied_versions:
                if applied_versions[m.version] != m.sha256:
                    raise RuntimeError(
                        f"Aborting: checksum mismatch on applied migration {m.filename}"
                    )
                skipped.append(m.filename)
                continue
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(m.sql_text)
                    cur.execute(
                        "CREATE TABLE IF NOT EXISTS public.schema_migrations ("
                        "version text PRIMARY KEY, "
                        "filename text NOT NULL UNIQUE, "
                        "checksum_sha256 text NOT NULL CHECK (checksum_sha256 ~ '^[a-f0-9]{64}$'), "
                        "applied_at timestamptz NOT NULL DEFAULT timezone('utc', now()), "
                        "applied_by text NOT NULL DEFAULT current_user)"
                    )
                    cur.execute(
                        "REVOKE ALL ON TABLE public.schema_migrations "
                        "FROM PUBLIC, anon, authenticated, service_role"
                    )
                    cur.execute(
                        "INSERT INTO public.schema_migrations (version, filename, checksum_sha256) "
                        "VALUES (%s, %s, %s)",
                        (m.version, m.filename, m.sha256),
                    )
            executed.append({"version": m.version, "filename": m.filename, "sha256": m.sha256})
    finally:
        if locked:
            with contextlib.suppress(Exception):
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(unlock_sql)
        conn.close()

    return {
        "mode": "applied",
        "target": preflight["target"],
        "executed": executed,
        "skipped": skipped,
        "pg_notices": notices,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="RegReady AI migration deployment tool.")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Read-only preflight inspection and migration plan (default).",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Apply pending migrations remotely (requires explicit user approval).",
    )
    args = parser.parse_args()

    if args.apply:
        result = apply_pending_migrations()
    else:
        result = inspect_remote_preflight()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
