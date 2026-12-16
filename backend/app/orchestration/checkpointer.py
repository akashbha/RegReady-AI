"""Genuine LangGraph BaseCheckpointSaver backed by RLS PostgreSQL or Dev Memory."""

from __future__ import annotations

import base64
import threading
from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import UTC, datetime
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.core.config import Settings
from app.core.exceptions import EnvironmentIsolationError, ProviderUnconfiguredError
from app.core.security import AuthPrincipal
from app.db import least_privilege_rls_transaction, pooled_tls_connection

_FORBIDDEN_CHECKPOINT_KEYS = {
    "audio",
    "audio_bytes",
    "audio_base64",
    "jwt",
    "access_token",
    "refresh_token",
    "secret",
    "api_key",
    "password",
    "authorization",
}


class WorkflowCheckpointRecord(BaseModel):
    """Sanitized public workflow checkpoint summary exposed to API/UI."""

    checkpoint_id: str
    thread_id: str
    case_id: str
    owner_user_id: str
    schema_version: str = "regready_lg_v1"
    workflow_name: str = "regready_case_navigator"
    workflow_status: str
    case_revision: int
    ruleset_version: str
    pending_interrupt: dict[str, Any] | None = None
    next_nodes: list[str] = Field(default_factory=list)
    stale: bool = False
    stale_reason: str | None = None
    recoverable_error: str | None = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def _sanitize_value(obj: Any) -> Any:
    """Recursively remove raw audio bytes, secrets, or JWTs from checkpoint metadata."""
    if isinstance(obj, bytes | bytearray):
        return f"<redacted_bytes:{len(obj)}>"
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            low = str(k).lower()
            if any(bad in low for bad in _FORBIDDEN_CHECKPOINT_KEYS):
                continue
            cleaned[str(k)] = _sanitize_value(v)
        return cleaned
    if isinstance(obj, list):
        return [_sanitize_value(item) for item in obj]
    return obj


class _InMemoryCheckpointStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        # (thread_id, checkpoint_ns) -> dict[checkpoint_id, dict]
        self.rows: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}

    def clear(self) -> None:
        with self._lock:
            self.rows.clear()


_DEV_CHECKPOINT_STORE = _InMemoryCheckpointStore()


def reset_dev_memory_checkpoints() -> None:
    """Reset in-memory LangGraph checkpoints strictly for dev/test isolation."""
    _DEV_CHECKPOINT_STORE.clear()


class RegReadyCheckpointSaver(BaseCheckpointSaver[Any]):
    """LangGraph checkpointer supporting Postgres `workflow_checkpoints` & dev memory."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(serde=JsonPlusSerializer())
        self._settings = settings

    @property
    def _use_postgres(self) -> bool:
        return bool(
            self._settings.is_supabase_configured
            or (
                self._settings.app_database_url
                and self._settings.app_database_url.get_secret_value().strip()
            )
        )

    def _encode_typed(self, obj: Any) -> dict[str, str]:
        type_tag, raw = self.serde.dumps_typed(obj)
        return {
            "serde_type": str(type_tag),
            "payload_b64": base64.b64encode(raw).decode("ascii"),
        }

    def _decode_typed(self, payload: dict[str, Any]) -> Any:
        raw = base64.b64decode(str(payload["payload_b64"]).encode("ascii"))
        return self.serde.loads_typed((str(payload["serde_type"]), raw))

    @staticmethod
    def _cfg_identity(config: RunnableConfig) -> tuple[str, str, str | None, str, str]:
        conf = config.get("configurable", {})
        thread_id = str(conf["thread_id"])
        cp_ns = str(conf.get("checkpoint_ns") or "")
        cp_id = str(conf["checkpoint_id"]) if conf.get("checkpoint_id") else None
        owner_uid = str(conf.get("owner_user_id") or "")
        app_role = str(conf.get("app_role") or "msme_applicant")
        return thread_id, cp_ns, cp_id, owner_uid, app_role

    @staticmethod
    def _has_pg_table(cur: Any) -> bool:
        cur.execute("SELECT to_regclass('public.workflow_checkpoints') AS tbl")
        row = cur.fetchone() or {}
        return row.get("tbl") is not None

    def _pg_put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
    ) -> None:
        thread_id, cp_ns, _, owner_uid, app_role = self._cfg_identity(config)
        if not owner_uid:
            raise ProviderUnconfiguredError(
                "checkpoint-auth",
                "Authenticated owner_user_id is required in LangGraph configurable context.",
            )
        conf = config.get("configurable", {})
        case_id = str(conf.get("case_id") or thread_id)
        case_rev = int(conf.get("case_revision") or 0)
        ruleset_ver = str(conf.get("ruleset_version") or "1.0.0-synthetic")
        wf_status = str(conf.get("workflow_status") or "running")
        parent_cp = conf.get("checkpoint_id")
        sanitized_meta = _sanitize_value(dict(metadata))
        sanitized_cp = _sanitize_value(dict(checkpoint))
        encoded_cp = self._encode_typed(sanitized_cp)

        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=owner_uid,
                role_claim="authenticated",
                app_role=app_role,
            ) as cur:
                if not self._has_pg_table(cur):
                    return
                cur.execute(
                    """
                    INSERT INTO public.workflow_checkpoints (
                        thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id,
                        case_id, owner_user_id, schema_version, workflow_name, workflow_status,
                        case_revision, ruleset_version, checkpoint_json, metadata_json, writes_json
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, 'regready_lg_v1', 'regready_case_navigator',
                        %s, %s, %s, %s, %s, '[]'::jsonb
                    )
                    ON CONFLICT (thread_id, checkpoint_ns, checkpoint_id) DO UPDATE SET
                        workflow_status = EXCLUDED.workflow_status,
                        case_revision = EXCLUDED.case_revision,
                        ruleset_version = EXCLUDED.ruleset_version,
                        checkpoint_json = EXCLUDED.checkpoint_json,
                        metadata_json = EXCLUDED.metadata_json,
                        updated_at = timezone('utc', now())
                    """,
                    (
                        thread_id,
                        cp_ns,
                        str(checkpoint["id"]),
                        str(parent_cp) if parent_cp else None,
                        case_id,
                        owner_uid,
                        wf_status,
                        case_rev,
                        ruleset_ver,
                        Jsonb(encoded_cp),
                        Jsonb(sanitized_meta),
                    ),
                )

    def _pg_put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str,
    ) -> None:
        thread_id, cp_ns, cp_id, owner_uid, app_role = self._cfg_identity(config)
        if not owner_uid or not cp_id:
            return
        encoded_items = [
            {
                "task_id": task_id,
                "task_path": task_path,
                "channel": ch,
                "value": self._encode_typed(_sanitize_value(val)),
            }
            for ch, val in writes
        ]
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=owner_uid,
                role_claim="authenticated",
                app_role=app_role,
            ) as cur:
                if not self._has_pg_table(cur):
                    return
                cur.execute(
                    """
                    SELECT writes_json FROM public.workflow_checkpoints
                    WHERE thread_id = %s AND checkpoint_ns = %s AND checkpoint_id = %s
                    FOR UPDATE
                    """,
                    (thread_id, cp_ns, cp_id),
                )
                row = cur.fetchone()
                if row is None:
                    return
                existing = list(row.get("writes_json") or [])
                existing.extend(encoded_items)
                cur.execute(
                    """
                    UPDATE public.workflow_checkpoints
                    SET writes_json = %s, updated_at = timezone('utc', now())
                    WHERE thread_id = %s AND checkpoint_ns = %s AND checkpoint_id = %s
                    """,
                    (Jsonb(existing), thread_id, cp_ns, cp_id),
                )

    def _pg_get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        thread_id, cp_ns, cp_id, owner_uid, app_role = self._cfg_identity(config)
        if not owner_uid:
            return None
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=owner_uid,
                role_claim="authenticated",
                app_role=app_role,
            ) as cur:
                if not self._has_pg_table(cur):
                    return None
                if cp_id:
                    cur.execute(
                        """
                        SELECT * FROM public.workflow_checkpoints
                        WHERE thread_id = %s AND checkpoint_ns = %s AND checkpoint_id = %s
                        """,
                        (thread_id, cp_ns, cp_id),
                    )
                else:
                    cur.execute(
                        """
                        SELECT * FROM public.workflow_checkpoints
                        WHERE thread_id = %s AND checkpoint_ns = %s
                        ORDER BY created_at DESC LIMIT 1
                        """,
                        (thread_id, cp_ns),
                    )
                row = cur.fetchone()
                if row is None:
                    return None
                return self._row_to_tuple(dict(row))

    def _row_to_tuple(self, row: dict[str, Any]) -> CheckpointTuple:
        thread_id = str(row["thread_id"])
        cp_ns = str(row["checkpoint_ns"])
        cp_id = str(row["checkpoint_id"])
        cp_obj = self._decode_typed(dict(row["checkpoint_json"]))
        meta_obj = dict(row.get("metadata_json") or {})
        raw_writes = list(row.get("writes_json") or [])
        pending_writes = [
            (
                str(w["task_id"]),
                str(w["channel"]),
                self._decode_typed(dict(w["value"])),
            )
            for w in raw_writes
        ]
        parent_id = str(row["parent_checkpoint_id"]) if row.get("parent_checkpoint_id") else None
        parent_cfg: RunnableConfig | None = (
            {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": cp_ns,
                    "checkpoint_id": parent_id,
                }
            }
            if parent_id
            else None
        )
        return CheckpointTuple(
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": cp_ns,
                    "checkpoint_id": cp_id,
                }
            },
            checkpoint=cp_obj,
            metadata=meta_obj,  # type: ignore[arg-type]
            parent_config=parent_cfg,
            pending_writes=pending_writes,
        )

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        thread_id, cp_ns, cp_id, owner_uid, _ = self._cfg_identity(config)
        if self._use_postgres:
            res = self._pg_get_tuple(config)
            if res is not None:
                return res
            if self._settings.is_production_like:
                return None

        if not self._settings.is_dev_memory_repository_active and not self._use_postgres:
            if self._settings.is_production_like:
                raise EnvironmentIsolationError("Production mode refuses in-memory checkpoints.")

        with _DEV_CHECKPOINT_STORE._lock:
            bucket = _DEV_CHECKPOINT_STORE.rows.get((thread_id, cp_ns), {})
            if not bucket:
                return None
            if cp_id:
                row = bucket.get(cp_id)
            else:
                row = list(bucket.values())[-1]
            if row is None or (owner_uid and row["owner_user_id"] != owner_uid):
                return None
            return self._row_to_tuple(row)

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return self.get_tuple(config)

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        _ = new_versions
        thread_id, cp_ns, _, owner_uid, _ = self._cfg_identity(config)
        conf = config.get("configurable", {})
        cp_id = str(checkpoint["id"])
        parent_cp = str(conf["checkpoint_id"]) if conf.get("checkpoint_id") else None

        if self._use_postgres:
            self._pg_put(config, checkpoint, metadata)

        if self._settings.is_dev_memory_repository_active or self._use_postgres:
            # Mirror in memory only when dev memory repo is active OR table absent pre-0007 in dev
            if self._settings.is_dev_memory_repository_active:
                sanitized_meta = _sanitize_value(dict(metadata))
                sanitized_cp = _sanitize_value(dict(checkpoint))
                row = {
                    "thread_id": thread_id,
                    "checkpoint_ns": cp_ns,
                    "checkpoint_id": cp_id,
                    "parent_checkpoint_id": parent_cp,
                    "case_id": str(conf.get("case_id") or thread_id),
                    "owner_user_id": owner_uid,
                    "schema_version": "regready_lg_v1",
                    "workflow_name": "regready_case_navigator",
                    "workflow_status": str(conf.get("workflow_status") or "running"),
                    "case_revision": int(conf.get("case_revision") or 0),
                    "ruleset_version": str(conf.get("ruleset_version") or "1.0.0-synthetic"),
                    "checkpoint_json": self._encode_typed(sanitized_cp),
                    "metadata_json": sanitized_meta,
                    "writes_json": [],
                    "updated_at": datetime.now(UTC),
                }
                with _DEV_CHECKPOINT_STORE._lock:
                    _DEV_CHECKPOINT_STORE.rows.setdefault((thread_id, cp_ns), {})[cp_id] = row

        return {
            "configurable": {
                **conf,
                "thread_id": thread_id,
                "checkpoint_ns": cp_ns,
                "checkpoint_id": cp_id,
            }
        }

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return self.put(config, checkpoint, metadata, new_versions)

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id, cp_ns, cp_id, _, _ = self._cfg_identity(config)
        if self._use_postgres:
            self._pg_put_writes(config, writes, task_id, task_path)
        if self._settings.is_dev_memory_repository_active and cp_id:
            with _DEV_CHECKPOINT_STORE._lock:
                row = _DEV_CHECKPOINT_STORE.rows.get((thread_id, cp_ns), {}).get(cp_id)
                if row is not None:
                    ext = list(row.get("writes_json") or [])
                    for ch, val in writes:
                        ext.append(
                            {
                                "task_id": task_id,
                                "task_path": task_path,
                                "channel": ch,
                                "value": self._encode_typed(_sanitize_value(val)),
                            }
                        )
                    row["writes_json"] = ext
                    row["updated_at"] = datetime.now(UTC)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        self.put_writes(config, writes, task_id, task_path)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        _ = (filter, before, limit)
        if config is None:
            return iter([])
        tup = self.get_tuple(config)
        return iter([tup] if tup is not None else [])

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        tup = self.get_tuple(config) if config is not None else None
        if tup is not None:
            yield tup

    def update_summary_metadata(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        checkpoint_id: str,
        workflow_status: str,
        case_revision: int,
        ruleset_version: str,
        recoverable_error: str | None = None,
    ) -> None:
        """Persist current workflow status/revision summary after graph execution."""
        if self._use_postgres:
            with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
                with least_privilege_rls_transaction(
                    conn,
                    user_id=principal.user_id,
                    role_claim="authenticated",
                    app_role=principal.role.value,
                ) as cur:
                    if self._has_pg_table(cur):
                        cur.execute(
                            """
                            UPDATE public.workflow_checkpoints
                            SET workflow_status = %s,
                                case_revision = %s,
                                ruleset_version = %s,
                                metadata_json = metadata_json || %s::jsonb,
                                updated_at = timezone('utc', now())
                            WHERE thread_id = %s AND checkpoint_ns = '' AND checkpoint_id = %s
                            """,
                            (
                                workflow_status,
                                case_revision,
                                ruleset_version,
                                Jsonb({"recoverable_error": recoverable_error}),
                                case_id,
                                checkpoint_id,
                            ),
                        )
        if self._settings.is_dev_memory_repository_active:
            with _DEV_CHECKPOINT_STORE._lock:
                bucket = _DEV_CHECKPOINT_STORE.rows.get((case_id, ""), {})
                row = bucket.get(checkpoint_id)
                if row is not None and row["owner_user_id"] == principal.user_id:
                    row["workflow_status"] = workflow_status
                    row["case_revision"] = case_revision
                    row["ruleset_version"] = ruleset_version
                    meta = dict(row.get("metadata_json") or {})
                    meta["recoverable_error"] = recoverable_error
                    row["metadata_json"] = meta
                    row["updated_at"] = datetime.now(UTC)

    def inspect_latest_summary(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        current_case_revision: int,
        current_ruleset_version: str,
    ) -> WorkflowCheckpointRecord | None:
        """Return latest authorized workflow checkpoint summary with staleness detection."""
        row: dict[str, Any] | None = None
        if self._use_postgres:
            with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
                with least_privilege_rls_transaction(
                    conn,
                    user_id=principal.user_id,
                    role_claim="authenticated",
                    app_role=principal.role.value,
                ) as cur:
                    if self._has_pg_table(cur):
                        cur.execute(
                            """
                            SELECT * FROM public.workflow_checkpoints
                            WHERE case_id = %s AND checkpoint_ns = ''
                            ORDER BY created_at DESC LIMIT 1
                            """,
                            (case_id,),
                        )
                        fetched = cur.fetchone()
                        if fetched is not None:
                            row = dict(fetched)
        elif self._settings.is_dev_memory_repository_active:
            with _DEV_CHECKPOINT_STORE._lock:
                bucket = _DEV_CHECKPOINT_STORE.rows.get((case_id, ""), {})
                if bucket:
                    cand = list(bucket.values())[-1]
                    if cand["owner_user_id"] == principal.user_id:
                        row = cand

        if row is None:
            return None

        cp_obj = self._decode_typed(dict(row["checkpoint_json"]))
        meta_obj = dict(row.get("metadata_json") or {})
        raw_writes = list(row.get("writes_json") or [])
        pending_int: dict[str, Any] | None = None
        for w in raw_writes:
            if w.get("channel") == "__interrupt__":
                dec = self._decode_typed(dict(w["value"]))
                if isinstance(dec, list) and dec:
                    val = getattr(dec[0], "value", dec[0])
                    if isinstance(val, dict):
                        pending_int = val
                elif isinstance(dec, dict):
                    pending_int = dec

        cp_rev = int(row.get("case_revision") or 0)
        cp_rs = str(row.get("ruleset_version") or "1.0.0-synthetic")
        stale = False
        stale_reason = None
        if cp_rev != current_case_revision:
            stale = True
            stale_reason = (
                f"Case progressed from checkpoint rev {cp_rev} to rev {current_case_revision} "
                "(facts, documents, or rules updated externally)."
            )
        elif cp_rs != current_ruleset_version:
            stale = True
            stale_reason = (
                f"Ruleset version changed ({cp_rs} -> {current_ruleset_version}); "
                "re-evaluation required."
            )

        chan_vals = cp_obj.get("channel_values", {}) if isinstance(cp_obj, dict) else {}
        next_nodes = list(chan_vals.get("next_nodes") or []) if isinstance(chan_vals, dict) else []

        return WorkflowCheckpointRecord(
            checkpoint_id=str(row["checkpoint_id"]),
            thread_id=str(row["thread_id"]),
            case_id=str(row["case_id"]),
            owner_user_id=str(row["owner_user_id"]),
            schema_version=str(row.get("schema_version") or "regready_lg_v1"),
            workflow_name=str(row.get("workflow_name") or "regready_case_navigator"),
            workflow_status=("stale_checkpoint" if stale else str(row["workflow_status"])),
            case_revision=cp_rev,
            ruleset_version=cp_rs,
            pending_interrupt=pending_int,
            next_nodes=next_nodes,
            stale=stale,
            stale_reason=stale_reason,
            recoverable_error=meta_obj.get("recoverable_error"),
            updated_at=row.get("updated_at") or datetime.now(UTC),
        )
