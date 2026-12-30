# Phase 7.3C.1 — canonical synthetic manifest source

Apply this change on top of the existing Phase 7.3C.1 local changes, including
the Step 3A removal of PostgreSQL's bare-clause citation fallback. Do not deploy
this change alone while that fallback remains.

This change does not modify benchmark fixtures, historical artifacts, rules, thresholds,
migrations or the older RAG source. The deterministic workflow uses an exact binding
for RULESET-SYN-2026 v1.0.0:

- Journey: SYNTHETIC-MSME-REG-2026 (1.0.0-synthetic)
- Deterministic source reference: SYNTHETIC-DOC-MANIFESTO-2026 (Non-Official Fixture)
- SourceVault source code: SYNTHETIC-DOC-MANIFESTO-2026
- SourceVault version: 1.0.0-synthetic
- Environment / permitted use: synthetic_dev
- Canonical clause text: SYNTHETIC_SOURCE_CLAUSES in synthetic_journey

Each qualifying passage must be active, source-owned, versioned, uniquely identified,
and match the complete canonical clause text and stored clause hash. The legacy
SYNTHETIC-MSME-REG-2026 document remains a distinct knowledge fixture; it cannot
satisfy readiness requirements by sharing a clause reference. An absent or incomplete
canonical source causes the LangGraph readiness flow to abstain when required
citations are missing. The synthetic source does not represent an official regulation.

## Provisioning (explicit, no automatic hosted writes)

The in-memory test helper `seed_synthetic_manifest_source_if_missing` registers,
reviews and activates the canonical raw-text fixture idempotently. It never
overwrites or reactivates an existing source. The existing legacy seeder is unchanged.

For a governed runtime source library, an authorized admin/reviewer can open
**Source library → SourceVault governed sources → Canonical deterministic manifest**
and choose **Register canonical draft**. This calls the authenticated
`POST /api/v1/sources/canonical-manifest/draft` endpoint with no client-supplied
regulatory content. It creates only a draft from the built-in manifest, with zero
embedding calls. An existing compatible draft/reviewed/active source is reused;
an incompatible record is rejected without mutation. Inspect the seven clauses,
then explicitly approve and activate using the normal governance controls. The
service also rejects incomplete or altered canonical clauses during approval and
activation. No schema migration is necessary.

For an API/manual import instead, export the exact source text locally from the backend directory:

```powershell
python -c "from app.modules.knowledge_engine.manifest_citations import manifest_source_text; print(manifest_source_text())"
```

Use the source code and version above, title "Synthetic Deterministic Rule Manifest
(Non-Official Fixture)", issuing authority "RegReady Synthetic Fixture Board
(NOT GOVT)", and the exported raw text. Use `generate_embeddings=false` on the
existing authenticated ingestion API to avoid paid embedding calls. The exact
lookup does not need embeddings. Keep the legacy document and all previous
versions in place. Do not create another source if the canonical identity already
exists; inspect and use the regular governance workflow instead.

This source must be provisioned before expecting the formerly legacy-grounded
LangGraph synthetic journey to return ready-for-mock results. Do not provision
anything in a hosted database without authorization. Historical packs are not
rewritten. The separate SourceVault general-RAG and reviewer multi-source
citation selection paths still require their own qualified citation audit.
