# RegReady AI — Phase 7 Consenting Human Voice Collection Plan

> Generated programmatically from canonical `backend/benchmarks/human_recording_kit/scripted_prompts.json` (SHA-256 `225e87106e9e024316c352b0afdbb82902279eb7bedeadda2dba987808878818`).

**Status:** `pending_consenting_speakers` (**0 genuine human recordings collected**)  
**Total Unique Canonical Prompts:** **66** (`52` `dev` + `14` `held_out`)  
**Allocated Anonymous Volunteers:** **12** (`SPK-01`–`SPK-08` `dev`, `SPK-09`–`SPK-12` `held_out`; **zero split overlap**)  
**Machine-Readable Allocation:** [phase7-human-recording-allocation.csv](phase7-human-recording-allocation.csv)

## 1. Speaker Allocation Summary

| Speaker | Split | Language(s) | Count | Assigned Prompt IDs |
| :--- | :--- | :--- | :---: | :--- |
| `SPK-01` | `dev` | `en-IN` | 4 | `VB-EN-01`, `VB-EN-03`, `VB-EN-05`, `VB-EN-07` |
| `SPK-02` | `dev` | `en-IN` | 4 | `VB-EN-02`, `VB-EN-04`, `VB-EN-06`, `VB-EN-08` |
| `SPK-03` | `dev` | `hi-IN` | 8 | `VB-DATE-04`, `VB-HI-01`, `VB-HI-04`, `VB-HI-07`, `VB-HI-10`, `VB-HING-03`, `VB-HING-06`, `VB-HING-09` |
| `SPK-04` | `dev` | `hi-IN` | 7 | `VB-HI-02`, `VB-HI-05`, `VB-HI-08`, `VB-HING-01`, `VB-HING-04`, `VB-HING-07`, `VB-HING-10` |
| `SPK-05` | `dev` | `hi-IN` | 7 | `VB-HI-03`, `VB-HI-06`, `VB-HI-09`, `VB-HING-02`, `VB-HING-05`, `VB-HING-08`, `VB-HING-11` |
| `SPK-06` | `dev` | `kn-IN` | 8 | `VB-DATE-05`, `VB-KANG-03`, `VB-KANG-06`, `VB-KANG-09`, `VB-KN-01`, `VB-KN-04`, `VB-KN-07`, `VB-KN-10` |
| `SPK-07` | `dev` | `kn-IN` | 7 | `VB-KANG-01`, `VB-KANG-04`, `VB-KANG-07`, `VB-KANG-10`, `VB-KN-02`, `VB-KN-05`, `VB-KN-08` |
| `SPK-08` | `dev` | `kn-IN` | 7 | `VB-KANG-02`, `VB-KANG-05`, `VB-KANG-08`, `VB-KANG-11`, `VB-KN-03`, `VB-KN-06`, `VB-KN-09` |
| `SPK-09` | `held_out` | `en-IN` | 4 | `VB-DATE-01`, `VB-DATE-06`, `VB-EN-09`, `VB-EN-10` |
| `SPK-10` | `held_out` | `hi-IN` | 3 | `VB-DATE-02`, `VB-HI-11`, `VB-HING-12` |
| `SPK-11` | `held_out` | `hi-IN` | 2 | `VB-HI-12`, `VB-HING-13` |
| `SPK-12` | `held_out` | `kn-IN` | 5 | `VB-DATE-03`, `VB-KANG-12`, `VB-KANG-13`, `VB-KN-11`, `VB-KN-12` |

## 2. Consent, File Naming & Portal / CLI Workflow

1. **Browser Portal (Phase 7.2):** Invite each volunteer to `/research/voice` using a single-speaker revocable invitation generated in `/admin/voice-research`.
2. **Local CLI Alternative (`d:\EY-Hackathon\backend`):**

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

```powershell
cd d:\EY-Hackathon\backend
.\.venv\Scripts\python.exe scripts\collect_human_voice_sample.py --validate-only
```

3. **Privacy Rule:** Never commit genuine recordings (`human_audio/`), consent records (`human_consent_records/`), or `human_benchmark_manifest.json`.
