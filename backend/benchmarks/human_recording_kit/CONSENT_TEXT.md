# RegReady AI — Consenting Adult Participant Voice Recording Consent Notice

> **Purpose**: This consent notice governs voluntary speech recordings contributed exclusively for evaluating RegReady AI (`SYNTHETIC-MSME-REG-2026` prototype) under Phase 7 Speech & Extraction Benchmarking.

## 1. Voluntary Participation & Fictional Scripts Only
1. Participation is **strictly voluntary**. You may decline or withdraw at any time without consequence, and request deletion of your recordings and consent record prior to dataset freeze.
2. You confirm that you are **18 years of age or older**.
3. You agree to read **only the provided fictional synthetic MSME scripts** (`SYNTHETIC-MSME-REG-2026`). You will **NOT** speak your real legal name, business name, Aadhaar number, PAN number, GSTIN, bank account, phone number, home address, or any confidential commercial data.

## 2. AI Processing & Third-Party Disclosure
- Recordings registered via this kit may be transmitted to and transcribed/analyzed by **Sarvam AI** (speech-to-text, e.g., `saaras:v4`) and configured **LLM extraction providers** (e.g., Google Gemini) solely inside our authorized development test harness.
- Recordings are **never** submitted to government portals and are never used to determine real-world legal eligibility.

## 3. Privacy & Anonymization
- Each speaker is assigned an anonymous code (`SPK-01` through `SPK-12`).
- Audio files (`backend/benchmarks/human_audio/`), signed consent records (`backend/benchmarks/human_consent_records/`), and local speaker manifests (`backend/benchmarks/human_benchmark_manifest.json`) are **excluded from Git (`gitignore`)** and stored privately offline.
- Only aggregate, anonymized evaluation metrics (WER, CER, fact accuracy, latency, and redacted error snippets) are published in Phase 7 reports.

## 4. Participant Confirmation Template (Store Offline Only)
- **Anonymous Speaker ID**: `SPK-__`
- **Consent Record ID**: `CONSENT-SPK-__-YYYYMMDD`
- **Date & Adult Age Confirmation (18+)**: `[ ] Confirmed`
- **Sarvam / LLM Processing Disclosure Acknowledged**: `[ ] Confirmed`
- **Strictly Fictional Script Confirmation (No Real PII/Aadhaar/PAN)**: `[ ] Confirmed`
