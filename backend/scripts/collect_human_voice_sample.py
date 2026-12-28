"""Validated intake & manifest verification CLI for consenting human voice recordings.

Strictly enforces explicit consent acknowledgement (adult participation, Sarvam/LLM disclosure,
fictional business information only), consent record consistency, Aadhaar/PAN PII rejection,
anonymized speaker identifiers, path-traversal protection, duplicate/split-overlap prevention,
and decoded audio validation (format, size, duration, sample-rate, RMS silence).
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

from app.core.config import Settings, get_settings
from app.modules.vaani_engine.audio import validate_audio_upload

BENCH_DIR = Path(__file__).resolve().parents[1] / "benchmarks"
SCRIPT_MANIFEST_PATH = BENCH_DIR / "voice_benchmark_manifest.json"
KIT_PROMPTS_PATH = BENCH_DIR / "human_recording_kit" / "scripted_prompts.json"
HUMAN_AUDIO_DIR = BENCH_DIR / "human_audio"
HUMAN_CONSENT_DIR = BENCH_DIR / "human_consent_records"
HUMAN_MANIFEST_PATH = BENCH_DIR / "human_benchmark_manifest.json"

_AADHAAR_RE = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,64}$")
_SPEAKER_RE = re.compile(r"^SPK-[A-Za-z0-9_-]{1,28}$")


def _load_prompt_index() -> dict[str, dict[str, Any]]:
    from app.modules.evaluation_harness.human_prompts import load_canonical_prompt_dicts

    return load_canonical_prompt_dicts()


def _reject_pii(text: str, field_name: str) -> None:
    if _AADHAAR_RE.search(text) or _PAN_RE.search(text):
        raise ValueError(
            f"Refused: possible Aadhaar or PAN identifier detected in '{field_name}'. "
            "Human voice benchmarks allow strictly fictional synthetic MSME data."
        )


def _validate_safe_path_fragment(raw_path: str | Path, field_name: str) -> None:
    s = str(raw_path).replace("\\", "/")
    if ".." in Path(s).parts or "\x00" in s or "tts_audio" in s.lower():
        raise ValueError(f"Unsafe path rejected in '{field_name}'.")


def _resolve_authorized_audio_path(audio_rel: str) -> Path:
    _validate_safe_path_fragment(audio_rel, "audio_file")
    p = Path(audio_rel)
    if p.is_absolute():
        raise ValueError("Absolute audio_file paths are rejected inside human_benchmark_manifest.")
    base_dir = HUMAN_AUDIO_DIR.resolve()
    candidate = (BENCH_DIR / p).resolve()
    if candidate != base_dir and base_dir not in candidate.parents:
        # Also allow bare filename relative to HUMAN_AUDIO_DIR
        candidate = (base_dir / p.name).resolve()
    if base_dir not in candidate.parents:
        raise ValueError("Audio path escapes authorized human_audio directory.")
    if candidate.is_symlink() or not candidate.is_file():
        raise FileNotFoundError(f"Private human audio file not found: {candidate.name}")
    return candidate


def _validate_consent_record(
    *,
    consent_record_id: str,
    speaker_label: str,
) -> dict[str, Any]:
    if not _SAFE_ID_RE.fullmatch(consent_record_id):
        raise ValueError("Invalid consent_record_id format.")
    consent_base = HUMAN_CONSENT_DIR.resolve()
    consent_path = (consent_base / f"{consent_record_id}.json").resolve()
    if consent_base not in consent_path.parents:
        raise ValueError("Consent record path escapes authorized directory.")
    if not consent_path.is_file() or consent_path.is_symlink():
        raise ValueError(f"Missing consent record for speaker '{speaker_label}'.")
    try:
        data = json.loads(consent_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"Malformed consent JSON for '{consent_record_id}'.") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Malformed consent object for '{consent_record_id}'.")

    required_true = (
        "consent_recorded",
        "adult_age_18_plus_confirmed",
        "sarvam_and_llm_disclosure_acknowledged",
        "fictional_msme_data_only_confirmed",
    )
    for k in required_true:
        if data.get(k) is not True:
            raise ValueError(f"Consent record '{consent_record_id}' missing explicit '{k}=true'.")
    if str(data.get("speaker_label") or "") != speaker_label:
        raise ValueError(
            f"Consent record '{consent_record_id}' speaker_label mismatch for '{speaker_label}'."
        )
    if str(data.get("consent_record_id") or "") != consent_record_id:
        raise ValueError(f"Consent record ID mismatch inside '{consent_record_id}.json'.")
    return data


def validate_human_manifest_entry_strict(
    entry: dict[str, Any],
    *,
    prompt_index: dict[str, dict[str, Any]] | None = None,
    settings: Settings | None = None,
) -> tuple[Path, str]:
    """Perform full non-paid integrity, consent, PII, SHA-256, and audio validation on an entry."""
    uid = str(entry.get("utterance_id") or "").strip()
    if not _SAFE_ID_RE.fullmatch(uid):
        raise ValueError("Invalid utterance_id format.")
    by_id = prompt_index if prompt_index is not None else _load_prompt_index()
    if uid not in by_id:
        raise KeyError(f"Unsupported utterance_id '{uid}'.")
    canonical_split = str(by_id[uid].get("split") or "held_out")
    entry_split = str(entry.get("split") or canonical_split)
    if entry_split != canonical_split:
        raise ValueError(
            f"{uid}: canonical split mismatch ('{entry_split}' != '{canonical_split}')."
        )

    if entry.get("audio_origin") != "human_recorded":
        raise ValueError(f"{uid}: audio_origin must strictly be 'human_recorded'.")

    spk = str(entry.get("speaker_label") or "").strip()
    if not _SPEAKER_RE.fullmatch(spk):
        raise ValueError(f"{uid}: non-anonymized speaker_label '{spk}'.")
    _reject_pii(spk, "speaker_label")

    ref_text = str(entry.get("reference_transcript") or "").strip()
    if len(ref_text) < 3:
        raise ValueError(f"{uid}: reference_transcript is missing or too short.")
    _reject_pii(ref_text, "reference_transcript")

    consent_id = str(entry.get("consent_record_id") or "").strip()
    _validate_consent_record(consent_record_id=consent_id, speaker_label=spk)

    audio_rel = str(entry.get("audio_file") or entry.get("audio_path") or "").strip()
    if not audio_rel:
        raise ValueError(f"{uid}: missing audio_file path.")
    audio_path = _resolve_authorized_audio_path(audio_rel)

    raw_bytes = audio_path.read_bytes()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    expected_sha = str(entry.get("audio_sha256") or "").strip()
    if not expected_sha or actual_sha != expected_sha:
        raise ValueError(f"{uid}: audio_sha256 verification failed.")

    mime_type = mimetypes.guess_type(audio_path.name)[0] or "audio/wav"
    validate_audio_upload(
        filename=audio_path.name,
        mime_type=mime_type,
        content=raw_bytes,
        settings=settings or get_settings(),
    )
    return audio_path, mime_type


def register_human_recording(
    *,
    utterance_id: str,
    source_audio_path: Path,
    speaker_label: str,
    consent_recorded: bool,
    adult_confirmed: bool = False,
    sarvam_llm_disclosed: bool = False,
    fictional_only_confirmed: bool = False,
    consent_record_id: str | None = None,
    noisy: bool | None = None,
    reference_transcript_override: str | None = None,
    split: str = "held_out",
) -> dict[str, Any]:
    """Validate an authentic human audio recording and register it privately without fabrication."""
    if not consent_recorded:
        raise ValueError("Refused: explicit --consent-recorded flag is required.")
    if not adult_confirmed:
        raise ValueError("Refused: explicit --adult-confirmed confirmation (18+) is required.")
    if not sarvam_llm_disclosed:
        raise ValueError(
            "Refused: explicit --sarvam-llm-disclosed confirmation is required."
        )
    if not fictional_only_confirmed:
        raise ValueError(
            "Refused: explicit --fictional-only-confirmed confirmation is required."
        )

    spk = speaker_label.strip()
    if not _SPEAKER_RE.fullmatch(spk):
        raise ValueError("Use an anonymized speaker code matching 'SPK-XX' (e.g. SPK-01).")
    if not _SAFE_ID_RE.fullmatch(utterance_id):
        raise ValueError("Invalid utterance_id format.")
    _validate_safe_path_fragment(source_audio_path, "audio_file")
    if source_audio_path.is_symlink() or not source_audio_path.is_file():
        raise FileNotFoundError(f"Audio file not found: {source_audio_path.name}")

    by_id = _load_prompt_index()
    spec = by_id.get(utterance_id)
    if spec is None:
        raise KeyError(f"Unknown manifest utterance_id '{utterance_id}'.")

    transcript_text = (
        reference_transcript_override
        if reference_transcript_override is not None
        else str(spec.get("reference_transcript", ""))
    ).strip()
    if len(transcript_text) < 3:
        raise ValueError("Reference transcript must be non-empty.")
    _reject_pii(transcript_text, "reference_transcript")
    _reject_pii(spk, "speaker_label")

    norm_split = split if split in {"dev", "held_out"} else "held_out"
    canonical_split = str(spec.get("split") or "held_out")
    if norm_split != canonical_split:
        raise ValueError(
            f"Canonical split mismatch for '{utterance_id}': "
            f"got '{norm_split}', expected '{canonical_split}'."
        )

    if HUMAN_MANIFEST_PATH.is_file():
        existing = json.loads(HUMAN_MANIFEST_PATH.read_text(encoding="utf-8"))
    else:
        existing = {
            "manifest_version": "1.1.0",
            "dataset_id": "RegReady-Human-Voice-Consent-Cohort-V1",
            "audio_origin": "human_recorded",
            "utterances": [],
        }

    for prev in existing.get("utterances", []):
        if prev.get("utterance_id") == utterance_id and prev.get("speaker_label") == spk:
            raise ValueError(
                f"Duplicate registration refused for ({utterance_id}, {spk}); "
                "accidental overwrite is blocked."
            )
        if prev.get("speaker_label") == spk and prev.get("split", "held_out") != norm_split:
            raise ValueError(
                f"Speaker split overlap refused: '{spk}' already registered in "
                f"'{prev.get('split')}', cannot also register in '{norm_split}'."
            )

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
    dest_path = (HUMAN_AUDIO_DIR / dest_name).resolve()
    if HUMAN_AUDIO_DIR.resolve() not in dest_path.parents:
        raise ValueError("Destination path escapes authorized human_audio directory.")
    if dest_path.exists() and source_audio_path.resolve() != dest_path:
        raise ValueError(
            f"Refused destructive overwrite: destination audio '{dest_name}' already exists."
        )
    if source_audio_path.resolve() != dest_path:
        shutil.copy2(source_audio_path, dest_path)

    resolved_consent_id = (
        consent_record_id.strip()
        if consent_record_id and consent_record_id.strip()
        else f"CONSENT-{spk}-{datetime.now(UTC).strftime('%Y%m%d')}"
    )
    if not _SAFE_ID_RE.fullmatch(resolved_consent_id):
        raise ValueError("Invalid consent_record_id format.")
    consent_path = (HUMAN_CONSENT_DIR / f"{resolved_consent_id}.json").resolve()
    if HUMAN_CONSENT_DIR.resolve() not in consent_path.parents:
        raise ValueError("Consent path escapes authorized directory.")

    if consent_path.exists():
        _validate_consent_record(consent_record_id=resolved_consent_id, speaker_label=spk)
    else:
        consent_path.write_text(
            json.dumps(
                {
                    "consent_record_id": resolved_consent_id,
                    "speaker_label": spk,
                    "consent_recorded": True,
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
        "split": norm_split,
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

    utterances = list(existing.get("utterances", []))
    utterances.append(entry)
    existing["utterances"] = utterances
    HUMAN_MANIFEST_PATH.write_text(
        json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return entry


def validate_human_manifest(settings: Settings | None = None) -> dict[str, Any]:
    """Validate existing private human manifest using strict evaluation-runner parity."""
    if not HUMAN_MANIFEST_PATH.is_file():
        return {
            "status": "pending_consenting_speakers",
            "human_recorded_count": 0,
            "unique_speakers": 0,
            "valid_entries": 0,
            "speaker_split_isolated": True,
            "errors": [],
        }
    data = json.loads(HUMAN_MANIFEST_PATH.read_text(encoding="utf-8"))
    utterances = list(data.get("utterances", []))
    prompt_index = _load_prompt_index()
    cfg = settings or get_settings()

    errors: list[str] = []
    speakers: set[str] = set()
    seen_pairs: set[tuple[str, str]] = set()
    splits_by_speaker: dict[str, set[str]] = {}
    valid = 0

    for item in utterances:
        uid = str(item.get("utterance_id", ""))
        spk = str(item.get("speaker_label") or "")
        sp = str(item.get("split") or "held_out")
        pair = (uid, spk)
        if pair in seen_pairs:
            errors.append(f"{uid}: duplicate registration for speaker '{spk}'.")
            continue
        seen_pairs.add(pair)
        splits_by_speaker.setdefault(spk, set()).add(sp)
        try:
            validate_human_manifest_entry_strict(
                item, prompt_index=prompt_index, settings=cfg
            )
        except Exception as exc:
            errors.append(f"{uid} ({spk}): {exc}")
            continue
        speakers.add(spk)
        valid += 1

    overlapping = [s for s, sps in splits_by_speaker.items() if len(sps) > 1]
    if overlapping:
        errors.append(f"Speaker split overlap detected across dev/held_out: {sorted(overlapping)}")

    return {
        "status": "ready" if valid > 0 and not errors else "pending_consenting_speakers",
        "human_recorded_count": len(utterances),
        "unique_speakers": len(speakers),
        "valid_entries": valid,
        "speaker_split_isolated": len(overlapping) == 0,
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
    parser.add_argument("--adult-confirmed", action="store_true")
    parser.add_argument("--sarvam-llm-disclosed", action="store_true")
    parser.add_argument("--fictional-only-confirmed", action="store_true")
    parser.add_argument("--consent-record-id")
    parser.add_argument("--split", default="held_out", choices=["dev", "held_out"])
    parser.add_argument("--noisy", action="store_true")
    parser.add_argument("--reference-transcript")
    args = parser.parse_args()

    if args.validate_only:
        summary = validate_human_manifest()
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        if summary["errors"]:
            sys.exit(1)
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
        adult_confirmed=args.adult_confirmed,
        sarvam_llm_disclosed=args.sarvam_llm_disclosed,
        fictional_only_confirmed=args.fictional_only_confirmed,
        consent_record_id=args.consent_record_id,
        noisy=True if args.noisy else None,
        reference_transcript_override=args.reference_transcript,
        split=args.split,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()