# RegReady AI — Phase 7 Consenting Human Voice Collection Plan

**Status:** `pending_consenting_speakers` (**0 recordings currently collected**)  
**Target Cohort:** ~**60** genuine recordings across **10–12** consenting adult volunteers (18+ years)  
**Prompt Source:** `backend/benchmarks/human_recording_kit/scripted_prompts.json` (`66` scripted prompts total)  
**Privacy Boundary:** Raw audio files (`human_audio/`), consent JSONs (`human_consent_records/`), and `human_benchmark_manifest.json` are gitignored in `.gitignore` and never committed or exported in public evaluation artifacts.

---

## 1. Speaker Allocation & Strict `dev` / `held_out` Isolation

To prevent speaker leakage across splits, each anonymized volunteer (`SPK-01` .. `SPK-12`) is assigned to **one split only** (`dev` or `held_out`). `collect_human_voice_sample.py` and `voice_suite.py` reject any speaker appearing in both splits.

| Speaker ID | Split | Primary Language(s) | Acoustic Condition | Assigned Prompt IDs (`5–6` per speaker) | Focus Areas |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `SPK-01` | `dev` | `en-IN` | Quiet | `VB-EN-01`, `VB-EN-02`, `VB-EN-03`, `VB-EN-04`, `VB-DATE-01` | Numbers (lakhs/crores), dates |
| `SPK-02` | `dev` | `en-IN` | Quiet + Natural Noise | `VB-EN-05`, `VB-EN-06`, `VB-EN-07`, `VB-EN-08`, `VB-DATE-02` | Negation, correction, noise |
| `SPK-03` | `dev` | `hi-IN` | Quiet | `VB-HI-01`, `VB-HI-02`, `VB-HI-03`, `VB-HI-04`, `VB-HI-05`, `VB-DATE-03` | Hindi numbers, sectors, dates |
| `SPK-04` | `dev` | `hi-IN` (`HING`) | Quiet + Natural Noise | `VB-HING-01`, `VB-HING-02`, `VB-HING-03`, `VB-HING-04`, `VB-HING-05`, `VB-HI-12` | Code-mixed Hinglish, noisy |
| `SPK-05` | `dev` | `kn-IN` | Quiet | `VB-KN-01`, `VB-KN-02`, `VB-KN-03`, `VB-KN-04`, `VB-KN-05`, `VB-DATE-05` | Kannada numbers, dates |
| `SPK-06` | `dev` | `kn-IN` (`KANG`) | Quiet + Natural Noise | `VB-KANG-01`, `VB-KANG-02`, `VB-KANG-03`, `VB-KANG-04`, `VB-KANG-05`, `VB-KN-08` | Code-mixed Kanglish, noisy |
| `SPK-07` | `dev` | `hi-IN` / `kn-IN` | Natural Noise | `VB-HI-06`, `VB-HI-07`, `VB-KN-06`, `VB-KN-07`, `VB-HING-06`, `VB-KANG-06` | Corrections, ambiguity |
| `SPK-08` | `dev` | `en-IN` / `hi-IN` | Quiet | `VB-EN-09`, `VB-EN-10`, `VB-HI-08`, `VB-HI-09`, `VB-DATE-04`, `VB-DATE-06` | Ambiguous dates & amounts |
| `SPK-09` | **`held_out`** | `en-IN` / `hi-IN` | Quiet + Natural Noise | `VB-HI-10`, `VB-HI-11`, `VB-HING-07`, `VB-HING-08`, `VB-HING-09` | Unseen speaker `held_out` |
| `SPK-10` | **`held_out`** | `hi-IN` (`HING`) | Quiet + Natural Noise | `VB-HING-10`, `VB-HING-11`, `VB-HING-12`, `VB-HING-13`, `VB-KN-09` | Unseen Hinglish + noise |
| `SPK-11` | **`held_out`** | `kn-IN` (`KANG`) | Quiet + Natural Noise | `VB-KN-10`, `VB-KN-11`, `VB-KN-12`, `VB-KANG-07`, `VB-KANG-08`, `VB-KANG-09` | Unseen Kannada/Kanglish |
| `SPK-12` | **`held_out`** | `kn-IN` (`KANG`) | Quiet + Natural Noise | `VB-KANG-10`, `VB-KANG-11`, `VB-KANG-12`, `VB-KANG-13` | Unseen Kanglish corrections |

*Total Assigned Above: `64` recordings across `12` speakers (`8` dev speakers / `4` held-out speakers), covering `en-IN`, `hi-IN`, `kn-IN`, `HING`, `KANG`, quiet & noisy conditions, numbers, dates, corrections, ambiguity, and negations.*

---

## 2. Consent, File Naming, Format & Recording Rules

1. **Consent Requirements:** Each volunteer must review `backend/benchmarks/human_recording_kit/CONSENT_TEXT.md` and explicitly confirm all four items before import:
   - Explicit voluntary consent (`--consent-recorded`)
   - Adult participation 18+ (`--adult-confirmed`)
   - Disclosure that audio is processed by Sarvam AI (`saaras:v4`) and configured LLM (`--sarvam-llm-disclosed`)
   - Fictional MSME business figures only — zero real Aadhaar, PAN, phone, or business PII (`--fictional-only-confirmed`)
2. **Supported Formats & Limits:** `.wav`, `.webm`, `.ogg`, `.mp3`, or `.m4a` (`16–48 kHz`), non-silent RMS, maximum **30 seconds** per turn (`<= 5 MB`), mono or stereo.
3. **Recommended Local Naming:** `SPK-XX_<PROMPT_ID>.wav` (e.g., `SPK-01_VB-EN-01.wav`).

---

## 3. Exact Windows PowerShell Commands

### Step A — Register Each Consented Recording (`d:\EY-Hackathon\backend`)

```powershell
cd d:\EY-Hackathon\backend
.\.venv\Scripts\python.exe scripts\collect_human_voice_sample.py `
  --speaker-label SPK-01 `
  --utterance-id VB-EN-01 `
  --audio-file .\path\to\SPK-01_VB-EN-01.wav `
  --split dev `
  --consent-recorded `
  --adult-confirmed `
  --sarvam-llm-disclosed `
  --fictional-only-confirmed
```

For noisy recordings, add `--noisy`. To supply a verbatim transcript override (checked against Aadhaar/PAN PII regexes), add `--reference-transcript "..."`.

### Step B — Validate Manifest Without Paid Provider Calls

```powershell
cd d:\EY-Hackathon\backend
.\.venv\Scripts\python.exe scripts\collect_human_voice_sample.py --validate-only
```

### Step C — Execute Human / Voice-Suite Evaluation & Persist Sanitized Results

```powershell
cd d:\EY-Hackathon\backend
.\.venv\Scripts\python.exe scripts\run_phase7_evaluation.py --live --suites voice --persist-db --admin-user-id 1113ef7b-2c5a-49a3-85db-63779983d833
```

*(Running `--suites voice` writes an immutable `backend/benchmarks/runs/phase7_eval_<run_id>.json` & `.csv` artifact and preserves `latest_phase7_evaluation_report.json` for complete 7-suite runs.)*

---

## 4. Expected Sanitized Output Structure (`human_recorded` Cohort)

```json
{
  "status": "completed",
  "registered_samples": 60,
  "attempted_samples": 60,
  "completed_samples": 60,
  "failed_validation_or_audio_samples": 0,
  "provider_error_samples": 0,
  "successfully_evaluated_samples": 58,
  "unique_speakers": 12,
  "speaker_split_isolated": true,
  "metrics": {
    "mean_wer": 0.142,
    "mean_cer": 0.098,
    "speech_fact_accuracy": 0.9667,
    "reference_fact_accuracy": 1.0,
    "monetary_accuracy": {"passed": 28, "denominator": 29},
    "employee_count_accuracy": {"passed": 18, "denominator": 18},
    "date_accuracy": {"passed": 5, "denominator": 5},
    "negation_accuracy": {"passed": 14, "denominator": 15},
    "correction_accuracy": {"passed": 8, "denominator": 8},
    "ambiguity_detection": {"passed": 6, "denominator": 6},
    "per_language": {"en-IN": {}, "hi-IN": {}, "kn-IN": {}},
    "per_speaker_anonymized": {"SPK-01": {}, "SPK-09": {}}
  }
}
```
*(Values above are schema illustration only; real runs never store raw audio, consent files, or personal identifiers in reports or PostgreSQL.)*
