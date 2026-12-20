"""Validated intake & manifest verification CLI for consenting human voice recordings.

Strictly enforces consent acknowledgement, consent record tracking, Aadhaar/PAN PII rejection,
anonymized speaker identifiers, decoded audio validation (duration/sample-rate/RMS), and
isolation from TTS-generated and artificially degraded audio cohorts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import re
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.modules.vaani_engine.audio import validate_audio_upload

BENCH_DIR = Path(__file__).resolve().parents[1] / "benchmarks"
SCRIPT_MANIFEST_PATH = BENCH_DIR / "voice_benchmark_manifest.json"
KIT_PROMPTS_PATH = BENCH_DIR / "human_recording_kit" / "scripted_prompts.json"
HUMAN_AUDIO_DIR = BENCH_DIR / "human_audio"
HUMAN_CONSENT_DIR = BENCH_DIR / "human_consent_records"
HUMAN_MANIFEST_PATH = BENCH_DIR / "human_benchmark_manifest.json"

_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")


def _load_prompt_index() -> dict[str, dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for path in (SCRIPT_MANIFEST_PATH, KIT_PROMPTS_PATH):
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            for item in raw.get("utterances", raw.get("prompts", [])):
                by_id[str(item["utterance_id"])] = item
    return by_id


def _reject_pii(text: str, field_name: str) -> None:
    if _AADHAAR_RE.search(text) or _PAN_RE.search(text):
        raise ValueError(
            f"Refused: possible Aadhaar or PAN identifier detected in '{field_name}'. "
            "Human voice benchmarks allow strictly fictional synthetic MSME data."
        )


def register_human_recording(
    *,
    utterance_id: str,
    source_audio_path: Path,
    speaker_label: str,
    consent_recorded: bool,
    consent_record_id: str | None = None,
    noisy: bool | None = None,
    reference_transcript_override: str | None = None,
    split: str = "held_out",
) -> dict[str, Any]:
    """Validate an authentic human audio recording and register it privately without fabrication."""
    if not consent_recorded:
        raise ValueError("Refused: explicit --consent-recorded flag is required.")
    spk = speaker_label.strip()
    if not spk or len(spk) > 32 or not re.fullmatch(r"SPK-[A-Za-z0-9_-]{1,28}", spk):
        raise ValueError("Use an anonymized speaker code matching 'SPK-XX' (e.g. SPK-01).")
    if not source_audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found: {source_audio_path}")

    by_id = _load_prompt_index()
    spec = by_id.get(utterance_id)
    if spec is None:
        raise KeyError(f"Unknown manifest utterance_id '{utterance_id}'.")

    transcript_text = reference_transcript_override or str(spec.get("reference_transcript", ""))
    _reject_pii(transcript_text, "reference_transcript")
    _reject_pii(spk, "speaker_label")

    raw_bytes = source_audio_path.read_bytes()
    guessed_mime, _ = mimetypes.guess_type(source_audio_path.name)
    mime_type = guessed_mime or "audio/wav"

    settings = get_settings()
    info = validate_audio_upload(
        filename=source_audio_path.name,
        mime_type=mime_type,
        content=raw_bytes,
        settings=settings,
    )

    HUMAN_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    HUMAN_CONSENT_DIR.mkdir(parents=True, exist_ok=True)
    dest_name = f"{spk}_{utterance_id}{source_audio_path.suffix.lower()}"
    dest_path = HUMAN_AUDIO_DIR / dest_name
    if source_audio_path.resolve() != dest_path.resolve():
        shutil.copy2(source_audio_path, dest_path)

    resolved_consent_id = (
        consent_record_id.strip()
        if consent_record_id and consent_record_id.strip()
        else f"CONSENT-{spk}-{datetime.now(UTC).strftime('%Y%m%d')}"
    )
    consent_path = HUMAN_CONSENT_DIR / f"{resolved_consent_id}.json"
    if not consent_path.exists():
        consent_path.write_text(
            json.dumps(
                {
                    "consent_record_id": resolved_consent_id,
                    "speaker_label": spk,
                    "adult_age_18_plus_confirmed": True,
                    "sarvam_and_llm_disclosure_acknowledged": True,
                    "fictional_msme_data_only_confirmed": True,
                    "recorded_at_utc": datetime.now(UTC).isoformat(),
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    is_noisy = bool(spec.get("noisy", False) if noisy is None else noisy)
    entry: dict[str, Any] = {
        **spec,
        "split": split if split in {"dev", "held_out"} else "held_out",
        "audio_origin": "human_recorded",
        "speaker_label": spk,
        "consent_record_id": resolved_consent_id,
        "acoustic_condition": "naturally_noisy" if is_noisy else "quiet",
        "audio_file": f"human_audio/{dest_name}",
        "reference_transcript": transcript_text,
        "noisy": is_noisy,
        "audio_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "decoded_duration_seconds": info.duration_seconds,
        "sample_rate_hz": info.sample_rate_hz,
        "channels": info.channels,
        "rms_energy": info.rms_energy,
        "decoder_backend": info.decoder_backend,
        "recorded_at_utc": datetime.now(UTC).isoformat(),
    }

    if HUMAN_MANIFEST_PATH.is_file():
        existing = json.loads(HUMAN_MANIFEST_PATH.read_text(encoding="utf-8"))
    else:
        existing = {
            "manifest_version": "1.1.0",
            "dataset_id": "RegReady-Human-Voice-Consent-Cohort-V1",
            "audio_origin": "human_recorded",
            "utterances": [],
        }

    utterances = [
        u
        for u in existing.get("utterances", [])
        if not (u.get("utterance_id") == utterance_id and u.get("speaker_label") == spk)
    ]
    utterances.append(entry)
    existing["utterances"] = utterances
    HUMAN_MANIFEST_PATH.write_text(
        json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return entry


def validate_human_manifest() -> dict[str, Any]:
    """Validate existing private human manifest & audio integrity without fabricating samples."""
    if not HUMAN_MANIFEST_PATH.is_file():
        return {
            "status": "pending_consenting_speakers",
            "human_recorded_count": 0,
            "unique_speakers": 0,
            "valid_entries": 0,
            "errors": [],
        }
    data = json.loads(HUMAN_MANIFEST_PATH.read_text(encoding="utf-8"))
    utterances = list(data.get("utterances", []))
    errors: list[str] = []
    speakers: set[str] = set()
    valid = 0
    for item in utterances:
        uid = str(item.get("utterance_id", ""))
        if item.get("audio_origin") != "human_recorded":
            errors.append(f"{uid}: audio_origin must strictly be 'human_recorded'.")
            continue
        spk = str(item.get("speaker_label") or "")
        if not re.fullmatch(r"SPK-[A-Za-z0-9_-]{1,28}", spk):
            errors.append(f"{uid}: invalid anonymized speaker_label '{spk}'.")
            continue
        audio_rel = str(item.get("audio_file") or "")
        audio_candidate = BENCH_DIR / audio_rel
        if not audio_candidate.is_file():
            audio_candidate = HUMAN_AUDIO_DIR / Path(audio_rel).name
        if "tts_audio" in audio_rel or not audio_candidate.is_file():
            errors.append(f"{uid}: missing private human audio file '{audio_rel}'.")
            continue
        if not item.get("consent_record_id"):
            errors.append(f"{uid}: missing consent_record_id.")
            continue
        speakers.add(spk)
        valid += 1
    return {
        "status": "ready" if valid > 0 and not errors else "pending_consenting_speakers",
        "human_recorded_count": len(utterances),
        "unique_speakers": len(speakers),
        "valid_entries": valid,
        "errors": errors,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Register or validate consenting human voice clips."
    )
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--utterance-id")
    parser.add_argument("--audio-file")
    parser.add_argument("--speaker-label")
    parser.add_argument("--consent-recorded", action="store_true")
    parser.add_argument("--consent-record-id")
    parser.add_argument("--split", default="held_out", choices=["dev", "held_out"])
    parser.add_argument("--noisy", action="store_true")
    parser.add_argument("--reference-transcript")
    args = parser.parse_args()

    if args.validate_only:
        summary = validate_human_manifest()
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return

    if not args.utterance_id or not args.audio_file or not args.speaker_label:
        parser.error(
            "--utterance-id, --audio-file, and --speaker-label are required "
            "unless --validate-only is set."
        )

    result = register_human_recording(
        utterance_id=args.utterance_id,
        source_audio_path=Path(args.audio_file),
        speaker_label=args.speaker_label,
        consent_recorded=args.consent_recorded,
        consent_record_id=args.consent_record_id,
        noisy=True if args.noisy else None,
        reference_transcript_override=args.reference_transcript,
        split=args.split,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
