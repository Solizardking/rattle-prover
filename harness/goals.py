"""Goal model, the eval manifest, and goal extraction.

Three extraction sources, in priority order:

1. Contract goals: named ``ensures`` clauses on ``#[total]`` functions in
   Rattle ``.rt`` sources. For P1/P2 these are handled by standalone
   extraction -- the clause text is taken from the pinned source and
   pinned by SHA-256, and receipts record the goal as extracted (native
   crate re-checking via the Rattle toolchain is a later integration).
2. Holes in ``.antt`` files: a hole is ``?name`` in proof position
   (``_`` is not a hole; it asks for inference). Listing here is a
   heuristic scan -- the checker, run with ``--allow-holes``, is the
   authority on what holes exist.
3. Spec obligations whose proof file is a stub: a proof file whose only
   content delegates to the default tactic has never been natively run;
   its obligations are open goals.

Every goal carries a stable id ``{repo}@{short-sha}:{path}#{decl}`` plus
the SHA-256 of its statement text, so a goal cannot silently change
under the prover.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def goal_id(repo: str, commit: str, path: str, declaration: str) -> str:
    return f"{repo}@{commit[:8]}:{path}#{declaration}"


@dataclass(frozen=True)
class Goal:
    goal_id: str
    repo: str
    commit: str
    path: str
    declaration: str  # e.g. "is_expired.past_is_expired"
    statement_sha256: str
    extraction: str  # "standalone-extracted" | "native"
    axioms_admitted: tuple[str, ...] = ()
    status: str = "not-yet-checked"
    note: str = ""


@dataclass
class Manifest:
    """The frozen-before-a-run eval manifest (v1)."""

    raw: dict

    @classmethod
    def load(cls, path: Path) -> "Manifest":
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("manifest_version") != 1:
            raise ValueError(f"unsupported manifest_version: {data.get('manifest_version')!r}")
        return cls(raw=data)

    @property
    def frozen(self) -> bool:
        return bool(self.raw.get("frozen"))

    def budgets(self) -> dict:
        return dict(self.raw.get("budgets", {}))

    def sources(self) -> list[dict]:
        return list(self.raw.get("sources", []))

    def goals(self) -> list[Goal]:
        out: list[Goal] = []
        for src in self.sources():
            for g in src.get("goals", []):
                out.append(
                    Goal(
                        goal_id=g["goal_id"],
                        repo=src["repo"],
                        commit=src["commit"],
                        path=src["path"],
                        declaration=g["declaration"],
                        statement_sha256=g["statement_sha256"],
                        extraction=src.get("extraction", "standalone-extracted"),
                        axioms_admitted=tuple(src.get("axioms_admitted", [])),
                        status=g.get("status", "not-yet-checked"),
                        note=g.get("note", ""),
                    )
                )
        return out

    def regression_gates(self) -> list[dict]:
        return list(self.raw.get("regression_gates", []))


# ---------------------------------------------------------------------------
# Source 1: ensures clauses in .rt sources
# ---------------------------------------------------------------------------

_ENSURES_RE = re.compile(r"ensures\s+(\w+)\s*\{\s*(.*?)\s*\}", re.DOTALL)
_FN_RE = re.compile(r"(?:pub\s+)?fn\s+(\w+)\s*\(")


@dataclass(frozen=True)
class EnsuresClause:
    function: str
    clause: str
    body: str  # clause body text, exactly as written, whitespace-stripped
    statement_sha256: str


def extract_ensures(source_text: str) -> list[EnsuresClause]:
    """Extract named ensures clauses from Rattle source text.

    The statement hash is the SHA-256 of the UTF-8 clause body text
    exactly as written in the source, surrounding whitespace stripped.
    """
    clauses: list[EnsuresClause] = []
    fn_positions = [(m.start(), m.group(1)) for m in _FN_RE.finditer(source_text)]

    def current_fn(pos: int) -> str:
        name = ""
        for start, fn_name in fn_positions:
            if start > pos:
                break
            name = fn_name
        return name

    for m in _ENSURES_RE.finditer(source_text):
        body = m.group(2)
        clauses.append(
            EnsuresClause(
                function=current_fn(m.start()),
                clause=m.group(1),
                body=body,
                statement_sha256=sha256_text(body),
            )
        )
    return clauses


# ---------------------------------------------------------------------------
# Source 2: holes in .antt files
# ---------------------------------------------------------------------------

_HOLE_RE = re.compile(r"\?([A-Za-z_][A-Za-z0-9_]*)")


def find_holes(antt_text: str) -> list[str]:
    """Heuristic hole scan: ``?name`` tokens in an .antt file.

    The authoritative hole list comes from ``antt check --allow-holes``;
    this scan exists so a listing can be produced without a checker.
    """
    return sorted(set(_HOLE_RE.findall(antt_text)))


# ---------------------------------------------------------------------------
# Source 3: stub proof files
# ---------------------------------------------------------------------------

_DEFAULT_TACTIC_RE = re.compile(r"^pub from \S+ use \S+ as default_tactic$")


def is_stub_proof(antt_text: str) -> bool:
    """True when a proof file only delegates to the default tactic.

    Such a file has never been natively run: the proof is a one-line
    delegation, so every obligation it covers is an open goal.
    """
    lines = []
    for raw in antt_text.splitlines():
        line = raw.strip()
        if not line or line.startswith("--") or line.startswith("//"):
            continue
        lines.append(line)
    return len(lines) == 1 and bool(_DEFAULT_TACTIC_RE.match(lines[0]))


# ---------------------------------------------------------------------------
# Extraction fidelity: re-derive goals from a pinned source checkout and
# compare against the manifest.
# ---------------------------------------------------------------------------


@dataclass
class FidelityResult:
    path: str
    file_sha256: str | None
    matched_goal_ids: list[str] = field(default_factory=list)
    mismatched: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def check_extraction_fidelity(manifest: Manifest, source_root: Path) -> list[FidelityResult]:
    """Re-extract ensures clauses from the manifest's .rt sources and
    compare statement hashes. ``source_root`` is a checkout of the goal
    source repo at the manifest's pin."""
    results: list[FidelityResult] = []
    expected: dict[str, dict[str, str]] = {}
    for g in manifest.goals():
        expected.setdefault(g.path, {})[g.declaration] = g.statement_sha256

    for path, decl_hashes in expected.items():
        target = source_root / path
        res = FidelityResult(path=path, file_sha256=None)
        if not target.is_file():
            res.missing = sorted(decl_hashes)
            results.append(res)
            continue
        text = target.read_text(encoding="utf-8")
        res.file_sha256 = sha256_text(text)
        found = {
            f"{c.function}.{c.clause}": c.statement_sha256 for c in extract_ensures(text)
        }
        for decl, want in decl_hashes.items():
            if decl not in found:
                res.missing.append(decl)
            elif found[decl] == want:
                res.matched_goal_ids.append(decl)
            else:
                res.mismatched.append(decl)
        results.append(res)
    return results
