# RegReady AI — EY Techathon 7.0 ("AI for Every Business")

> **Prototype Disclaimer**: RegReady AI is an educational and hackathon prototype Government Interface Navigator. It **never** performs real government submissions and **never** issues official compliance certifications or eligibility approvals. Until the organizer-prescribed MSME regulatory journey is confirmed, all fixtures and rule placeholders are explicitly tagged `SYNTHETIC_DEV_FIXTURE`.

## Architecture Overview

- **Frontend**: React, TypeScript, Vite, Tailwind CSS, shadcn/ui component primitives (`frontend/`).
- **Backend**: Python FastAPI, Pydantic v2, modular domain packages, LangGraph orchestration boundary (`backend/`).
- **Database & Storage**: Supabase PostgreSQL, Auth, Private Storage, and `pgvector` (`supabase/migrations/`).
- **Speech & LLM**: Replaceable provider adapters for Sarvam STT/TTS and configurable LLM structured extraction.
- **Verification**: Pytest (`backend/tests/`), TypeScript + Vite build, and Playwright E2E (`frontend/tests/`).

## Documentation (Phase 0–2)

- [System Architecture](docs/architecture.md)
- [Rules Engine & PathDelta Specification](docs/rules-engine-specification.md)
- [Synthetic Journey Specification (`SYNTHETIC-MSME-REG-2026`)](docs/synthetic-journey-specification.md)
- [Requirements Traceability Matrix](docs/requirements-traceability.md)
- [Database Schema Design](docs/database-schema.md)
- [Regulatory Source Manifest](docs/source-manifest.md)
- [Threat Model & Security Architecture](docs/threat-model.md)
- [Design System](docs/design-system.md)
- [Phase 2 Test Plan](docs/phase2-test-plan.md)
- [Phase 2 Verification Report](docs/phase2-verification-report.md)
- [Development Backlog & Implementation Tracker](docs/implementation-tracker.md)

## Local Development (Phase 1 Baseline)

### 1. Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```powershell
cd frontend
npm install
npm run dev
```

### 3. Tests
```powershell
# Backend tests
cd backend
.\.venv\Scripts\python -m pytest

# Frontend typecheck, build & Playwright E2E
cd frontend
npm run typecheck
npm run build
npx playwright test
```
