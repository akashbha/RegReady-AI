"""Real voice evaluation metrics: WER, CER, fact accuracy, latency percentiles, and usage."""

from __future__ import annotations

import math
import re
from typing import Any

from pydantic import BaseModel, Field

from app.modules.vaani_engine.number_normalizer import normalize_indic_digits


def normalize_eval_text(text: str) -> str:
    """Normalize reference/hypothesis text consistently for WER and CER calculation."""
    ascii_text = normalize_indic_digits(text).lower()
    cleaned = re.sub(r"[^\w\s\u0900-\u097f\u0c80-\u0cff]", " ", ascii_text)
    return re.sub(r"\s+", " ", cleaned).strip()


def _levenshtein(seq_a: list[str] | str, seq_b: list[str] | str) -> int:
    if len(seq_a) < len(seq_b):
        return _levenshtein(seq_b, seq_a)
    if not seq_b:
        return len(seq_a)
    prev = list(range(len(seq_b) + 1))
    for i, item_a in enumerate(seq_a):
        curr = [i + 1]
        for j, item_b in enumerate(seq_b):
            ins = prev[j + 1] + 1
            dele = curr[j] + 1
            sub = prev[j] + (0 if item_a == item_b else 1)
            curr.append(min(ins, dele, sub))
        prev = curr
    return prev[-1]


def compute_wer(reference: str, hypothesis: str) -> float | None:
    """Compute Word Error Rate (edit_distance / ref_words). Returns None if reference empty."""
    ref_words = normalize_eval_text(reference).split()
    hyp_words = normalize_eval_text(hypothesis).split()
    if not ref_words:
        return None
    return _levenshtein(ref_words, hyp_words) / float(len(ref_words))


def compute_cer(reference: str, hypothesis: str) -> float | None:
    """Compute Character Error Rate (edit_distance / ref_chars). Returns None if ref empty."""
    ref_chars = normalize_eval_text(reference).replace(" ", "")
    hyp_chars = normalize_eval_text(hypothesis).replace(" ", "")
    if not ref_chars:
        return None
    return _levenshtein(ref_chars, hyp_chars) / float(len(ref_chars))


def percentile(values: list[int | float], pct: float) -> float | None:
    """Compute linear-interpolated percentile (e.g. pct=50 median, pct=95 p95)."""
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    frac = rank - lo
    return round(ordered[lo] + (ordered[hi] - ordered[lo]) * frac, 2)


class BenchmarkUtteranceSpec(BaseModel):
    """Single utterance specification in the multilingual voice benchmark manifest."""

    utterance_id: str
    split: str = Field(pattern="^(dev|held_out)$")
    audio_origin: str = Field(pattern="^(human_recorded|sarvam_tts_generated)$")
    language_code: str
    categories: list[str] = Field(default_factory=list)
    noisy: bool = False
    speaker_label: str | None = None
    audio_file: str | None = None
    reference_transcript: str
    expected_intent: str
    expected_facts: dict[str, Any] = Field(default_factory=dict)
    expected_ambiguous: bool = False
    notes: str = ""


class UtteranceEvaluationResult(BaseModel):
    """Observed evaluation result for one executed benchmark sample."""

    utterance_id: str
    split: str
    audio_origin: str
    language_code: str
    categories: list[str]
    noisy: bool
    observed_transcript: str | None = None
    wer: float | None = None
    cer: float | None = None
    speech_extraction_match: bool | None = None
    reference_transcript_extraction_match: bool | None = None
    confirmed_post_gate_match: bool | None = None
    monetary_match: bool | None = None
    employee_count_match: bool | None = None
    negation_or_correction_match: bool | None = None
    stt_latency_ms: int | None = None
    llm_speech_latency_ms: int | None = None
    llm_ref_latency_ms: int | None = None
    rule_latency_ms: float | None = None
    tts_latency_ms: int | None = None
    user_facing_turn_latency_ms: float | None = None
    end_to_end_latency_ms: float | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    error: str | None = None
