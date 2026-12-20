"""Reproducible Phase 7 Evaluation Harness CLI runner.

Usage:
    python scripts/run_phase7_evaluation.py --offline
    python scripts/run_phase7_evaluation.py --live --persist-db
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.core.security import AuthPrincipal, UserRole
from app.modules.evaluation_harness.runner import (
    ALL_PHASE7_SUITES,
    run_unified_phase7_evaluation,
    write_sanitized_report_artifacts,
)
from app.repositories.postgres_repo import PostgresCaseRepository


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Execute Phase 7 RegReady AI Evaluation Harness.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Invoke configured Gemini Vision OCR & Embeddings on retrieval/docintel suites.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Run offline harness + recorded TTS benchmarks without provider billing.",
    )
    parser.add_argument(
        "--suites",
        nargs="+",
        choices=list(ALL_PHASE7_SUITES),
        help="Optional subset of suites to execute.",
    )
    parser.add_argument(
        "--persist-db",
        action="store_true",
        help="Persist evaluation_runs and evaluation_case_results via least-privilege runtime.",
    )
    parser.add_argument("--admin-user-id", default="00000000-0000-4000-8000-000000000e05")
    args = parser.parse_args()

    live_mode = bool(args.live and not args.offline)
    settings = get_settings()
    run = await run_unified_phase7_evaluation(
        suites=args.suites,
        live=live_mode,
        settings=settings,
        triggered_by=args.admin_user_id,
    )
    json_path, csv_path = write_sanitized_report_artifacts(run)

    persisted_to_db = False
    if args.persist_db:
        if not settings.is_supabase_configured:
            raise RuntimeError("--persist-db requested but Supabase credentials are unconfigured.")
        repo = PostgresCaseRepository(settings)
        adm = AuthPrincipal(user_id=args.admin_user_id, role=UserRole.ADMIN)
        repo.save_evaluation_run(run, principal=adm)
        persisted_to_db = True

    summary = {
        "run_id": run.run_id,
        "execution_mode": run.execution_mode,
        "total_cases": run.total_cases,
        "passed_cases": run.passed_cases,
        "failed_cases": run.failed_cases,
        "pending_cases": run.pending_cases,
        "provider_error_cases": run.provider_error_cases,
        "dataset_sha256": run.dataset_sha256,
        "human_voice_evaluation_status": run.metrics.get("human_voice_evaluation_status"),
        "human_voice_recordings_count": run.metrics.get("human_voice_recordings_count"),
        "persisted_to_postgres": persisted_to_db,
        "json_report": str(json_path),
        "csv_report": str(csv_path),
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(_main())
