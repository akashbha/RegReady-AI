"""Phase 1 module registry, language catalog, manifest, and guarded RBAC endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.core.security import AuthPrincipal, UserRole, require_roles
from app.modules.evaluation_harness import EvaluationDashboardResponse
from app.modules.knowledge_engine import SourceManifestEntry
from app.modules.readiness_pack import SYNTHETIC_WATERMARK_TEXT
from app.modules.registry import CORE_MODULES_CATALOG, ModuleStatusEntry
from app.modules.vaani_engine import SUPPORTED_LANGUAGES, LanguageOption
from app.orchestration import WORKFLOW_NODE_ORDER

router = APIRouter(tags=["platform"])
ReviewerOrAdminPrincipal = Annotated[
    AuthPrincipal, Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN))
]


class SystemManifestResponse(BaseModel):
    """Governance and Phase 1 architectural capabilities manifest."""

    phase: str
    watermark_text: str
    workflow_nodes: list[str]
    modules: list[ModuleStatusEntry]
    source_manifest: list[SourceManifestEntry]


class ReviewerQueuePreview(BaseModel):
    """Role-restricted reviewer escalation queue preview."""

    actor_user_id: str
    actor_role: str
    items: list[dict[str, str]]
    note: str


@router.get("/modules", response_model=list[ModuleStatusEntry])
async def list_core_modules() -> list[ModuleStatusEntry]:
    """List the 10 core domain modules and their honest Phase 1 states."""
    return list(CORE_MODULES_CATALOG)


@router.get("/languages", response_model=list[LanguageOption])
async def list_supported_languages() -> list[LanguageOption]:
    """Return supported Indian languages for VaaniEngine UI and speech intake."""
    return list(SUPPORTED_LANGUAGES)


@router.get("/system/manifest", response_model=SystemManifestResponse)
async def get_system_manifest(
    settings: Annotated[Settings, Depends(get_settings)],
) -> SystemManifestResponse:
    """Expose Phase 1 workflow boundaries, module status, and source manifest."""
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
            ingestion_status="planned_phase_2",
        ),
    ]
    return SystemManifestResponse(
        phase="phase_1_foundation",
        watermark_text=SYNTHETIC_WATERMARK_TEXT,
        workflow_nodes=list(WORKFLOW_NODE_ORDER),
        modules=list(CORE_MODULES_CATALOG),
        source_manifest=sources,
    )


@router.get("/evaluation/runs", response_model=EvaluationDashboardResponse)
async def list_evaluation_runs() -> EvaluationDashboardResponse:
    """Return observed evaluation runs (strictly empty until Phase 7 executes real tests)."""
    return EvaluationDashboardResponse()


@router.get("/reviewer/queue", response_model=ReviewerQueuePreview)
async def reviewer_escalation_queue(
    principal: ReviewerOrAdminPrincipal,
) -> ReviewerQueuePreview:
    """Role-restricted endpoint verifying fail-closed auth and RBAC in Phase 1."""
    return ReviewerQueuePreview(
        actor_user_id=principal.user_id,
        actor_role=principal.role.value,
        items=[],
        note="Reviewer escalation persistence activates in Phase 6.",
    )
