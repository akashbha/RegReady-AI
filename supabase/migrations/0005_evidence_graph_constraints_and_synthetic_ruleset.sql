-- RegReady AI — Phase 2.5 EvidenceGraph Constraint Parity & Synthetic Ruleset Seed
-- Ensures every domain edge/node type and RULESET-SYN-2026 foreign key resolves cleanly.

ALTER TABLE public.evidence_edges
    ADD COLUMN IF NOT EXISTS external_from_id text,
    ADD COLUMN IF NOT EXISTS external_to_id text,
    ADD COLUMN IF NOT EXISTS case_revision integer NOT NULL DEFAULT 0 CHECK (case_revision >= 0);

ALTER TABLE public.evidence_edges
    DROP CONSTRAINT IF EXISTS evidence_edges_from_node_type_check,
    ADD CONSTRAINT evidence_edges_from_node_type_check CHECK (
        from_node_type IN (
            'fact_version',
            'document',
            'conversation_evidence',
            'source_clause',
            'rule_version',
            'rule_execution',
            'ledger_item',
            'path_delta',
            'readiness_output'
        )
    );

ALTER TABLE public.evidence_edges
    DROP CONSTRAINT IF EXISTS evidence_edges_to_node_type_check,
    ADD CONSTRAINT evidence_edges_to_node_type_check CHECK (
        to_node_type IN (
            'fact_version',
            'document',
            'conversation_evidence',
            'source_clause',
            'rule_version',
            'rule_execution',
            'ledger_item',
            'path_delta',
            'readiness_output'
        )
    );

ALTER TABLE public.evidence_edges
    DROP CONSTRAINT IF EXISTS evidence_edges_relationship_type_check,
    ADD CONSTRAINT evidence_edges_relationship_type_check CHECK (
        relationship_type IN (
            'supports',
            'contradicts',
            'cites',
            'evaluates',
            'derives',
            'invalidates',
            'triggers'
        )
    );

ALTER TABLE public.conversation_turns
    ADD COLUMN IF NOT EXISTS external_turn_id text;

-- Seed the canonical synthetic ruleset explicitly tagged synthetic_dev
INSERT INTO public.rulesets (
    id,
    ruleset_code,
    version_label,
    journey_code,
    is_synthetic,
    environment_classification,
    schema_version,
    review_status,
    rule_manifest_json
)
VALUES (
    '00000000-0000-4000-8000-202600000001'::uuid,
    'RULESET-SYN-2026',
    '1.0.0-synthetic',
    'SYNTHETIC-MSME-REG-2026',
    true,
    'synthetic_dev',
    '2.0.0',
    'active',
    '{"is_synthetic": true, "journey_id": "SYNTHETIC-MSME-REG-2026"}'::jsonb
)
ON CONFLICT (ruleset_code, version_label) DO NOTHING;
