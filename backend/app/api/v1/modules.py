"""Phase 1/7 module registry, language catalog, manifest, and guarded Evaluation APIs."""

import json
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings, get_settings
from app.core.exceptions import DomainValidationError, UnauthorizedActionError
from app.core.security import (
    AuthPrincipal,
    UserRole,
    get_optional_principal,
    require_roles,
)
from app.modules.evaluation_harness import EvaluationDashboardResponse, EvaluationRunRecord
from app.modules.evaluation_harness.runner import (
    ALL_PHASE7_SUITES,
    export_evaluation_run_csv,
    run_unified_phase7_evaluation,
)
from app.modules.knowledge_engine import SourceManifestEntry
from app.modules.readiness_pack import SYNTHETIC_WATERMARK_TEXT
from app.modules.registry import CORE_MODULES_CATALOG, ModuleStatusEntry
from app.modules.vaani_engine import SUPPORTED_LANGUAGES, LanguageOption
from app.orchestration import WORKFLOW_NODE_ORDER
from app.repositories import get_case_repository

router = APIRouter(tags=["platform"])

OptionalPrincipalDep = Annotated[AuthPrincipal | None, Depends(get_optional_principal)]
ReviewerOrAdminDep = Annotated[
    AuthPrincipal,
    Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN)),
]
AdminDep = Annotated[AuthPrincipal, Depends(require_roles(UserRole.ADMIN))]
SettingsDep = Annotated[Settings, Depends(get_settings)]

_BENCH_DIR = Path(__file__).resolve().parents[3] / "benchmarks"
_HUMAN_MANIFEST = _BENCH_DIR / "human_benchmark_manifest.json"


def _inspect_human_voice_cohort() -> tuple[int, str]:
    """Return actual private consenting human recording count & status (never fabricated)."""
    if not _HUMAN_MANIFEST.is_file():
        return 0, "pending_consenting_speakers"
    try:
        raw = json.loads(_HUMAN_MANIFEST.read_text(encoding="utf-8"))
        count = sum(
            1 for item in raw.get("utterances", []) if item.get("audio_origin") == "human_recorded"
        )
        return count, ("completed" if count > 0 else "pending_consenting_speakers")
    except Exception:
        return 0, "pending_consenting_speakers"


class SystemManifestResponse(BaseModel):
    """Governance and architectural capabilities manifest."""

    phase: str
    watermark_text: str
    workflow_nodes: list[str]
    modules: list[ModuleStatusEntry]
    source_manifest: list[SourceManifestEntry]


class ExecuteEvaluationRequest(BaseModel):
    """Strict admin-only payload triggering bounded deterministic Phase 7 suites."""

    model_config = ConfigDict(extra="forbid")

    run_label: str | None = Field(default=None, max_length=140)
    suites: list[str] | None = Field(
        default=None,
        description=(
            "Subset of ('voice', 'regulatory', 'pathdelta', 'rag', "
            "'docintel', 'adversarial', 'e2e')."
        ),
    )


@router.get("/modules", response_model=list[ModuleStatusEntry])
async def list_core_modules() -> list[ModuleStatusEntry]:
    """List the 10 core domain modules and their honest states."""
    return list(CORE_MODULES_CATALOG)


@router.get("/languages", response_model=list[LanguageOption])
async def list_supported_languages() -> list[LanguageOption]:
    """Return supported Indian languages for VaaniEngine UI and speech intake."""
    return list(SUPPORTED_LANGUAGES)


@router.get("/system/manifest", response_model=SystemManifestResponse)
async def get_system_manifest(settings: SettingsDep) -> SystemManifestResponse:
    """Expose workflow boundaries, module status, and source manifest."""
    sources = [
        SourceManifestEntry(
            source_code="PENDING-ORG-JOURNEY",
            title="Organizer-Prescribed MSME Regulatory Journey Specification",
            issuing_authority="EY Techathon 7.0 / Designated Official Authority",
            version_label="pending",
            is_synthetic=False,
            ingestion_status=(
                "confirmed" if settings.organizer_journey_confirmed else "awaiting_confirmation"
            ),
        ),
        SourceManifestEntry(
            source_code="SYNTHETIC-MSME-REG-2026",
            title="Synthetic Prototype MSME Registration & Inspection Fixture (Dev Only)",
            issuing_authority="RegReady AI Synthetic Fixture Authority (Non-Official)",
            version_label="0.1.0-synthetic",
            is_synthetic=True,
            ingestion_status="active_dev_only",
        ),
    ]
    return SystemManifestResponse(
        phase="phase_7_evaluation",
        watermark_text=SYNTHETIC_WATERMARK_TEXT,
        workflow_nodes=list(WORKFLOW_NODE_ORDER),
        modules=list(CORE_MODULES_CATALOG),
        source_manifest=sources,
    )


@router.get("/evaluation/runs", response_model=EvaluationDashboardResponse)
async def list_evaluation_runs(
    principal: OptionalPrincipalDep,
    settings: SettingsDep,
) -> EvaluationDashboardResponse:
    """Return persisted authorized Phase 7 evaluation runs (or unauthenticated public empty notice).

    - Unauthenticated requests receive an empty status notice (never exposing run data).
    - MSME applicants receive HTTP 403 Forbidden (role-restricted to Reviewer/Admin).
    - Reviewers & Administrators receive genuine persisted runs from evaluation_runs.
    """
    human_count, human_status = _inspect_human_voice_cohort()
    if principal is None:
        return EvaluationDashboardResponse(
            metrics_available=False,
            organizer_journey_confirmed=bool(settings.organizer_journey_confirmed),
            human_voice_recordings_count=human_count,
            human_voice_evaluation_status=human_status,
            status_note=(
                "Authenticate with a Reviewer or Administrator account to inspect observed Phase 7 "
                "evaluation runs. Synthetic or fabricated metrics are strictly disabled."
            ),
            runs=[],
        )

    if principal.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
        raise UnauthorizedActionError(
            "Detailed evaluation runs and benchmark artifacts are restricted to Reviewer and "
            "Administrator roles."
        )

    repo = get_case_repository(settings)
    runs = repo.list_evaluation_runs(principal=principal, limit=25)
    return EvaluationDashboardResponse(
        metrics_available=bool(runs),
        organizer_journey_confirmed=bool(settings.organizer_journey_confirmed),
        human_voice_recordings_count=human_count,
        human_voice_evaluation_status=human_status,
        status_note=(
            f"{len(runs)} persisted Phase 7 evaluation run(s) loaded for {principal.role.value} "
            "inspection (SYNTHETIC-MSME-REG-2026)."
            if runs
            else "No persisted evaluation runs recorded in this repository yet."
        ),
        runs=runs,
    )


@router.get("/evaluation/runs/{run_id}", response_model=EvaluationRunRecord)
async def get_evaluation_run_detail(
    run_id: str,
    principal: ReviewerOrAdminDep,
    settings: SettingsDep,
) -> EvaluationRunRecord:
    """Return one persisted evaluation run including per-case outcomes (Reviewer/Admin only)."""
    repo = get_case_repository(settings)
    return repo.get_evaluation_run(run_id, principal=principal)


@router.get("/evaluation/runs/{run_id}/export")
async def export_evaluation_run_report(
    run_id: str,
    principal: ReviewerOrAdminDep,
    settings: SettingsDep,
    export_format: Annotated[Literal["json", "csv"], Query(alias="format")] = "json",
) -> Response:
    """Download a sanitized JSON or CSV benchmark artifact for one persisted run."""
    repo = get_case_repository(settings)
    run = repo.get_evaluation_run(run_id, principal=principal)
    if export_format == "csv":
        csv_body = export_evaluation_run_csv(run)
        return Response(
            content=csv_body,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="regready-eval-{run.run_id}.csv"',
                "Cache-Control": "no-store",
            },
        )
    json_body = json.dumps(run.model_dump(mode="json"), indent=2, ensure_ascii=False)
    return Response(
        content=json_body,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="regready-eval-{run.run_id}.json"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/evaluation/runs/execute", response_model=EvaluationRunRecord, status_code=201)
async def execute_evaluation_run(
    payload: ExecuteEvaluationRequest,
    principal: AdminDep,
    settings: SettingsDep,
) -> EvaluationRunRecord:
    """Execute bounded deterministic Phase 7 benchmark suites & persist append-only (Admin only)."""
    if payload.suites is not None:
        bad = [s for s in payload.suites if s not in ALL_PHASE7_SUITES]
        if bad:
            raise DomainValidationError(
                f"Unknown evaluation suite(s): {', '.join(bad)}.",
                code="invalid_evaluation_suite",
            )
    run = await run_unified_phase7_evaluation(
        suites=payload.suites,
        live=False,
        run_label=payload.run_label,
        settings=settings,
        triggered_by=principal.user_id,
    )
    repo = get_case_repository(settings)
    return repo.save_evaluation_run(run, principal=principal)
