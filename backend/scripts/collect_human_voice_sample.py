"""Validated intake CLI for genuine consenting human speech benchmark recordings.

Strictly enforces consent acknowledgement, fictional speaker anonymization, decoded PCM/FFmpeg
duration + silence validation, and separation from TTS-generated audio fixtures.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.modules.vaani_engine.audio import validate_audio_upload

BENCH_DIR = Path(__file__).resolve().parents[1] / "benchmarks"
SCRIPT_MANIFEST_PATH = BENCH_DIR / "voice_benchmark_manifest.json"
HUMAN_AUDIO_DIR = BENCH_DIR / "human_audio"
HUMAN_MANIFEST_PATH = BENCH_DIR / "human_benchmark_manifest.json"


def register_human_recording(
    *,
    utterance_id: str,
    source_audio_path: Path,
    speaker_label: str,
    consent_recorded: bool,
    noisy: bool | None = None,
) -> dict[str, object]:
    """Validate an authentic human audio recording and register it without fabrication."""
    if not consent_recorded:
        raise ValueError("Refused: explicit --consent-recorded flag is required.")
    if not speaker_label.strip() or len(speaker_label.strip()) > 32:
        raise ValueError("Provide a short anonymized speaker label (e.g. SPK-01).")
    if not source_audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found: {source_audio_path}")

    script_manifest = json.loads(SCRIPT_MANIFEST_PATH.read_text(encoding="utf-8"))
    by_id = {item["utterance_id"]: item for item in script_manifest.get("utterances", [])}
    spec = by_id.get(utterance_id)
    if spec is None:
        raise KeyError(f"Unknown manifest utterance_id '{utterance_id}'.")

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
    dest_name = f"{speaker_label.strip()}_{utterance_id}{source_audio_path.suffix.lower()}"
    dest_path = HUMAN_AUDIO_DIR / dest_name
    if source_audio_path.resolve() != dest_path.resolve():
        shutil.copy2(source_audio_path, dest_path)

    entry = {
        **spec,
        "audio_origin": "human_recorded",
        "speaker_label": speaker_label.strip(),
        "audio_file": f"human_audio/{dest_name}",
        "noisy": spec.get("noisy", False) if noisy is None else noisy,
        "audio_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "decoded_duration_seconds": info.duration_seconds,
        "sample_rate_hz": info.sample_rate_hz,
        "channels": info.channels,
        "rms_energy": info.rms_energy,
        "decoder_backend": info.decoder_backend,
    }

    if HUMAN_MANIFEST_PATH.is_file():
        existing = json.loads(HUMAN_MANIFEST_PATH.read_text(encoding="utf-8"))
    else:
        existing = {"dataset": "RegReady Human Speech Benchmark (Consent-Gated)", "utterances": []}

    utterances = [
        u
        for u in existing.get("utterances", [])
        if not (
            u.get("utterance_id") == utterance_id
            and u.get("speaker_label") == speaker_label.strip()
        )
    ]
    utterances.append(entry)
    existing["utterances"] = utterances
    HUMAN_MANIFEST_PATH.write_text(
        json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return entry


def main() -> None:
    parser = argparse.ArgumentParser(description="Register a consenting human voice recording.")
    parser.add_argument("--utterance-id", required=True)
    parser.add_argument("--audio-file", required=True)
    parser.add_argument("--speaker-label", required=True)
    parser.add_argument("--consent-recorded", action="store_true")
    parser.add_argument("--noisy", action="store_true")
    args = parser.parse_args()

    result = register_human_recording(
        utterance_id=args.utterance_id,
        source_audio_path=Path(args.audio_file),
        speaker_label=args.speaker_label,
        consent_recorded=args.consent_recorded,
        noisy=True if args.noisy else None,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
