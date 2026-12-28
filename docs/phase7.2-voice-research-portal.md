# RegReady AI — Phase 7.2 Human Voice Research Portal

**Routes:** `/research/voice`, `/research/voice/session`, `/research/voice/complete`, `/admin/voice-research`  
**Status:** Implemented and verified locally with mocked audio; **0 genuine consenting human recordings collected** (`pending_consenting_speakers`).  
**Scope:** `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED=false`). No public deployment; Phase 8 not started.

## Architecture
- **Canonical Prompt Source:** `backend/benchmarks/human_recording_kit/scripted_prompts.json` (`66` prompts: `52` `dev`, `14` `held_out`). Loaded via `app/modules/evaluation_harness/human_prompts.py`.
- **Database Migration (Staged, Not Remotely Applied):** `supabase/migrations/0010_phase72_voice_research_portal.sql` (6 RLS-enabled tables, admin-only policies, `regready_app_runtime` grants). Migrations `0001`–`0009` remain untouched.
- **Backend API (`backend/app/api/v1/voice_research.py`):** Token-hashed expiring/revocable invitations (`X-Invitation-Token`), 6-checkbox explicit consent gate, idempotent `validate_audio_upload()` recording intake (zero paid provider calls on upload), participant withdrawal & deletion, and admin-only evaluation delegation to `evaluate_human_recorded_cohort()`.
- **Frontend UI:** Mobile-first `VoiceResearchPortalPage.tsx` and admin `AdminVoiceResearchPage.tsx` using the forest-green/ivory design system.
