"""Checker invocation: the AnTT checker is the only judge.

Exit statuses (from the AnTT skill): 0 accepted, 1 refused, 2 wrong
call, 3 a limit was met. Exit 3 is *not* a refusal -- it says nothing
against the text; the attempt loop handles it under the limit protocol.

A verdict of record follows the design's protocol, in a fresh cache:

1. ``antt check`` on the goal's project, empty cache, no ``--allow-holes``
   -- exit 0 required.
2. Axiom audit: the proved declaration's transitive axiom list must be
   within the goal's admitted set.
3. Statement integrity: ``antt print --standalone`` output is captured
   and hashed into the receipt.
4. Strong tier: the slow kernel (``antt-core``, the verified kernel)
   rechecks the result from the fresh cache.

Explicitly never a verdict of record: a check under ``--allow-holes``,
a verdict from a warm or shared cache, or a verdict under
``--interfaces`` without ``--recheck-links``.
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .config import VerdictPolicy
from .goals import sha256_text


class CheckOutcome(Enum):
    ACCEPTED = 0
    REFUSED = 1
    WRONG_CALL = 2
    LIMIT = 3
    MISSING = -1  # checker binary not available
    TIMEOUT = -2


@dataclass
class CheckResult:
    outcome: CheckOutcome
    exit_code: int | None
    stdout: str
    stderr: str
    seconds: float

    @property
    def text(self) -> str:
        return f"{self.stdout}\n{self.stderr}"

    def first_refusal_sentence(self) -> str:
        """The first sentence of the first refusal -- the highest-value
        feedback line for the next attempt."""
        for line in self.text.splitlines():
            line = line.strip()
            if line:
                return line.split(". ")[0].rstrip(".") + "."
        return ""


def _run(cmd: list[str], *, env: dict[str, str], timeout: float) -> CheckResult:
    start = time.monotonic()
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, env=env, timeout=timeout
        )
        seconds = time.monotonic() - start
        try:
            outcome = CheckOutcome(proc.returncode)
        except ValueError:
            outcome = CheckOutcome.REFUSED if proc.returncode != 0 else CheckOutcome.ACCEPTED
        return CheckResult(outcome, proc.returncode, proc.stdout, proc.stderr, seconds)
    except FileNotFoundError:
        return CheckResult(CheckOutcome.MISSING, None, "", f"not found: {cmd[0]}", 0.0)
    except subprocess.TimeoutExpired as exc:
        return CheckResult(
            CheckOutcome.TIMEOUT,
            None,
            (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""),
            (exc.stderr or b"").decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or ""),
            time.monotonic() - start,
        )


@dataclass
class Checker:
    """A located pair of checker binaries (``antt`` and ``antt-core``)."""

    antt: Path
    antt_core: Path | None = None

    def _env(self, cache_dir: Path | None) -> dict[str, str]:
        env = dict(os.environ)
        if cache_dir is not None:
            env["ANTT_CACHE_DIR"] = str(cache_dir)
        return env

    def check(
        self,
        target: str | Path,
        *,
        allow_holes: bool = False,
        fresh_cache: bool = False,
        step_limit: int | None = None,
        timeout: float = 3600.0,
    ) -> CheckResult:
        cmd = [str(self.antt), "check"]
        if allow_holes:
            cmd.append("--allow-holes")
        cache_dir: Path | None = None
        if fresh_cache:
            cache_dir = Path(tempfile.mkdtemp(prefix="antt-cache-"))
            cmd.append("--no-cache")
        if step_limit is not None:
            cmd += ["--step-limit", str(step_limit)]
        cmd.append(str(target))
        return _run(cmd, env=self._env(cache_dir), timeout=timeout)

    def info(self, location: str, *, timeout: float = 300.0) -> CheckResult:
        """Goal state at one hole: ``antt info FILE:line:col``."""
        return _run(
            [str(self.antt), "info", location], env=self._env(None), timeout=timeout
        )

    def print_standalone(
        self, file: str | Path, theorem: str, *, timeout: float = 300.0
    ) -> CheckResult:
        return _run(
            [str(self.antt), "print", "--standalone", str(file), theorem],
            env=self._env(None),
            timeout=timeout,
        )

    def report(self, *, timeout: float = 120.0) -> CheckResult:
        """``antt report`` -- carries the kernel build stamp for receipts."""
        return _run([str(self.antt), "report"], env=self._env(None), timeout=timeout)

    def kernel_build_stamp(self) -> str | None:
        res = self.report()
        if res.outcome is not CheckOutcome.ACCEPTED:
            return None
        m = re.search(r"antt\.kernel_build[:\s]+(\S+)", res.text)
        return m.group(1) if m else None

    def slow_kernel_recheck(
        self,
        name: str,
        cache_dir: Path,
        *,
        admitted_axioms: tuple[str, ...] = (),
        timeout: float = 3600.0,
    ) -> CheckResult:
        """``antt-core --show NAME CACHE`` -- the strong verdict tier.

        ``antt-core`` does not read the project file, so the flags are
        passed explicitly: native extensions are allowed, and axioms
        only when the goal's admitted set is non-empty.
        """
        if self.antt_core is None:
            return CheckResult(
                CheckOutcome.MISSING, None, "", "antt-core not configured", 0.0
            )
        cmd = [str(self.antt_core), "--show", name, str(cache_dir), "--allow-native-ext"]
        if admitted_axioms:
            cmd.append("--allow-axioms")
        return _run(cmd, env=self._env(None), timeout=timeout)


# ---------------------------------------------------------------------------
# Verdict of record
# ---------------------------------------------------------------------------

_AXIOM_LINE_RE = re.compile(r"axiom", re.IGNORECASE)
_AXIOM_NAME_RE = re.compile(r"(?:Prim\.Axiom|Coded|core)\.[\w.]+")


@dataclass
class AxiomAudit:
    status: str  # "clean" | "violations" | "not-run"
    axioms_found: list[str] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)


def axiom_audit(check_text: str, admitted: tuple[str, ...]) -> AxiomAudit:
    """Scan a check's output for the axioms the declaration rests on.

    The checker lists every axiom used, transitively. Any found axiom
    outside the admitted set is a violation. (Output-shape assumption
    to be confirmed against the real checker on the runner: axiom names
    appear on lines mentioning "axiom".)
    """
    found: list[str] = []
    for line in check_text.splitlines():
        if _AXIOM_LINE_RE.search(line):
            found.extend(_AXIOM_NAME_RE.findall(line))
    found = sorted(set(found))
    violations = [a for a in found if a not in admitted]
    return AxiomAudit(
        status="violations" if violations else "clean",
        axioms_found=found,
        violations=violations,
    )


@dataclass
class Verdict:
    outcome: str  # "closed-slow-kernel" | "closed-fast-kernel" | "open"
    statement_sha256: str | None
    audit: AxiomAudit
    check: CheckResult
    slow_kernel: CheckResult | None
    cache_dir: Path | None


def verdict_of_record(
    checker: Checker,
    project_dir: Path,
    *,
    theorem: str,
    statement_file: Path,
    policy: VerdictPolicy = VerdictPolicy(),
) -> Verdict:
    """Run the full verdict-of-record protocol for one goal project.

    ``project_dir`` is the goal's (standalone-extracted) AnTT project;
    ``statement_file`` + ``theorem`` identify the declaration for the
    ``antt print --standalone`` statement of record.
    """
    if not policy.require_fresh_cache:
        raise ValueError("verdicts of record require a fresh cache")

    cache_dir = Path(tempfile.mkdtemp(prefix="antt-verdict-cache-"))
    env = dict(os.environ)
    env["ANTT_CACHE_DIR"] = str(cache_dir)
    cmd = [str(checker.antt), "check", "--no-cache", str(project_dir)]
    check = _run(cmd, env=env, timeout=3600.0)

    if check.outcome is not CheckOutcome.ACCEPTED:
        return Verdict("open", None, AxiomAudit("not-run"), check, None, cache_dir)

    audit = axiom_audit(check.text, policy.admitted_axioms)
    if audit.status == "violations":
        return Verdict("open", None, audit, check, None, cache_dir)

    printed = checker.print_standalone(statement_file, theorem)
    if printed.outcome is not CheckOutcome.ACCEPTED:
        return Verdict("open", None, audit, check, None, cache_dir)
    statement_hash = sha256_text(printed.stdout)

    slow = checker.slow_kernel_recheck(
        theorem, cache_dir, admitted_axioms=policy.admitted_axioms
    )
    tier = (
        "closed-slow-kernel"
        if slow.outcome is CheckOutcome.ACCEPTED
        else "closed-fast-kernel"
    )
    return Verdict(tier, statement_hash, audit, check, slow, cache_dir)
