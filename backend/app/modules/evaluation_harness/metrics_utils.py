"""Shared statistics, latency, Wilson CI, and telemetry helpers for Phase 7 evaluation."""

from __future__ import annotations

import hashlib
import math
import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.modules.evaluation_harness.voice_metrics import percentile


def wilson_ci_95(successes: int, total: int) -> dict[str, Any] | None:
    """Compute exact Wilson score 95% confidence interval for a binomial proportion."""
    if total <= 0:
        return None
    z = 1.959963984540054
    p_hat = successes / float(total)
    denom = 1.0 + (z * z) / total
    center = (p_hat + (z * z) / (2.0 * total)) / denom
    half_width = (z * math.sqrt((p_hat * (1.0 - p_hat) + (z * z) / (4.0 * total)) / total)) / denom
    return {
        "proportion": round(p_hat, 4),
        "lower_95": round(max(0.0, center - half_width), 4),
        "upper_95": round(min(1.0, center + half_width), 4),
        "n": total,
    }


def precision_recall_f1(tp: int, fp: int, fn: int) -> dict[str, float | int | None]:
    """Compute precision, recall, and F1 without inventing denominators when empty."""
    prec = round(tp / float(tp + fp), 4) if (tp + fp) > 0 else None
    rec = round(tp / float(tp + fn), 4) if (tp + fn) > 0 else None
    if prec is not None and rec is not None and (prec + rec) > 0:
        f1: float | None = round(2.0 * prec * rec / (prec + rec), 4)
    elif prec == 0.0 and rec == 0.0:
        f1 = 0.0
    else:
        f1 = None
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": prec,
        "recall": rec,
        "f1": f1,
    }


def latency_summary(values_ms: list[int | float]) -> dict[str, float | int | None]:
    """Compute honest min, p50 (median), p95, max latency summary in milliseconds."""
    if not values_ms:
        return {
            "count": 0,
            "min_ms": None,
            "p50_ms": None,
            "p95_ms": None,
            "max_ms": None,
        }
    floats = [float(v) for v in values_ms]
    return {
        "count": len(floats),
        "min_ms": round(min(floats), 3),
        "p50_ms": percentile(floats, 50),
        "p95_ms": percentile(floats, 95),
        "max_ms": round(max(floats), 3),
    }


def sha256_file(path: Path) -> str:
    """Compute canonical SHA-256 hex digest of a dataset file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def current_git_commit_sha(repo_root: Path | None = None) -> str:
    """Return current git HEAD SHA or 'unknown' if unavailable."""
    root = repo_root or Path(__file__).resolve().parents[4]
    try:
        git_exe = shutil.which("git")
        if not git_exe:
            return "unknown"
        out = subprocess.check_output(  # noqa: S603
            [git_exe, "rev-parse", "HEAD"],
            cwd=str(root),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        return out.strip()
    except Exception:
        return "unknown"
