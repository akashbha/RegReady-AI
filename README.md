# RegReady AI — EY Techathon 7.0 ("AI for Every Business")

> **Prototype Disclaimer**: RegReady AI is an educational and hackathon prototype Government Interface Navigator. It **never** performs real government submissions and **never** issues official compliance certifications or eligibility approvals. Until the organizer-prescribed MSME regulatory journey is confirmed, all fixtures and rule placeholders are explicitly tagged `SYNTHETIC_DEV_FIXTURE`.

## Architecture Overview

- **Frontend**: React, TypeScript, Vite, Tailwind CSS, shadcn/ui component primitives (`frontend/`).
- **Backend**: Python FastAPI, Pydantic v2, modular domain packages, LangGraph orchestration boundary (`backend/`).
- **Database & Storage**: Supabase PostgreSQL, Auth, Private Storage, and `pgvector` (`supabase/migrations/`).
- **Speech & LLM**: Replaceable provider adapters for Sarvam STT/TTS and configurable LLM structured extraction.
- **Verification**: Pytest (`backend/tests/`), TypeScript + Vite build, and Playwright E2E (`frontend/tests/`).

## Documentation (Phase 0–6)

- [System Architecture](docs/architecture.md)
- [Phase 6 AuthorityBridge & Human-in-the-Loop Specification](docs/phase6-authoritybridge-specification.md)
- [Phase 6 Reviewer Workflow & Security Test Plan](docs/phase6-reviewer-workflow-test-plan.md)
- [Phase 6 Verification Report](docs/phase6-verification-report.md)
- [Phase 5 Bounded LangGraph Workflow Specification](docs/phase5-workflow-specification.md)
- [Phase 5 Readiness PDF Artifact Specification](docs/phase5-artifact-specification.md)
- [Phase 5 Test Plan](docs/phase5-test-plan.md)
- [Phase 5 Verification Report](docs/phase5-verification-report.md)
- [Migration `0006` Review & Verification Report](docs/migration-0006-review-report.md)
- [Knowledge Engine & Hybrid RAG Specification](docs/knowledge-engine-specification.md)
- [SourceVault Governance Specification](docs/source-governance-specification.md)
- [DocIntel & Conflict-to-Voice Specification](docs/document-intelligence-specification.md)
- [Retrieval Evaluation Methodology](docs/retrieval-evaluation-methodology.md)
- [Phase 4 Test Plan](docs/phase4-test-plan.md)
- [Phase 4 Stage A–C Verification Report](docs/phase4-verification-report.md)
- [Phase 2.5 Stage A Verification Report (Live PostgreSQL Persistence & Auth/RLS)](docs/phase2.5-verification-report.md)
- [Voice Engine & Audio Specification](docs/voice-engine-specification.md)
- [LLM Extraction Contract](docs/llm-extraction-contract.md)
- [Multilingual Test Plan](docs/multilingual-test-plan.md)
- [Voice Benchmark Methodology](docs/voice-benchmark-methodology.md)
- [Phase 3 Verification Report](docs/phase3-verification-report.md)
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
- [Phase 7 Evaluation Methodology](docs/phase7-evaluation-methodology.md)
- [Phase 7 Dataset Manifest](docs/phase7-dataset-manifest.md)
- [Phase 7 Human Recording Guide](docs/phase7-human-recording-guide.md)
- [Phase 7 Human Recording Collection Plan](docs/phase7-human-recording-collection-plan.md)
- [Phase 7.2 Voice Research Portal](docs/phase7.2-voice-research-portal.md)
- [Phase 7 Benchmark Results](docs/phase7-benchmark-results.md)
- [Phase 7 Adversarial Results](docs/phase7-adversarial-results.md)
- [Phase 7 Verification Report](docs/phase7-verification-report.md)

## Local Development (Phase 1–4)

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

### 3. Tests & Benchmarks
```powershell
# Backend offline deterministic lint + unit/integration tests
cd backend
.\.venv\Scripts\ruff check app tests scripts
.\.venv\Scripts\pytest tests --ignore=tests/live --ignore=tests/db_integration -q

# Migration dry-run & apply (PostgreSQL TLS connection via DATABASE_URL)
cd backend
.\.venv\Scripts\python scripts\db_migrate.py --dry-run
.\.venv\Scripts\python scripts\db_migrate.py --apply

# Opt-in live provider + Supabase persistence/Storage/RAG integration tests
.\.venv\Scripts\pytest tests/live -v -s

# Voice benchmark runner (TTS test fixtures kept strictly distinct from human audio)
.\.venv\Scripts\python scripts\run_voice_benchmark.py --generate-tts --balanced --limit 20 --sleep 4.5

# Stage C Retrieval (Keyword vs Vector vs Hybrid RRF) & DocIntel evaluation runner
.\.venv\Scripts\python scripts\run_retrieval_eval.py --live

# Frontend typecheck, build & Playwright E2E
cd frontend
npm run typecheck
npm run build
npx playwright test
```
