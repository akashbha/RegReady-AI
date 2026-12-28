-- Phase 7.2: Human Voice Research & Recording Portal (Forward-Only Staged Migration)
-- Migrations 0001-0009 remain completely unmodified.
-- DO NOT apply to hosted/production databases without explicit approval.

CREATE TABLE IF NOT EXISTS public.voice_research_participants (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    speaker_label text NOT NULL UNIQUE CHECK (speaker_label ~ '^SPK-[A-Za-z0-9_-]{1,28}$'),
    split text NOT NULL CHECK (split IN ('dev', 'held_out')),
    language_codes jsonb NOT NULL DEFAULT '[]'::jsonb,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'withdrawn')),
    created_by uuid REFERENCES public.user_profiles(id),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    withdrawn_at timestamptz
);

CREATE TABLE IF NOT EXISTS public.voice_research_invitations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    participant_id uuid NOT NULL REFERENCES public.voice_research_participants(id) ON DELETE CASCADE,
    token_hash text NOT NULL UNIQUE CHECK (token_hash ~ '^[a-f0-9]{64}$'),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    created_by uuid REFERENCES public.user_profiles(id),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE TABLE IF NOT EXISTS public.voice_research_consents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    participant_id uuid NOT NULL REFERENCES public.voice_research_participants(id) ON DELETE CASCADE,
    age_18_plus boolean NOT NULL CHECK (age_18_plus = true),
    voluntary boolean NOT NULL CHECK (voluntary = true),
    usage_understood boolean NOT NULL CHECK (usage_understood = true),
    external_ai_disclosure boolean NOT NULL CHECK (external_ai_disclosure = true),
    fictional_data_only boolean NOT NULL CHECK (fictional_data_only = true),
    withdrawal_understood boolean NOT NULL CHECK (withdrawal_understood = true),
    policy_version text NOT NULL DEFAULT 'phase7.2-v1',
    recorded_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

CREATE TABLE IF NOT EXISTS public.voice_research_assignments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    participant_id uuid NOT NULL REFERENCES public.voice_research_participants(id) ON DELETE CASCADE,
    utterance_id text NOT NULL,
    split text NOT NULL CHECK (split IN ('dev', 'held_out')),
    language_code text NOT NULL CHECK (language_code IN ('en-IN', 'hi-IN', 'kn-IN')),
    acoustic_condition text NOT NULL CHECK (acoustic_condition IN ('quiet', 'naturally_noisy')),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'submitted', 're_record_requested', 'withdrawn')),
    created_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    UNIQUE (participant_id, utterance_id)
);

CREATE TABLE IF NOT EXISTS public.voice_research_recordings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    assignment_id uuid NOT NULL REFERENCES public.voice_research_assignments(id) ON DELETE CASCADE,
    participant_id uuid NOT NULL REFERENCES public.voice_research_participants(id) ON DELETE CASCADE,
    idempotency_key text NOT NULL,
    storage_bucket text NOT NULL CHECK (storage_bucket = 'msme-documents'),
    storage_path text NOT NULL,
    mime_type text NOT NULL,
    byte_size integer NOT NULL CHECK (byte_size > 0 AND byte_size <= 5242880),
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    duration_seconds double precision NOT NULL CHECK (duration_seconds > 0 AND duration_seconds <= 30.0),
    sample_rate_hz integer NOT NULL CHECK (sample_rate_hz > 0),
    channels integer NOT NULL CHECK (channels > 0),
    rms_energy double precision NOT NULL CHECK (rms_energy >= 0),
    validation_status text NOT NULL DEFAULT 'valid' CHECK (validation_status IN ('valid', 'rejected')),
    uploaded_at timestamptz NOT NULL DEFAULT timezone('utc', now()),
    deleted_at timestamptz,
    UNIQUE (assignment_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS public.voice_research_withdrawals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    participant_id uuid NOT NULL REFERENCES public.voice_research_participants(id) ON DELETE CASCADE,
    reason_code text NOT NULL DEFAULT 'participant_requested',
    initiated_by text NOT NULL CHECK (initiated_by IN ('participant', 'admin')),
    audio_objects_deleted integer NOT NULL DEFAULT 0,
    recorded_at timestamptz NOT NULL DEFAULT timezone('utc', now())
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_vr_invitations_participant ON public.voice_research_invitations(participant_id);
CREATE INDEX IF NOT EXISTS idx_vr_assignments_participant ON public.voice_research_assignments(participant_id);
CREATE INDEX IF NOT EXISTS idx_vr_recordings_participant ON public.voice_research_recordings(participant_id);

-- Strict Row-Level Security (admin-only direct table access; volunteers mediated by FastAPI token auth)
ALTER TABLE public.voice_research_participants ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.voice_research_invitations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.voice_research_consents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.voice_research_assignments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.voice_research_recordings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.voice_research_withdrawals ENABLE ROW LEVEL SECURITY;

DO $$
DECLARE
    tbl text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'voice_research_participants',
        'voice_research_invitations',
        'voice_research_consents',
        'voice_research_assignments',
        'voice_research_recordings',
        'voice_research_withdrawals'
    ] LOOP
        EXECUTE format('REVOKE ALL ON TABLE public.%I FROM PUBLIC, anon, authenticated', tbl);
        EXECUTE format('GRANT SELECT, INSERT, UPDATE ON TABLE public.%I TO regready_app_runtime', tbl);
        EXECUTE format(
            'CREATE POLICY %I ON public.%I FOR ALL USING (public.current_user_role() = ''admin'') '
            'WITH CHECK (public.current_user_role() = ''admin'')',
            tbl || '_admin_all',
            tbl
        );
    END LOOP;
END $$;
