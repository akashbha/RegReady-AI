-- RegReady AI — Synthetic Development Fixture Seed (NON-OFFICIAL)
-- WARNING: Explicitly synthetic placeholder data for local Phase 1/2 verification only.
-- Never deploy as official regulatory requirements.

INSERT INTO public.regulatory_sources (
    source_code,
    title,
    issuing_authority,
    jurisdiction,
    document_url,
    version_label,
    is_synthetic,
    checksum_sha256,
    ingestion_status
)
VALUES (
    'SYNTHETIC-MSME-REG-2026',
    'Synthetic Prototype MSME Registration & Inspection Fixture (Development Only)',
    'RegReady AI Synthetic Fixture Authority (Non-Official)',
    'Synthetic-IN',
    NULL,
    '0.1.0-synthetic',
    true,
    'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    'pending'
)
ON CONFLICT (source_code, version_label) DO NOTHING;
