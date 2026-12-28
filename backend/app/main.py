"""FastAPI application entry point for RegReady AI."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.security import SecurityHeadersMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved = settings or get_settings()

    app = FastAPI(
        title=resolved.app_name,
        version=resolved.app_version,
        description=(
            "Multilingual, voice-first Government Interface Navigator prototype "
            "for EY Techathon 7.0. Does not perform real government submissions."
        ),
        docs_url="/docs" if resolved.app_env != "production" else None,
        redoc_url="/redoc" if resolved.app_env != "production" else None,
    )

    app.state.settings = resolved
    app.state.speech_adapter = SarvamSpeechAdapter(resolved)
    app.state.llm_adapter = ConfigurableLLMAdapter(resolved)

    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-Invitation-Token"],
    )

    register_exception_handlers(app)
    app.include_router(api_v1_router)
    return app


app = create_app()
