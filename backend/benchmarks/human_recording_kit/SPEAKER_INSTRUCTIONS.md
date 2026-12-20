# RegReady AI — Speaker Recording Instructions (Target: ~60 Clips / 10–12 Speakers)

1. **Before Recording**:
   - Read and confirm `CONSENT_TEXT.md` and record an offline `CONSENT-SPK-__-YYYYMMDD` ID.
   - Use an anonymized speaker ID (`SPK-01`..`SPK-12`). Never state personal details or real business identifiers.

2. **Target Cohort & Acoustic Conditions**:
   - Target **5–6 scripted prompts per speaker** across **10–12 adult speakers** (~60 total recordings).
   - Capture varied Indian accents, natural speaking speeds, pauses, and mid-sentence self-corrections.
   - **Clean Cohort (~75%)**: Normal indoor room, microphone 15–25 cm away, zero clipping.
   - **Naturally Noisy Cohort (~25%)**: Ceiling fan, distant street/office ambiance — keep the voice clearly intelligible without artificial digital noise injection (artificial noise belongs strictly in `tts_degraded_noise`).

3. **Prompt Coverage (`scripted_prompts.json` & `voice_benchmark_manifest.json`)**:
   - English (`en-IN`), Hindi (`hi-IN`), Kannada (`kn-IN`), Hindi-English (`hi-en`), and Kannada-English (`kn-en`) code-mixed prompts.
   - Turnover figures in **lakhs** and **crores**, **employee headcounts**, **spoken commencement dates**, **explicit negatives**, **self-corrections** (`"18 nahi sirf 9 employees"`), and **uncertain estimates** (`"lagbhag 40 lakh"`).

4. **File Format & Local Registration**:
   - Format: `WAV` (16 kHz+ mono PCM preferred), `WebM`, `OGG`, `MP3`, or `M4A`, duration `0.5s–25s`.
   - Register each clip locally (never commit raw audio or consent files to Git):
     ```powershell
     cd d:\EY-Hackathon\backend
     .\.venv\Scripts\python scripts\collect_human_voice_sample.py `
       --utterance-id VB-KANG-01 `
       --audio-file benchmarks\human_audio\spk01_vb_kang_01.wav `
       --speaker-label SPK-01 `
       --consent-recorded `
       --consent-record-id CONSENT-SPK-01-20261220
     ```
   - Mark naturally noisy clips with `--noisy`.
   - Validate completeness anytime via:
     ```powershell
     .\.venv\Scripts\python scripts\collect_human_voice_sample.py --validate-only
     ```
