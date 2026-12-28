"""Canonical human recording prompt loader backed by scripted_prompts.json (66 prompts)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

BENCH_DIR = Path(__file__).resolve().parents[3] / "benchmarks"
CANONICAL_PROMPTS_PATH = BENCH_DIR / "human_recording_kit" / "scripted_prompts.json"

SUPPORTED_LANGUAGES: frozenset[str] = frozenset({"en-IN", "hi-IN", "kn-IN"})
SUPPORTED_SPLITS: frozenset[str] = frozenset({"dev", "held_out"})


class CanonicalHumanPrompt(BaseModel):
    """Single validated prompt from the authoritative 66-prompt recording kit."""

    utterance_id: str
    split: str
    language_code: str
    categories: list[str] = Field(default_factory=list)
    noisy: bool = False
    reference_transcript: str
    expected_intent: str = "provide_facts"
    expected_facts: dict[str, Any] = Field(default_factory=dict)
    expected_ambiguous: bool = False
    notes: str = ""

    @property
    def acoustic_condition(self) -> str:
        return "naturally_noisy" if self.noisy else "quiet"

    @property
    def is_code_mixed(self) -> bool:
        return "hindi_english" in self.categories or "kannada_english" in self.categories

    @property
    def script_variant(self) -> str:
        if "hindi_english" in self.categories:
            return "hinglish"
        if "kannada_english" in self.categories:
            return "kanglish"
        return self.language_code

    def volunteer_view(self) -> dict[str, Any]:
        """Return safe volunteer-facing fields (zero expected facts or eval labels)."""
        return {
            "utterance_id": self.utterance_id,
            "language_code": self.language_code,
            "script_variant": self.script_variant,
            "reference_transcript": self.reference_transcript,
            "acoustic_condition": self.acoustic_condition,
            "noisy": self.noisy,
        }


class CanonicalPromptManifest(BaseModel):
    """Validated collection of all 66 canonical human recording prompts."""

    kit_version: str
    source_path: str
    source_sha256: str
    total_prompts: int
    dev_count: int
    held_out_count: int
    prompts: list[CanonicalHumanPrompt]
    by_id: dict[str, CanonicalHumanPrompt]


def load_canonical_human_prompts(
    path: Path | None = None,
) -> CanonicalPromptManifest:
    """Load and strictly validate scripted_prompts.json as the single source of truth."""
    target = path or CANONICAL_PROMPTS_PATH
    if not target.is_file():
        raise FileNotFoundError(f"Canonical prompt kit not found: {target}")
    raw_bytes = target.read_bytes()
    sha = hashlib.sha256(raw_bytes).hexdigest()
    raw = json.loads(raw_bytes.decode("utf-8"))

    prompts_raw = raw.get("prompts")
    if not isinstance(prompts_raw, list) or not prompts_raw:
        raise ValueError("Canonical prompt kit must contain a non-empty 'prompts' list.")

    seen_ids: set[str] = set()
    validated: list[CanonicalHumanPrompt] = []
    by_id: dict[str, CanonicalHumanPrompt] = {}

    for item in prompts_raw:
        if not isinstance(item, dict):
            raise ValueError("Each canonical prompt entry must be an object.")
        p = CanonicalHumanPrompt.model_validate(item)
        if p.utterance_id in seen_ids:
            raise ValueError(f"Duplicate canonical utterance_id detected: '{p.utterance_id}'")
        if p.language_code not in SUPPORTED_LANGUAGES:
            raise ValueError(
                f"Unsupported language_code '{p.language_code}' on '{p.utterance_id}'"
            )
        if p.split not in SUPPORTED_SPLITS:
            raise ValueError(f"Unsupported split '{p.split}' on '{p.utterance_id}'")
        if not p.reference_transcript.strip():
            raise ValueError(f"Empty reference_transcript on '{p.utterance_id}'")
        seen_ids.add(p.utterance_id)
        validated.append(p)
        by_id[p.utterance_id] = p

    dev_count = sum(1 for p in validated if p.split == "dev")
    held_out_count = sum(1 for p in validated if p.split == "held_out")

    return CanonicalPromptManifest(
        kit_version=str(raw.get("kit_version") or "1.0.0"),
        source_path=str(target.name),
        source_sha256=sha,
        total_prompts=len(validated),
        dev_count=dev_count,
        held_out_count=held_out_count,
        prompts=validated,
        by_id=by_id,
    )


def load_canonical_prompt_dicts(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Return canonical prompts indexed by utterance_id as plain dicts."""
    manifest = load_canonical_human_prompts(path)
    return {uid: p.model_dump() for uid, p in manifest.by_id.items()}
