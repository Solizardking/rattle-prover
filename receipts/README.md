# Receipts

One receipt per goal per terminal outcome, written by
`harness/receipts.py`. Receipts are **append-only**: a receipt is a
claim about a checker run, and anyone with the pins and a runner can
reproduce it — that reproducibility, not the file, is the evidence.

Receipts carry hashes and public pins only: no local paths, no
hostnames. The runner is recorded as a platform class only.

No receipts exist yet. The first receipts land with the first
verdict-of-record proving runs (P2); P1 ships the writer and the
schema, not any verdicts.
