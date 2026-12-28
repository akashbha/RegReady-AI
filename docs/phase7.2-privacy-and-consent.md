# RegReady AI — Phase 7.2 Privacy & Consent Policy

- **Purpose:** Evaluate multilingual speech recognition (`en-IN`, `hi-IN`, `kn-IN`, Hinglish, Kanglish) on fictional MSME scenarios (`SYNTHETIC-MSME-REG-2026`).
- **Explicit Consent:** Six independent un-checked confirmations are enforced server-side (`age_18_plus`, `voluntary`, `usage_understood`, `external_ai_disclosure`, `fictional_data_only`, `withdrawal_understood`).
- **No Personal Data:** Only anonymous `SPK-*` identifiers are used; Aadhaar/PAN patterns are rejected automatically.
- **External Processing:** Approved external providers (Sarvam AI STT and configured LLM) may process audio/transcripts only when an administrator initiates evaluation.
- **Storage & Retention:** Recordings are isolated in private storage with server-generated paths; raw audio, consent records, and invitation tokens are never committed to Git. No unapproved institutional retention period is claimed.
- **Withdrawal & Deletion:** Participants or admins can withdraw at any time via `/api/v1/voice-research/withdraw`, deleting stored audio blobs and revoking active invitations.
