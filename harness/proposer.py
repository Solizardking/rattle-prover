"""The proposal seam.

The proposer is an agent (later, optionally, a fine-tuned model) whose
context is assembled per goal: the goal statement and the checker's
printed context copied verbatim, the attempt history with the first
sentence of each refusal, and lemma-search results. Proposals are plain
text edits to the proof files.

P1: the seam exists and is DISABLED. No model is called anywhere in
this scaffold. P2 wires a routed model behind this interface.
"""

from __future__ import annotations

from dataclasses import dataclass, field


class ModelSeamDisabled(RuntimeError):
    """Raised by the P1 proposer: the model seam is stubbed off."""


@dataclass
class AttemptFeedback:
    attempt: int
    outcome: str  # checker outcome name, or "policy-violation"
    first_refusal_sentence: str = ""
    hole_goal_state: str = ""  # verbatim `antt info` output at the first hole
    counterexample_values: str = ""  # values the checker printed, verbatim


@dataclass
class ProposerContext:
    goal_id: str
    statement_text: str  # the goal statement, verbatim
    checker_context: str  # facts as printed by the checker, verbatim
    history: list[AttemptFeedback] = field(default_factory=list)
    lemma_candidates: list[str] = field(default_factory=list)


@dataclass
class Proposal:
    """A candidate edit: repo-relative path -> full new file text."""

    files: dict[str, str]
    step_limit_raise_justification: str | None = None


class Proposer:
    """Interface for proposal sources."""

    def propose(self, context: ProposerContext) -> Proposal:
        raise NotImplementedError


class DisabledProposer(Proposer):
    """P1 placeholder. Any proving attempt stops here, honestly."""

    def propose(self, context: ProposerContext) -> Proposal:
        raise ModelSeamDisabled(
            "model seam disabled in P1: the harness scaffold ships without "
            "a proposer; wiring a routed model is P2 work"
        )
