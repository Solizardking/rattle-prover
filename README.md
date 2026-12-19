# rattle-prover

Proprietary. Copyright (c) 2026 Solana Clawd. All rights reserved.
See [LICENSE](LICENSE) — no use, copying, or derivative works
without prior written permission.

## What this is

An automated prover for Rattle/AnTT. Given an open AnTT goal — a
contract `ensures` clause with no completed proof, a hole in a proof
file, a spec obligation whose proof file is only a stub — the harness
extracts the goal, proposes proof text, submits it to the real AnTT
checker, and iterates on the checker's verdict until the goal closes
or the budget runs out.

**Claim discipline.** A proof counts only when the real checker closes
the goal under the verdict-of-record protocol: a fresh-cache
`antt check` with exit 0, an axiom audit against the goal's admitted
set (empty for first-party Solana-side goals), the proved statement
captured via `antt print --standalone` and hashed into the receipt,
and — for the top verdict tier — a slow-kernel recheck with
`antt-core`. Model output, agent confidence, and host-side fallbacks
are never evidence. A goal that exhausts its budget is reported open,
with the last refusal attached.

**Care rule.** This repository is public. Anything pushed here is
world-readable, forever, including in forks and caches. Nothing
secret, nothing from a private source, and no unpublished
vulnerability material goes into any file, commit, fixture, or
receipt. Receipts and manifests carry hashes and public pins only —
never local paths or hostnames. The proprietary license reserves
rights in what is published; it does not make published content
private.

## Layout

- `harness/` — the proving harness (Python, standard library only):
  - `goals.py` — goal model, the eval manifest, and extraction from
    the three sources (ensures clauses, `.antt` holes, stub proof
    files), with extraction-fidelity checking against a pinned source
    checkout.
  - `policy.py` — the pre-checker policy gate. A proposal that weakens
    a contract, strengthens a `requires`, or adds `proved = False`,
    `unproved`, or an unadmitted `axiom` is rejected before the
    checker ever sees it and logged as a policy violation.
  - `checker.py` — checker invocation (exit 0 accepted / 1 refused /
    2 wrong call / 3 limit met — exit 3 is not a refusal) and the
    verdict-of-record protocol, including the slow-kernel tier.
  - `loop.py` — the attempt loop: budgets of 25 attempts and 60
    minutes per goal, at most 2 justified step-limit raises.
  - `proposer.py` — the model seam. **Disabled in P1**: no model is
    called anywhere in this scaffold.
  - `receipts.py` — the append-only receipt writer.
  - `selftest.py` — deterministic tests for the pure-Python parts;
    these are CI's real pass/fail gate.
- `eval/eval-manifest.v1.json` — eval manifest v1: the 7 first-party
  goals that exist today (solanaos `expiry`: 4 ensures clauses;
  solanaos `units`: 3), each hash-pinned to its source, plus the
  rattlesnake proof tree as a regression gate (referenced by pin and
  hash; the upstream Apache-2.0 proof content is not copied here).
  The fixture-calibration and mathlib held-out samples are frozen on
  the runner by listing the trees; the manifest is hashed at freeze.
- `receipts/` — verdict receipts land here from P2 on.
- `.github/workflows/prover-p1.yml` — the P1 CI job (below).

## P1 status

Scaffold. The harness interfaces are implemented and self-tested; the
AnTT toolchain builds in CI from the pinned goal-source repo; the CI
report lists the extracted goals, verifies extraction fidelity, and
attempts the regression gate standalone. All 7 first-party goals are
reported **not-yet-checked**: they are recorded as standalone-extracted
(their native crate check needs the Rattle toolchain, a later
integration), and no proving run has been made — the model seam is
stubbed off. The first proving run is P2.

## CI

The `prover-p1` workflow runs on `ubuntu-latest` (x86-64): it builds
`antt` and `antt-core` from the goal-source repo at the manifest pin,
runs the harness self-tests (a real pass/fail), and produces the
checker-only report. Steps that cannot pass yet — the native crate
re-check, the mathlib library check — are reported as notices, not
failures and not fake passes.
