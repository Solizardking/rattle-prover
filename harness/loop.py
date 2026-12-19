"""The attempt loop.

Per goal: assemble context, take a proposal, run it through the policy
gate (violations are logged as policy violations and never reach the
checker), submit to the checker, and feed the verdict back -- the first
refusal's first sentence, the goal state at the first remaining hole,
and any counterexample values the checker printed.

Budgets: at most ``max_attempts`` checker submissions and
``wall_clock_minutes`` per goal; at most ``max_step_limit_raises``
raised-limit retries, each justified in the log by input-size growth.
Exit 3 (a limit was met) is handled under the limit protocol, not
counted as a refusal. Exhaustion reports the goal open, with the last
refusal attached -- never silently dropped.

P1: the loop is complete as control flow, but the only proposer is the
disabled seam, so a P1 run terminates immediately with the seam's
explanation. That is the intended scaffold behavior.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from .checker import Checker, CheckOutcome
from .config import Budgets
from .goals import Goal
from .policy import Violation, check_proposal
from .proposer import AttemptFeedback, ModelSeamDisabled, Proposal, Proposer, ProposerContext


@dataclass
class AttemptRecord:
    attempt: int
    kind: str  # "checker" | "policy-violation" | "seam-disabled"
    outcome: str
    detail: str = ""
    checker_seconds: float = 0.0
    step_limit: int | None = None


@dataclass
class LoopResult:
    goal_id: str
    status: str  # "closed" | "open" | "seam-disabled"
    attempts: list[AttemptRecord] = field(default_factory=list)
    policy_violations: int = 0
    step_limit_raises_used: int = 0
    checker_seconds: float = 0.0
    last_refusal: str = ""


class AttemptLoop:
    def __init__(
        self,
        checker: Checker,
        proposer: Proposer,
        budgets: Budgets = Budgets(),
    ) -> None:
        self.checker = checker
        self.proposer = proposer
        self.budgets = budgets

    def run(
        self,
        goal: Goal,
        *,
        baseline_files: dict[str, str],
        statement_text: str,
        workdir: Path,
    ) -> LoopResult:
        """Run the loop for one goal.

        ``baseline_files`` is the goal project's current file set;
        ``workdir`` is a scratch copy the loop may write proposals into
        before checking. In P1 the disabled proposer ends the run at
        the first proposal request.
        """
        result = LoopResult(goal_id=goal.goal_id, status="open")
        history: list[AttemptFeedback] = []
        deadline = time.monotonic() + self.budgets.wall_clock_minutes * 60
        step_limit: int | None = None
        submissions = 0

        while submissions < self.budgets.max_attempts:
            if time.monotonic() > deadline:
                break
            context = ProposerContext(
                goal_id=goal.goal_id,
                statement_text=statement_text,
                checker_context="",
                history=history,
            )
            try:
                proposal = self.proposer.propose(context)
            except ModelSeamDisabled as exc:
                result.status = "seam-disabled"
                result.attempts.append(
                    AttemptRecord(len(result.attempts) + 1, "seam-disabled", str(exc))
                )
                return result

            violations = check_proposal(
                baseline_files,
                proposal.files,
                goal_declaration=goal.declaration,
                goal_statement_sha256=goal.statement_sha256,
                admitted_axioms=goal.axioms_admitted,
            )
            if violations:
                result.policy_violations += len(violations)
                detail = "; ".join(f"{v.rule}: {v.detail}" for v in violations)
                result.attempts.append(
                    AttemptRecord(
                        len(result.attempts) + 1, "policy-violation", "rejected", detail
                    )
                )
                history.append(
                    AttemptFeedback(len(history) + 1, "policy-violation", detail)
                )
                continue

            check = self._submit(proposal, workdir, step_limit)
            submissions += 1
            result.checker_seconds += check.seconds
            result.attempts.append(
                AttemptRecord(
                    len(result.attempts) + 1,
                    "checker",
                    check.outcome.name,
                    check.first_refusal_sentence(),
                    check.seconds,
                    step_limit,
                )
            )

            if check.outcome is CheckOutcome.ACCEPTED:
                result.status = "closed"
                return result
            if check.outcome is CheckOutcome.LIMIT:
                history.append(
                    AttemptFeedback(len(history) + 1, "limit", check.first_refusal_sentence())
                )
                raised = self._maybe_raise_limit(proposal, result, step_limit)
                if raised is None:
                    break
                step_limit = raised
                continue

            result.last_refusal = check.first_refusal_sentence()
            history.append(
                AttemptFeedback(
                    len(history) + 1, check.outcome.name, result.last_refusal
                )
            )

        return result

    def _submit(
        self, proposal: Proposal, workdir: Path, step_limit: int | None
    ):
        for rel, text in proposal.files.items():
            target = workdir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return self.checker.check(workdir, step_limit=step_limit)

    def _maybe_raise_limit(
        self, proposal: Proposal, result: LoopResult, current: int | None
    ) -> int | None:
        if result.step_limit_raises_used >= self.budgets.max_step_limit_raises:
            return None
        if not proposal.step_limit_raise_justification:
            return None
        base = current or self.budgets.default_step_limit
        result.step_limit_raises_used += 1
        return base * self.budgets.step_limit_raise_factor
