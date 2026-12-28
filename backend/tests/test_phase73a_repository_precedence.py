"""Phase 7.3A regression tests for repository selection precedence and fail-closed behavior."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.exceptions import EnvironmentIsolationError, ProviderUnconfiguredError
from app.repositories import InMemoryDevCaseRepository, get_case_repository
from app.repositories.postgres_repo import PostgresCaseRepository


def test_postgres_takes_precedence_even_when_dev_memory_mode_is_set() -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_repository_mode="memory",
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="sb_publishable_test",
        app_database_url="postgresql://regready_app_runtime:pw@127.0.0.1:5432/postgres",
    )
    repo = get_case_repository(settings)
    assert isinstance(repo, PostgresCaseRepository)


def test_supabase_without_app_database_url_fails_closed() -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_repository_mode="memory",
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="sb_publishable_test",
        app_database_url=None,
    )
    with pytest.raises(ProviderUnconfiguredError):
        get_case_repository(settings)


def test_memory_repository_selected_only_when_db_unconfigured() -> None:
    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_repository_mode="memory",
        supabase_url="",
        supabase_publishable_key="",
        app_database_url=None,
    )
    repo = get_case_repository(settings)
    assert isinstance(repo, InMemoryDevCaseRepository)


def test_production_like_without_db_refuses_memory_fallback() -> None:
    settings = Settings(
        _env_file=None,
        app_env="production",
        dev_repository_mode="memory",
        supabase_url="",
        supabase_publishable_key="",
        app_database_url=None,
    )
    with pytest.raises(EnvironmentIsolationError):
        get_case_repository(settings)
