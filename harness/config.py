"""Harness configuration: budgets and verdict policy defaults.

The budget defaults are the design's per-goal caps. They are recorded in
every receipt so a verdict can be read against the config in force when
it was produced.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Budgets:
    """Per-goal attempt budgets."""

    max_attempts: int = 25
    wall_clock_minutes: int = 60
    max_step_limit_raises: int = 2
    # AnTT's documented per-declaration default step limit. A raised
    # limit multiplies this; each raise must be justified in the log by
    # input-size growth.
    default_step_limit: int = 50_000_000
    step_limit_raise_factor: int = 10


@dataclass(frozen=True)
class VerdictPolicy:
    """What a goal class must satisfy for a verdict of record."""

    # Axioms the proved declaration may rest on, transitively. First-party
    # Solana-side goals: axiom-free or it does not count.
    admitted_axioms: tuple[str, ...] = ()
    # A verdict of record is only ever taken from a fresh cache.
    require_fresh_cache: bool = True


@dataclass(frozen=True)
class HarnessConfig:
    budgets: Budgets = field(default_factory=Budgets)
    verdict: VerdictPolicy = field(default_factory=VerdictPolicy)


DEFAULT_CONFIG = HarnessConfig()
