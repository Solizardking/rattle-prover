"""Receipts: one per goal per terminal outcome.

A receipt is a claim about a checker run: the goal pinned by repo,
commit, path, and statement hash; the verdict at its named tier; the
axioms admitted; the proof's hash and where it lives. Anyone with the
pins and a runner can reproduce it -- that reproducibility, not the
file, is the evidence.

Receipts are append-only and carry hashes and public pins only: no
local paths, no hostnames (public-repo care rule). The runner is
recorded as a platform class only.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .checker import Verdict
from .config import Budgets
from .goals import Goal

RECEIPT_VERSION = 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_receipt(
    goal: Goal,
    verdict: Verdict,
    *,
    checker_kernel_build: str | None,
    proof_text_sha256: str | None,
    proof_lives_at: dict | None,
    attempts: list[dict],
    policy_violations: int,
    budgets: Budgets,
    step_limit_raises_used: int,
    checker_seconds: float,
    started_at: str,
    extraction: str | None = None,
) -> dict:
    return {
        "receipt_version": RECEIPT_VERSION,
        "goal_id": goal.goal_id,
        "source": {
            "repo": goal.repo,
            "commit": goal.commit,
            "path": goal.path,
            "declaration": goal.declaration.rsplit(".", 1)[0],
            "ensures_clause": goal.declaration.rsplit(".", 1)[-1],
        },
        "statement_sha256": verdict.statement_sha256,
        "extraction": extraction or goal.extraction,
        "verdict": {
            "outcome": verdict.outcome,
            "checker_binary": "antt",
            "checker_kernel_build": checker_kernel_build,
            "cache": "fresh",
            "axioms_admitted": list(verdict.audit.axioms_found),
            "slow_kernel_recheck": {
                "tool": "antt-core",
                "ran": verdict.slow_kernel is not None,
                "name_checked": goal.declaration.rsplit(".", 1)[0],
            },
        },
        "proof": {
            "text_sha256": proof_text_sha256,
            "lives_at": proof_lives_at,
        },
        "attempts": {
            "count": len(attempts),
            "exit_codes": [a.get("exit_code") for a in attempts],
            "policy_violations": policy_violations,
        },
        "budgets": {
            "max_attempts": budgets.max_attempts,
            "wall_clock_minutes": budgets.wall_clock_minutes,
            "step_limit_raises_used": step_limit_raises_used,
        },
        "checker_seconds": checker_seconds,
        "timestamps": {"started_at": started_at, "finished_at": _now()},
        "runner": {"platform": "x86_64-linux"},
    }


def receipt_filename(goal_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", goal_id)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{safe}-{stamp}.json"


def write_receipt(directory: Path, receipt: dict) -> Path:
    """Append-only: refuses to overwrite an existing receipt file."""
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / receipt_filename(receipt["goal_id"])
    if target.exists():
        raise FileExistsError(f"receipt already exists: {target.name}")
    target.write_text(
        json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return target
