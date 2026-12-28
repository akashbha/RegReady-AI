"""Top-level v1 API router."""

from fastapi import APIRouter

from app.api.v1.cases import router as cases_router
from app.api.v1.health import router as health_router
from app.api.v1.knowledge import router as knowledge_router
from app.api.v1.modules import router as modules_router
from app.api.v1.reviewer import router as reviewer_router
from app.api.v1.voice import router as voice_router
from app.api.v1.voice_research import router as voice_research_router
from app.api.v1.workflow import router as workflow_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health_router)
api_v1_router.include_router(modules_router)
api_v1_router.include_router(cases_router)
api_v1_router.include_router(reviewer_router)
api_v1_router.include_router(voice_router)
api_v1_router.include_router(voice_research_router)
api_v1_router.include_router(knowledge_router)
api_v1_router.include_router(workflow_router)
