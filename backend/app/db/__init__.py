"""TLS-protected PostgreSQL connection utilities and least-privilege RLS session wrapper."""

from __future__ import annotations

import contextlib
import json
import queue
import threading
import time
import urllib.parse
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from app.core.config import Settings
from app.core.exceptions import ProviderUnconfiguredError


@dataclass(frozen=True)
class ParsedDatabaseTarget:
    """Validated non-secret PostgreSQL connection parameters plus sanitized diagnostics."""

    scheme: str
    host: str
    port: int
    user: str
    password: str
    dbname: str
    sslmode: str
    had_outer_brackets_on_password: bool
    had_explicit_sslmode_param: bool

    def masked_summary(self) -> dict[str, object]:
        """Return safe non-secret summary suitable for logs and preflight reports."""
        return {
            "scheme": self.scheme,
            "host": self.host,
            "port": self.port,
            "user": self.user,
            "dbname": self.dbname,
            "effective_sslmode": self.sslmode,
            "had_outer_brackets_on_password": self.had_outer_brackets_on_password,
            "had_explicit_sslmode_param": self.had_explicit_sslmode_param,
        }


def parse_database_url(
    settings: Settings,
    *,
    use_app_runtime: bool = False,
) -> ParsedDatabaseTarget:
    """Parse DATABASE_URL (admin migrations) or APP_DATABASE_URL (restricted runtime) safely.

    Never exposes raw password or full URI in exceptions or diagnostics.
    """
    secret_val = settings.app_database_url if use_app_runtime else settings.database_url
    env_name = "APP_DATABASE_URL" if use_app_runtime else "DATABASE_URL"
    if not secret_val or not secret_val.get_secret_value().strip():
        raise ProviderUnconfiguredError("database", env_name)

    raw = secret_val.get_secret_value().strip()
    if "://" not in raw:
        raise ValueError(f"{env_name} must start with postgresql:// or postgres://")

    scheme, rest = raw.split("://", 1)
    if scheme not in {"postgresql", "postgres"}:
        raise ValueError(f"Unsupported {env_name} scheme '{scheme}'.")

    if "@" not in rest or "/" not in rest.rsplit("@", 1)[1]:
        raise ValueError(f"{env_name} must follow postgresql://user:password@host:port/dbname")

    creds, target = rest.rsplit("@", 1)
    if ":" not in creds:
        raise ValueError(f"{env_name} credentials section must contain user:password")

    user_raw, pw_raw = creds.split(":", 1)
    had_brackets = pw_raw.startswith("[") and pw_raw.endswith("]") and len(pw_raw) > 2
    effective_pw = pw_raw[1:-1] if had_brackets else pw_raw
    effective_pw = urllib.parse.unquote(effective_pw)

    host_port, db_and_query = target.split("/", 1)
    query_str = ""
    if "?" in db_and_query:
        dbname, query_str = db_and_query.split("?", 1)
    else:
        dbname = db_and_query

    if ":" in host_port:
        host, port_s = host_port.rsplit(":", 1)
        port = int(port_s)
    else:
        host = host_port
        port = 5432

    q_params = urllib.parse.parse_qs(query_str)
    explicit_sslmode = q_params.get("sslmode", [None])[0]
    effective_sslmode = (explicit_sslmode or "require").strip().lower()
    if effective_sslmode in {"disable", "allow", "prefer"}:
        # Enforce TLS minimum even if misconfigured URL attempts plaintext fallback
        effective_sslmode = "require"
    if settings.supabase_pg_sslrootcert.strip():
        cert_path = Path(settings.supabase_pg_sslrootcert.strip())
        if not cert_path.is_file():
            raise FileNotFoundError(
                f"Configured SUPABASE_PG_SSLROOTCERT file not found: {cert_path}"
            )
        effective_sslmode = "verify-full"

    return ParsedDatabaseTarget(
        scheme=scheme,
        host=host,
        port=port,
        user=urllib.parse.unquote(user_raw),
        password=effective_pw,
        dbname=dbname or "postgres",
        sslmode=effective_sslmode,
        had_outer_brackets_on_password=had_brackets,
        had_explicit_sslmode_param=explicit_sslmode is not None,
    )


def open_tls_connection(
    settings: Settings,
    *,
    use_app_runtime: bool = False,
    autocommit: bool = False,
    connect_timeout: int = 10,
) -> psycopg.Connection[dict[str, object]]:
    """Open a TLS-verified psycopg v3 connection without printing credentials."""
    target = parse_database_url(settings, use_app_runtime=use_app_runtime)
    kwargs: dict[str, object] = {
        "host": target.host,
        "port": target.port,
        "user": target.user,
        "password": target.password,
        "dbname": target.dbname,
        "sslmode": target.sslmode,
        "connect_timeout": connect_timeout,
        "autocommit": autocommit,
        "prepare_threshold": None,
        "row_factory": dict_row,
    }
    if settings.supabase_pg_sslrootcert.strip():
        kwargs["sslmode"] = "verify-full"
        kwargs["sslrootcert"] = settings.supabase_pg_sslrootcert.strip()

    conn = psycopg.connect(**kwargs)  # type: ignore[arg-type]
    if not conn.pgconn.ssl_in_use:
        conn.close()
        raise RuntimeError(
            "PostgreSQL connection refused: TLS encryption is required for remote connections."
        )
    if use_app_runtime:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT current_user, current_setting('is_superuser') AS super_flag, "
                "(SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user) AS bypass_rls"
            )
            row = cur.fetchone() or {}
        conn.commit()
        if (
            row.get("super_flag") == "on"
            or row.get("bypass_rls")
            or row.get("current_user") == "postgres"
        ):
            conn.close()
            raise RuntimeError(
                "Runtime connection refused: routine operations must not use postgres or BYPASSRLS."
            )
    return conn


def release_connection_safely(conn: psycopg.Connection[dict[str, object]]) -> bool:
    """Clear any session/transaction state before closing or returning a pooled connection."""
    try:
        if conn.closed:
            return False
        if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            conn.rollback()
        prev_autocommit = conn.autocommit
        conn.autocommit = True
        try:
            with conn.cursor() as cur:
                cur.execute("RESET ROLE")
                cur.execute("DISCARD ALL")
        finally:
            if not conn.closed:
                conn.autocommit = prev_autocommit
        return (
            not conn.closed
            and conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
        )
    except Exception:
        return False


_PoolKey = tuple[str, int, str, str, str, bool]
_PoolEntry = tuple[psycopg.Connection[dict[str, object]], float]
_POOL_LOCK = threading.Lock()
_TLS_POOLS: dict[_PoolKey, queue.LifoQueue[_PoolEntry]] = {}
_MAX_POOL_SIZE = 6
_IDLE_VALIDATION_SECONDS = 30.0


def _get_pool(
    target: ParsedDatabaseTarget, use_app_runtime: bool
) -> queue.LifoQueue[tuple[psycopg.Connection[dict[str, object]], float]]:
    key = (
        target.host,
        target.port,
        target.user,
        target.dbname,
        target.sslmode,
        use_app_runtime,
    )
    with _POOL_LOCK:
        pool = _TLS_POOLS.get(key)
        if pool is None:
            pool = queue.LifoQueue(maxsize=_MAX_POOL_SIZE)
            _TLS_POOLS[key] = pool
        return pool


def close_connection_pools() -> None:
    """Close all idle pooled TLS database connections (for shutdown/test teardown)."""
    with _POOL_LOCK:
        pools = list(_TLS_POOLS.values())
        _TLS_POOLS.clear()
    for pool in pools:
        while True:
            try:
                conn, _ = pool.get_nowait()
            except queue.Empty:
                break
            with contextlib.suppress(Exception):
                conn.close()


@contextmanager
def pooled_tls_connection(
    settings: Settings,
    *,
    use_app_runtime: bool = True,
) -> Iterator[psycopg.Connection[dict[str, object]]]:
    """Checkout a clean IDLE TLS connection and reset/discard all state before return."""
    target = parse_database_url(settings, use_app_runtime=use_app_runtime)
    pool = _get_pool(target, use_app_runtime)
    conn: psycopg.Connection[dict[str, object]] | None = None

    while conn is None:
        try:
            candidate, last_used = pool.get_nowait()
        except queue.Empty:
            conn = open_tls_connection(settings, use_app_runtime=use_app_runtime)
            break

        if (
            candidate.closed
            or candidate.info.transaction_status != psycopg.pq.TransactionStatus.IDLE
        ):
            with contextlib.suppress(Exception):
                candidate.close()
            continue

        if (time.monotonic() - last_used) > _IDLE_VALIDATION_SECONDS:
            try:
                with candidate.cursor() as cur:
                    cur.execute("SELECT 1")
                candidate.commit()
            except Exception:
                with contextlib.suppress(Exception):
                    candidate.close()
                continue
        conn = candidate

    try:
        yield conn
    finally:
        healthy = release_connection_safely(conn)
        if not healthy:
            with contextlib.suppress(Exception):
                conn.close()
        else:
            try:
                pool.put_nowait((conn, time.monotonic()))
            except queue.Full:
                with contextlib.suppress(Exception):
                    conn.close()


@contextmanager
def least_privilege_rls_transaction(
    conn: psycopg.Connection[dict[str, object]],
    *,
    user_id: str,
    role_claim: str = "authenticated",
    app_role: str = "msme_applicant",
    runtime_pg_role: str = "regready_app_runtime",
) -> Iterator[psycopg.Cursor[dict[str, object]]]:
    """Execute SQL strictly inside a restricted NOBYPASSRLS role with caller JWT claims.

    Prevents routine application operations from using postgres/BYPASSRLS privileges, and
    binds claims with is_local=true so pooled connections cannot retain identity.
    """
    validated_uid = str(uuid.UUID(user_id))
    if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
        raise RuntimeError(
            "least_privilege_rls_transaction requires an IDLE connection "
            "(no open outer transaction)."
        )
    claims_json = json.dumps(
        {
            "sub": validated_uid,
            "role": role_claim,
            "app_metadata": {"role": app_role},
        }
    )
    with conn.transaction():
        with conn.cursor() as cur:
            # Bound individual statements and lock waits without an extra round trip.
            # pg_settings reports both in milliseconds. Zero means no existing limit.
            cur.execute(
                """
                SELECT current_user AS curr, ARRAY(
                    SELECT set_config(name, LEAST(NULLIF(setting::int, 0),
                        CASE name WHEN 'lock_timeout' THEN 5000 ELSE 15000 END)::text, true)
                    FROM pg_settings WHERE name IN ('statement_timeout', 'lock_timeout')
                ) AS local_limits
                """
            )
            curr_role = str((cur.fetchone() or {}).get("curr") or "")
            if curr_role != runtime_pg_role:
                cur.execute(f"SET LOCAL ROLE {runtime_pg_role}")
            cur.execute(
                "SELECT set_config('request.jwt.claim.sub', %s, true), "
                "set_config('request.jwt.claim.role', %s, true), "
                "set_config('request.jwt.claims', %s, true)",
                (validated_uid, role_claim, claims_json),
            )
            yield cur
