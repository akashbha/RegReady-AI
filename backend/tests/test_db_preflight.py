"""Offline unit tests for safe DATABASE_URL parsing, TLS enforcement, and migration discovery."""

from __future__ import annotations

import secrets

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import ProviderUnconfiguredError
from app.db import least_privilege_rls_transaction, parse_database_url, release_connection_safely
from app.repositories import get_case_repository
from scripts.db_migrate import discover_migrations


def test_parse_database_url_handles_brackets_forces_tls_and_masks_secrets() -> None:
    secret_pw = secrets.token_urlsafe(12)
    dsn = (
        f"postgresql://postgres.projref:[{secret_pw}]"
        "@aws-0-ap-south-1.pooler.supabase.com:5432/postgres?sslmode=disable"
    )
    settings = Settings(
        _env_file=None,
        app_env="development",
        database_url=SecretStr(dsn),
    )
    parsed = parse_database_url(settings)
    assert parsed.had_outer_brackets_on_password is True
    assert parsed.password == secret_pw
    # Plaintext sslmode=disable must be upgraded automatically to require
    assert parsed.sslmode == "require"

    summary = parsed.masked_summary()
    assert secret_pw not in repr(summary)
    assert summary["host"] == "aws-0-ap-south-1.pooler.supabase.com"
    assert summary["effective_sslmode"] == "require"


def test_discover_migrations_includes_0001_through_0009_with_valid_digests() -> None:
    migs = discover_migrations()
    versions = [m.version for m in migs]
    assert versions == [
        "0001",
        "0002",
        "0003",
        "0004",
        "0005",
        "0006",
        "0007",
        "0008",
        "0009",
        "0010",
    ]
    for m in migs:
        assert len(m.sha256) == 64
        assert len(m.sql_text) > 100


def test_get_case_repository_fails_closed_without_app_database_url() -> None:
    settings = Settings(
        _env_file=None,
        app_env="development",
        dev_repository_mode="disabled",
        supabase_url="https://example.supabase.co",
        database_url=SecretStr("postgresql://postgres:secret@host:5432/postgres"),
        app_database_url=None,
    )
    with pytest.raises(ProviderUnconfiguredError):
        get_case_repository(settings)


def test_least_privilege_rls_rejects_non_uuid_and_non_idle_connection() -> None:
    class _FakeInfo:
        transaction_status = 99  # non-IDLE status

    class _FakeConn:
        info = _FakeInfo()

    with pytest.raises(ValueError):
        with least_privilege_rls_transaction(_FakeConn(), user_id="not-a-uuid"):  # type: ignore[arg-type]
            pass

    with pytest.raises(RuntimeError):
        with least_privilege_rls_transaction(
            _FakeConn(),  # type: ignore[arg-type]
            user_id="00000000-0000-4000-8000-000000000001",
        ):
            pass


def test_release_connection_safely_runs_reset_and_discard_outside_transaction() -> None:
    import psycopg

    executed: list[tuple[str, bool]] = []

    class _FakeCursor:
        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, sql: str) -> None:
            executed.append((sql, conn.autocommit))

    class _FakeInfo:
        transaction_status = psycopg.pq.TransactionStatus.INTRANS

    class _FakeConn:
        closed = False
        autocommit = False
        info = _FakeInfo()
        rolled_back = False

        def rollback(self) -> None:
            self.rolled_back = True
            self.info.transaction_status = psycopg.pq.TransactionStatus.IDLE

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

    conn = _FakeConn()
    assert release_connection_safely(conn) is True  # type: ignore[arg-type]
    assert conn.rolled_back is True
    assert conn.autocommit is False
    assert executed == [("RESET ROLE", True), ("DISCARD ALL", True)]


def test_ssl_verify_full_enforced_for_migration_and_runtime_when_ca_present(tmp_path) -> None:
    ca_file = tmp_path / "prod-ca-2021.crt"
    ca_file.write_text(
        "-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n",
        encoding="utf-8",
    )
    pw = secrets.token_urlsafe(8)
    s = Settings(
        _env_file=None,
        app_env="development",
        database_url=SecretStr(f"postgresql://postgres.proj:[{pw}]@host:5432/postgres"),
        app_database_url=SecretStr(f"postgresql://regready_app_runtime.proj:{pw}@host:5432/postgres"),
        supabase_pg_sslrootcert=str(ca_file),
    )
    mig_target = parse_database_url(s, use_app_runtime=False)
    rt_target = parse_database_url(s, use_app_runtime=True)
    assert mig_target.sslmode == "verify-full"
    assert rt_target.sslmode == "verify-full"
