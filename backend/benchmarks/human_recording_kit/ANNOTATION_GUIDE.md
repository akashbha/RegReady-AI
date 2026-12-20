# RegReady AI — Transcript & Expected-Fact Annotation Guide

Follow these rules when annotating or reviewing `reference_transcript` and `expected_facts` for human voice recordings:

1. **Reference Transcript Fidelity**:
   - Transcribe verbatim what the speaker said in the primary script (`Latin`, `Devanagari`, or `Kannada` script — keep code-mixed words in the script matching `voice_benchmark_manifest.json` where scripted, or verbatim spoken words if spontaneously paraphrased).
   - Retain spoken self-corrections verbatim (do **not** silently delete the corrected false start — WER & correction extractors depend on preserving phrases like `"eighteen... no sorry, nine employees"`).

2. **Normalized `expected_facts` Schema Rules**:
   - `annual_turnover_inr`: Exact string Decimal with 2 decimal places (`"4200000.00"` for 42 lakh, `"10000000.00"` for 1 crore).
   - `employee_count`: Exact integer (`9`).
   - `enterprise_sector`: Enum string (`"manufacturing" | "trading" | "service" | "hybrid_artisanal_digital"`).
   - `premises_ownership_type`: Enum string (`"owned" | "leased_industrial" | "home_based" | "residential_heritage_zone"`).
   - `in_prohibited_heritage_zone`, `uses_hazardous_solvents`, `uses_automated_machinery`: Python/JSON boolean (`true` / `false`).
   - `operations_start_date`: ISO 8601 date string (`"YYYY-MM-DD"`), e.g., `"2024-04-01"` for *"1 April 2024"*.

3. **Ambiguity & Negation Annotation**:
   - Set `"expected_ambiguous": true` whenever the utterance uses approximate hedges (`"around"`, `"about"`, `"approx"`, `"lagbhag"`, `"karib"`, `"sumaru"`, `"andaaju"`) or ranges (`"40 to 50 lakh"`).
   - For explicit self-corrections, put ONLY the final intended fact in `expected_facts` and add `"correction"` to `categories`.
   - Never tune extractor prompts or thresholds on `split: "held_out"` speakers/utterances.
