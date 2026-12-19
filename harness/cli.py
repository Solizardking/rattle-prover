"""Command line: listing, self-test, the checker-only CI report, and
the runner-side freeze inventory.

The CI report is deliberately honest about what P1 can and cannot do:
it lists the extracted goals, verifies extraction fidelity against a
pinned source checkout when one is provided, attempts the regression
gate when a checker binary is provided, and reports every first-party
goal as not-yet-checked with the reason. Nothing in P1 claims a proof.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .checker import Checker, CheckOutcome
from .goals import Manifest, check_extraction_fidelity
from .inventory import build_inventory
from .selftest import run_all as run_selftest

NOT_CHECKED_REASON = (
    "standalone extraction recorded and hash-pinned; no verdict-of-record "
    "run has been made -- this CI is checker-only and the model seam is "
    "disabled in P1 (proving runs are P2)"
)


def _notice(message: str) -> None:
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::notice::{message}")
    print(f"NOTICE: {message}")


def cmd_list_goals(args: argparse.Namespace) -> int:
    manifest = Manifest.load(Path(args.manifest))
    print(f"manifest: frozen={manifest.frozen} version={manifest.raw.get('manifest_version')}")
    for goal in manifest.goals():
        print(f"goal {goal.goal_id} [{goal.status}]")
    for gate in manifest.regression_gates():
        print(f"gate {gate.get('name')} [{gate.get('status')}]")
    return 0


def cmd_selftest(_args: argparse.Namespace) -> int:
    return run_selftest()


def cmd_ci_report(args: argparse.Namespace) -> int:
    manifest = Manifest.load(Path(args.manifest))
    source_root = Path(args.rattle_clawd) if args.rattle_clawd else None

    print("== extraction listing ==")
    goals = manifest.goals()
    for goal in goals:
        print(f"goal {goal.goal_id}")
        print(f"  statement_sha256 {goal.statement_sha256}")
        print(f"  status: not-yet-checked -- {NOT_CHECKED_REASON}")

    if source_root is not None:
        print("== extraction fidelity ==")
        for res in check_extraction_fidelity(manifest, source_root):
            state = "match" if not res.mismatched and not res.missing else "MISMATCH"
            print(
                f"  {res.path}: {state} "
                f"(matched={len(res.matched_goal_ids)} mismatched={res.mismatched} "
                f"missing={res.missing})"
            )
            if state != "match":
                _notice(f"extraction fidelity mismatch in {res.path}")
    else:
        _notice("extraction fidelity not run: no source checkout provided")

    print("== regression gates ==")
    checker = Checker(Path(args.antt)) if args.antt else None
    for gate in manifest.regression_gates():
        name = gate.get("name", "?")
        if gate.get("kind") != "proof-tree":
            _notice(f"gate {name}: {gate.get('status')} -- {gate.get('note', '')}")
            continue
        if checker is None or source_root is None:
            _notice(f"gate {name}: not run -- checker binary or source checkout not provided")
            continue
        target = source_root / gate["path"]
        result = checker.check(target, fresh_cache=True, timeout=3600.0)
        if result.outcome is CheckOutcome.ACCEPTED:
            print(f"gate {name}: reproduced (checker accepted the intact tree)")
        elif result.outcome is CheckOutcome.MISSING:
            _notice(f"gate {name}: checker binary not available")
        else:
            first = result.first_refusal_sentence()
            _notice(
                f"gate {name}: not reproduced standalone -- native crate "
                f"re-check requires the Rattle toolchain (proofs import "
                f"compiler-generated modules); checker said: {first}"
            )

    print("== summary ==")
    print(f"{len(goals)} first-party goals listed, 0 checked, 0 claimed closed.")
    return 0


def cmd_freeze_inventory(args: argparse.Namespace) -> int:
    import json

    inventory = build_inventory(Path(args.rattle_clawd))
    out = Path(args.out)
    out.write_text(json.dumps(inventory, indent=2, sort_keys=True) + "\n")
    accept = inventory["fixtures_surface_accept"]
    mathlib = inventory["mathlib"]
    print(f"fixtures surface/accept: {accept['file_count']} files, "
          f"{accept['total_bytes']} bytes")
    print(f"mathlib src: {mathlib['file_count']} files, "
          f"{mathlib['total_bytes']} bytes, "
          f"{len(mathlib['areas'])} areas")
    print(f"inventory written to {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list-goals", help="list manifest goals and gates")
    p_list.add_argument("--manifest", required=True)
    p_list.set_defaults(func=cmd_list_goals)

    p_self = sub.add_parser("selftest", help="run the deterministic self-tests")
    p_self.set_defaults(func=cmd_selftest)

    p_ci = sub.add_parser("ci-report", help="checker-only CI report")
    p_ci.add_argument("--manifest", required=True)
    p_ci.add_argument("--antt", help="path to the antt binary")
    p_ci.add_argument("--rattle-clawd", help="path to a goal-source checkout at the manifest pin")
    p_ci.set_defaults(func=cmd_ci_report)

    p_inv = sub.add_parser(
        "freeze-inventory",
        help="list the pinned trees and emit the P1 freeze values (JSON)",
    )
    p_inv.add_argument("--rattle-clawd", required=True,
                       help="path to a goal-source checkout at the manifest pin")
    p_inv.add_argument("--out", required=True, help="where to write the JSON")
    p_inv.set_defaults(func=cmd_freeze_inventory)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
