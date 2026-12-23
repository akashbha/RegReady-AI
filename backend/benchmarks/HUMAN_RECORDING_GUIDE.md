# RegReady AI — Consenting Human Voice Benchmark Collection Guide (Stage B)

> **Non-Fabrication Rule**: Never generate TTS audio and label it `"human_recorded"`, and never invent fictional speakers. This workflow accepts genuine consenting speaker recordings only. Until consenting speakers record clips following this protocol, `human_recorded` evaluation metrics remain explicitly marked **Pending**.

---

## 1. Consent & Fictional Data Protocol

1. All spoken business facts MUST describe **fictional / synthetic MSME cases only** (`SYNTHETIC-MSME-REG-2026`). Never record real Aadhaar, PAN, GSTIN, bank account, phone numbers, or real business identities.
2. Assign each consenting participant an anonymized code (`SPK-01`, `SPK-02`, ...) tracked strictly in an offline consent log outside Git.
3. Spoken prompts correspond to the scripted prompt IDs in [voice_benchmark_manifest.json](file:///d:/EY-Hackathon/backend/benchmarks/voice_benchmark_manifest.json).

---

## 2. Target Sampling Matrix (`60` scripted utterances + held-out split)

Target balanced distribution across:
- **Languages**: `en-IN` (English), `hi-IN` (Hindi), `kn-IN` (Kannada)
- **Code-Mixing**: Hindi-English (`HING`), Kannada-English (`KANG`)
- **Acoustic Stress**: Quiet room baseline + genuine ambient fan/office background noise (`noisy=true`)
- **Domain Stress**: Lakh / crore / Indian commas, employee counts, corrections (`"18 nahi sirf 9 employees"`), negations (`"not in a heritage zone"`), ambiguous estimates (`"around 40 lakh"`), and held-out utterances untouched during prompt tuning (`split="held_out"`).

---

## 3. Recording & Registration Command

Record 16 kHz–48 kHz mono/stereo clips (`WAV`, `WebM`, `OGG`, `MP3`, or `M4A`, `0.25s–30s`) into `backend/benchmarks/human_audio/` and validate + register each recording cleanly using:

```powershell
cd d:\EY-Hackathon\backend
.\.venv\Scripts\python.exe scripts\collect_human_voice_sample.py `
  --utterance-id VB-KANG-01 `
  --audio-file benchmarks\human_audio\spk01_vb_kang_01.wav `
  --speaker-label SPK-01 `
  --split held_out `
  --consent-recorded `
  --adult-confirmed `
  --sarvam-llm-disclosed `
  --fictional-only-confirmed
```

The intake script:
1. Validates real decoded duration, sample rate, channels, and non-silent RMS via [audio.py](file:///d:/EY-Hackathon/backend/app/modules/vaani_engine/audio.py) (`PyAV` / `wave_pcm`).
2. Copies/normalizes the recording cleanly into `benchmarks/human_audio/` (strictly separate from `benchmarks/tts_audio/`).
3. Records `audio_origin="human_recorded"`, `speaker_label`, and SHA-256 checksum inside a dedicated human manifest `benchmarks/human_benchmark_manifest.json` without overwriting scripted TTS fixtures.
