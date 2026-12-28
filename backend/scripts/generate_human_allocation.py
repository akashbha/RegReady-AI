"""Programmatically generate the canonical 66-prompt speaker allocation CSV and Markdown plan."""

from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from app.modules.evaluation_harness.human_prompts import (  # noqa: E402
    CanonicalHumanPrompt,
    load_canonical_human_prompts,
)

PLAN_MD_PATH = REPO_ROOT / "docs" / "phase7-human-recording-collection-plan.md"
ALLOC_CSV_PATH = REPO_ROOT / "docs" / "phase7-human-recording-allocation.csv"


def build_speaker_allocation() -> list[dict[str, Any]]:
    """Assign all 66 canonical prompts to 12 language-matched speakers with zero split overlap."""
    manifest = load_canonical_human_prompts()

    # Pool speakers strictly per (split, language_code)
    dev_pools: dict[str, list[str]] = {
        "en-IN": ["SPK-01", "SPK-02"],
        "hi-IN": ["SPK-03", "SPK-04", "SPK-05"],
        "kn-IN": ["SPK-06", "SPK-07", "SPK-08"],
    }
    held_out_pools: dict[str, list[str]] = {
        "en-IN": ["SPK-09"],
        "hi-IN": ["SPK-10", "SPK-11"],
        "kn-IN": ["SPK-12"],
    }

    counters: dict[tuple[str, str], int] = defaultdict(int)
    rows: list[dict[str, Any]] = []

    for p in manifest.prompts:
        pools = dev_pools if p.split == "dev" else held_out_pools
        candidates = pools[p.language_code]
        idx = counters[(p.split, p.language_code)] % len(candidates)
        counters[(p.split, p.language_code)] += 1
        spk = candidates[idx]
        rows.append(
            {
                "speaker_label": spk,
                "language_code": p.language_code,
                "script_variant": p.script_variant,
                "split": p.split,
                "utterance_id": p.utterance_id,
                "acoustic_condition": p.acoustic_condition,
                "noisy": p.noisy,
                "categories": ",".join(p.categories),
                "reference_transcript": p.reference_transcript,
                "expected_filename": f"{spk}_{p.utterance_id}.wav",
            }
        )

    # Sort deterministically by speaker then utterance_id
    rows.sort(key=lambda r: (r["speaker_label"], r["utterance_id"]))
    return rows


def verify_allocation_invariants(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Assert canonical 66-prompt coverage, split separation, and language consistency."""
    manifest = load_canonical_human_prompts()
    seen_ids: set[str] = set()
    splits_by_speaker: dict[str, set[str]] = defaultdict(set)

    for r in rows:
        uid = r["utterance_id"]
        if uid in seen_ids:
            raise ValueError(f"Duplicate prompt assignment: {uid}")
        seen_ids.add(uid)
        p: CanonicalHumanPrompt = manifest.by_id[uid]
        if r["split"] != p.split:
            raise ValueError(f"Split mismatch for {uid}: {r['split']} != {p.split}")
        if r["language_code"] != p.language_code:
            raise ValueError(
                f"Language mismatch for {uid}: {r['language_code']} != {p.language_code}"
            )
        if r["reference_transcript"] != p.reference_transcript:
            raise ValueError(f"Transcript mismatch for {uid}")
        splits_by_speaker[r["speaker_label"]].add(r["split"])

    if seen_ids != set(manifest.by_id.keys()):
        missing = sorted(set(manifest.by_id.keys()) - seen_ids)
        raise ValueError(f"Missing canonical prompts in allocation: {missing}")

    overlaps = [s for s, sps in splits_by_speaker.items() if len(sps) > 1]
    if overlaps:
        raise ValueError(f"Speaker split overlap detected: {overlaps}")

    return {
        "total_assignments": len(rows),
        "unique_prompts": len(seen_ids),
        "unique_speakers": len(splits_by_speaker),
        "dev_assignments": sum(1 for r in rows if r["split"] == "dev"),
        "held_out_assignments": sum(1 for r in rows if r["split"] == "held_out"),
        "source_sha256": manifest.source_sha256,
    }


def write_outputs() -> None:
    rows = build_speaker_allocation()
    stats = verify_allocation_invariants(rows)

    ALLOC_CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "speaker_label",
        "language_code",
        "script_variant",
        "split",
        "utterance_id",
        "acoustic_condition",
        "noisy",
        "categories",
        "reference_transcript",
        "expected_filename",
    ]
    with ALLOC_CSV_PATH.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    by_spk: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_spk[r["speaker_label"]].append(r)

    md_lines = [
        "# RegReady AI — Phase 7 Consenting Human Voice Collection Plan",
        "",
        "> Generated programmatically from canonical "
        "`backend/benchmarks/human_recording_kit/scripted_prompts.json` "
        f"(SHA-256 `{stats['source_sha256']}`).",
        "",
        "**Status:** `pending_consenting_speakers` (**0 genuine human recordings collected**)  ",
        f"**Total Unique Canonical Prompts:** **{stats['total_assignments']}** "
        f"(`{stats['dev_assignments']}` `dev` + `{stats['held_out_assignments']}` `held_out`)  ",
        f"**Allocated Anonymous Volunteers:** **{stats['unique_speakers']}** "
        "(`SPK-01`–`SPK-08` `dev`, `SPK-09`–`SPK-12` `held_out`; **zero split overlap**)  ",
        "**Machine-Readable Allocation:** "
        "[phase7-human-recording-allocation.csv](phase7-human-recording-allocation.csv)",
        "",
        "## 1. Speaker Allocation Summary",
        "",
        "| Speaker | Split | Language(s) | Count | Assigned Prompt IDs |",
        "| :--- | :--- | :--- | :---: | :--- |",
    ]
    for spk in sorted(by_spk.keys()):
        items = by_spk[spk]
        split = items[0]["split"]
        langs = ", ".join(sorted({i["language_code"] for i in items}))
        ids = ", ".join(f"`{i['utterance_id']}`" for i in items)
        md_lines.append(f"| `{spk}` | `{split}` | `{langs}` | {len(items)} | {ids} |")

    md_lines.extend(
        [
            "",
            "## 2. Consent, File Naming & Portal / CLI Workflow",
            "",
            "1. **Browser Portal (Phase 7.2):** Invite each volunteer to `/research/voice` using "
            "a single-speaker revocable invitation generated in `/admin/voice-research`.",
            "2. **Local CLI Alternative (`d:\\EY-Hackathon\\backend`):**",
            "",
            "```powershell",
            r"cd d:\EY-Hackathon\backend",
            r".\.venv\Scripts\python.exe scripts\collect_human_voice_sample.py `",
            "  --speaker-label SPK-01 `",
            "  --utterance-id VB-EN-01 `",
            r"  --audio-file .\path\to\SPK-01_VB-EN-01.wav `",
            "  --split dev `",
            "  --consent-recorded `",
            "  --adult-confirmed `",
            "  --sarvam-llm-disclosed `",
            "  --fictional-only-confirmed",
            "```",
            "",
            "```powershell",
            r"cd d:\EY-Hackathon\backend",
            r".\.venv\Scripts\python.exe scripts\collect_human_voice_sample.py --validate-only",
            "```",
            "",
            "3. **Privacy Rule:** Never commit genuine recordings (`human_audio/`), consent "
            "records (`human_consent_records/`), or `human_benchmark_manifest.json`.",
            "",
        ]
    )
    PLAN_MD_PATH.write_text("\n".join(md_lines), encoding="utf-8")
    print("Generated:", PLAN_MD_PATH, "and", ALLOC_CSV_PATH, stats)


if __name__ == "__main__":
    write_outputs()
