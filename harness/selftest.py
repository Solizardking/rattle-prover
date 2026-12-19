"""Deterministic self-tests for the harness's pure-Python parts.

No checker, no network, no model. These run in CI as a real pass/fail
gate: if the policy gate or the manifest handling breaks, CI goes red.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from .checker import AxiomAudit, CheckOutcome, CheckResult, Verdict
from .config import Budgets
from .inventory import inventory_tree, select_sample
from .goals import Goal, extract_ensures, find_holes, is_stub_proof
from .policy import check_proposal
from .receipts import build_receipt, receipt_filename, write_receipt

_RT = """#[total]
pub fn is_expired(has_expiry: bool, expiry: i64, now: i64) -> bool
    ensures past_is_expired { has_expiry \u2261 true \u2192 result \u2261 true }
{
    true
}
"""

_STUB = "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n"


def _baseline() -> dict[str, str]:
    return {
        "src/lib.rt": _RT,
        "proofs/Lib.antt": _STUB,
        "antt-project.json": "{}\n",
    }


def _goal() -> Goal:
    clause = extract_ensures(_RT)[0]
    return Goal(
        goal_id="selftest@00000000:src/lib.rt#is_expired.past_is_expired",
        repo="selftest",
        commit="0" * 40,
        path="src/lib.rt",
        declaration="is_expired.past_is_expired",
        statement_sha256=clause.statement_sha256,
        extraction="standalone-extracted",
    )


def test_extraction() -> None:
    clauses = extract_ensures(_RT)
    assert len(clauses) == 1 and clauses[0].clause == "past_is_expired"
    assert clauses[0].function == "is_expired"
    assert find_holes("theorem t : P := ?main\n") == ["main"]
    assert is_stub_proof(_STUB)
    assert not is_stub_proof("theorem t : P := proof_body\n")


def test_policy_gate() -> None:
    goal = _goal()
    base = _baseline()

    # Proof-body-only edit: passes.
    ok = dict(base)
    ok["proofs/Lib.antt"] = "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n-- work\n"
    assert check_proposal(base, ok, goal_declaration=goal.declaration,
                          goal_statement_sha256=goal.statement_sha256) == []

    # Weakened ensures: rejected (statement changed + clause altered).
    weak = dict(base)
    weak["src/lib.rt"] = _RT.replace("result \u2261 true", "result \u2261 result")
    rules = {v.rule for v in check_proposal(base, weak, goal_declaration=goal.declaration,
                                           goal_statement_sha256=goal.statement_sha256)}
    assert "statement-changed" in rules and "clause-altered" in rules

    # unproved marker: rejected.
    cheat = dict(base)
    cheat["proofs/Lib.antt"] = "theorem t := unproved\n"
    rules = {v.rule for v in check_proposal(base, cheat, goal_declaration=goal.declaration,
                                            goal_statement_sha256=goal.statement_sha256)}
    assert "unproved marker" in rules

    # proved = False: rejected.
    cheat2 = dict(base)
    cheat2["proofs/Lib.antt"] = "x := proved = False\n"
    rules = {v.rule for v in check_proposal(base, cheat2, goal_declaration=goal.declaration,
                                            goal_statement_sha256=goal.statement_sha256)}
    assert "proved set to false" in rules

    # Axiom smuggled through the project file: rejected.
    smuggle = dict(base)
    smuggle["antt-project.json"] = json.dumps({"axioms": ["Prim.Axiom.ac"]}) + "\n"
    rules = {v.rule for v in check_proposal(base, smuggle, goal_declaration=goal.declaration,
                                            goal_statement_sha256=goal.statement_sha256)}
    assert "axiom-not-admitted" in rules


def test_budgets_and_receipt() -> None:
    budgets = Budgets()
    assert (budgets.max_attempts, budgets.wall_clock_minutes,
            budgets.max_step_limit_raises) == (25, 60, 2)

    goal = _goal()
    check = CheckResult(CheckOutcome.ACCEPTED, 0, "", "", 0.25)
    verdict = Verdict("closed-fast-kernel", "a" * 64, AxiomAudit("clean"), check, None, None)
    receipt = build_receipt(
        goal, verdict,
        checker_kernel_build=None,
        proof_text_sha256="b" * 64,
        proof_lives_at=None,
        attempts=[{"exit_code": 0}],
        policy_violations=0,
        budgets=budgets,
        step_limit_raises_used=0,
        checker_seconds=0.25,
        started_at="2026-01-01T00:00:00+00:00",
    )
    assert receipt["verdict"]["outcome"] == "closed-fast-kernel"
    assert receipt["verdict"]["axioms_admitted"] == []
    assert receipt["attempts"]["count"] == 1
    assert receipt_filename(goal.goal_id).endswith(".json")
    with tempfile.TemporaryDirectory() as tmp:
        written = write_receipt(Path(tmp), receipt)
        assert written.is_file()
        json.loads(written.read_text(encoding="utf-8"))


def test_inventory() -> None:
    files = [
        {"path": f"area/F{i}.antt", "size": i, "sha256": f"{i:064x}"}
        for i in range(10)
    ]
    sample = select_sample(files, "seed", 4)
    assert len(sample) == 4
    # Deterministic: same selection regardless of input order.
    assert select_sample(list(reversed(files)), "seed", 4) == sample
    # A different seed is a different draw (overwhelmingly likely).
    assert select_sample(files, "other-seed", 4) != sample
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "sub").mkdir()
        (root / "a.antt").write_text("x")
        (root / "sub" / "b.antt").write_text("yy")
        inv = inventory_tree(root, root)
        assert inv["file_count"] == 2 and inv["total_bytes"] == 3
        assert [f["path"] for f in inv["files"]] == ["a.antt", "sub/b.antt"]


def run_all() -> int:
    test_extraction()
    test_policy_gate()
    test_budgets_and_receipt()
    test_inventory()
    print("selftest: all tests passed")
    return 0
