"""Runner-side tree inventory for the P1 eval freeze.

The eval manifest freezes two samples by listing the pinned goal-source
trees on the runner: the surface-fixture calibration set and a seeded
held-out sample from one named area of the translated mathlib. This
module produces the concrete numbers (paths, sizes, SHA-256 digests)
that the freeze transcribes into the manifest, and the deterministic
sample-selection rule the freeze applies, so the selection is
reproducible from the inventory alone.

Nothing here runs a checker or claims a verdict; it only measures the
trees.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

SAMPLE_SEED = "rattle-prover-eval-v1"
SAMPLE_SIZE = 16


def _hash_file(path: Path) -> tuple[int, str]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            size += len(chunk)
            h.update(chunk)
    return size, h.hexdigest()


def walk_files(root: Path, base: Path) -> list[dict]:
    """Every file under root, as {path, size, sha256} with the path
    relative to base (POSIX separators), sorted by path. Symlinked
    directories are followed; the recorded path is the listed one."""
    out: list[dict] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=True):
        dirnames.sort()
        for name in sorted(filenames):
            p = Path(dirpath) / name
            size, digest = _hash_file(p)
            out.append(
                {
                    "path": p.relative_to(base).as_posix(),
                    "size": size,
                    "sha256": digest,
                }
            )
    out.sort(key=lambda e: e["path"])
    return out


def _counts(files: list[dict]) -> dict:
    by_ext: dict[str, int] = {}
    for e in files:
        ext = Path(e["path"]).suffix or "(none)"
        by_ext[ext] = by_ext.get(ext, 0) + 1
    return {
        "file_count": len(files),
        "total_bytes": sum(e["size"] for e in files),
        "by_extension": dict(sorted(by_ext.items())),
    }


def inventory_tree(root: Path, base: Path) -> dict:
    files = walk_files(root, base)
    return {**_counts(files), "files": files}


def counts_by_subdir(root: Path, base: Path) -> dict:
    """Counts and bytes per immediate subdirectory of root (files at the
    root itself group under '(root)'); no per-file digests."""
    prefix = root.relative_to(base).as_posix()
    grouped: dict[str, list[dict]] = {}
    for e in walk_files(root, base):
        rest = e["path"][len(prefix) + 1:]
        head = rest.split("/", 1)[0] if "/" in rest else "(root)"
        grouped.setdefault(head, []).append(e)
    return {k: _counts(v) for k, v in sorted(grouped.items())}


def select_sample(files: list[dict], seed: str, count: int) -> list[dict]:
    """The freeze's seeded sample: order the files by
    sha256(seed + ':' + path) ascending and take the first `count`
    (or all of them, when fewer exist). Deterministic in the file list
    alone -- independent of input order, filesystem, and platform."""
    keyed = sorted(
        files,
        key=lambda e: hashlib.sha256(f"{seed}:{e['path']}".encode("utf-8")).hexdigest(),
    )
    return [
        {"path": e["path"], "size": e["size"], "sha256": e["sha256"]}
        for e in keyed[:count]
    ]


def build_inventory(rattle_clawd: Path) -> dict:
    base = rattle_clawd
    surface = base / "antt" / "fixtures" / "surface"
    fixtures = base / "antt" / "fixtures"
    mathlib_src = base / "antt" / "mathlib" / "src"

    accept_files = walk_files(surface / "accept", base)
    mathlib_files = walk_files(mathlib_src, base)

    prefix = "antt/mathlib/src/"
    areas: dict[str, list[dict]] = {}
    for e in mathlib_files:
        rest = e["path"][len(prefix):] if e["path"].startswith(prefix) else e["path"]
        head = rest.split("/", 1)[0] if "/" in rest else "(root)"
        areas.setdefault(head, []).append(e)

    return {
        "goal_source": "rattle-clawd (pinned checkout; see workflow env)",
        "fixtures_surface_accept": {
            **_counts(accept_files),
            "files": accept_files,
        },
        "fixtures_surface_by_subdir": counts_by_subdir(surface, base),
        "fixtures_by_subdir": counts_by_subdir(fixtures, base),
        "mathlib": {
            "src_listed_path": "antt/mathlib/src",
            "src_symlink_target": (
                os.readlink(mathlib_src)
                if mathlib_src.is_symlink()
                else None
            ),
            **_counts(mathlib_files),
            "areas": {
                name: _counts(files) for name, files in sorted(areas.items())
            },
            "files": mathlib_files,
        },
        "sample_rule": {
            "seed": SAMPLE_SEED,
            "size": SAMPLE_SIZE,
            "ordering": "sha256(seed + ':' + path) ascending, first N",
        },
    }
