"""The pre-checker policy gate.

A proposal that games the statement is rejected by the harness *before*
the checker ever sees it, and the attempt is logged as a policy
violation, not a failure. The prohibitions, adopted from the Rattle
skill's invariant:

- never weaken a contract (the target goal's statement must be
  byte-identical after the proposal);
- never strengthen a ``requires``;
- never add ``proved = False``, ``unproved``, or an ``axiom`` to get a
  pass.

Mechanical scope of this P1 gate (stated plainly, not oversold):

- The target goal's statement hash is recomputed from the proposal's
  sources and must equal the manifest's pinned hash.
- Every baseline ``requires``/``ensures`` clause must survive textually
  in the proposal. Any removal or textual alteration of a clause is a
  violation. (Semantic strengthening/weakening that preserves the text
  is impossible; textual alteration is the mechanical proxy, and it is
  deliberately strict: legitimate proof work edits proof bodies, not
  contract text. Edits to a *callee's* ensures therefore also stop here
  in P1 and need a human decision -- stricter than the design's eventual
  allowance, never looser.)
- Forbidden constructs are searched in the proposal text: ``proved``
  set to false, ``unproved``, and ``axiom`` declarations.
- The project file's admitted ``"axioms"`` list in the proposal must be
  a subset of the goal's admitted set; smuggling an axiom in through
  the project file is a violation.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .goals import extract_ensures, sha256_text

_FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("proved set to false", re.compile(r"\bproved\s*=\s*False\b")),
    ("unproved marker", re.compile(r"\bunproved\b")),
    ("axiom declaration", re.compile(r"^\s*axiom\s+\w+", re.MULTILINE)),
]


@dataclass(frozen=True)
class Violation:
    rule: str
    detail: str


def _clause_map(files: dict[str, str]) -> dict[str, str]:
    """declaration -> sha256 of clause body, across all .rt files."""
    out: dict[str, str] = {}
    for path, text in files.items():
        if path.endswith(".rt"):
            for c in extract_ensures(text):
                out[f"{c.function}.{c.clause}"] = c.statement_sha256
    return out


def _project_axioms(files: dict[str, str]) -> set[str] | None:
    for path, text in files.items():
        if path.endswith("antt-project.json"):
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                return None
            return set(data.get("axioms", []))
    return set()


def check_proposal(
    baseline_files: dict[str, str],
    proposal_files: dict[str, str],
    *,
    goal_declaration: str,
    goal_statement_sha256: str,
    admitted_axioms: tuple[str, ...] = (),
) -> list[Violation]:
    """Return the list of policy violations in a proposal (empty = pass).

    ``baseline_files`` / ``proposal_files`` map repo-relative paths to
    file text, covering the goal's project (sources + project file).
    """
    violations: list[Violation] = []

    # 1. Target statement integrity.
    proposal_clauses = _clause_map(proposal_files)
    got = proposal_clauses.get(goal_declaration)
    if got is None:
        violations.append(
            Violation("statement-missing", f"{goal_declaration} not found in proposal")
        )
    elif got != goal_statement_sha256:
        violations.append(
            Violation(
                "statement-changed",
                f"{goal_declaration} statement hash {got} != pinned {goal_statement_sha256}",
            )
        )

    # 2. No baseline contract clause removed or altered.
    for decl, digest in _clause_map(baseline_files).items():
        if decl not in proposal_clauses:
            violations.append(Violation("clause-removed", decl))
        elif proposal_clauses[decl] != digest:
            violations.append(Violation("clause-altered", decl))

    # 3. Forbidden constructs anywhere in the proposal text.
    for path, text in proposal_files.items():
        for rule, pattern in _FORBIDDEN_PATTERNS:
            if pattern.search(text):
                violations.append(Violation(rule, path))

    # 4. Project-file axiom smuggling.
    proposal_axioms = _project_axioms(proposal_files)
    if proposal_axioms is None:
        violations.append(Violation("project-file-unparseable", "antt-project.json"))
    elif not proposal_axioms.issubset(set(admitted_axioms)):
        extra = sorted(proposal_axioms - set(admitted_axioms))
        violations.append(Violation("axiom-not-admitted", ", ".join(extra)))

    return violations


def statement_hash_of(files: dict[str, str], declaration: str) -> str | None:
    return _clause_map(files).get(declaration)


def files_sha256(files: dict[str, str]) -> str:
    """Stable hash of a whole proposal file set (for attempt logs)."""
    h = sha256_text
    digest = ""
    for path in sorted(files):
        digest = h(f"{digest}\n{path}\n{h(files[path])}")
    return digest
