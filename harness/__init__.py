"""Rattle prover harness (P1 scaffold).

An automated proving loop for Rattle/AnTT goals: extract a goal, propose
proof text, submit it to the real AnTT checker, and iterate on the
checker's verdict until the goal closes or the budget runs out.

P1 status: scaffold only. The interfaces (goal extraction, checker
invocation, the pre-checker policy gate, the attempt loop, the receipt
writer) are implemented; the model-calling seam is present but disabled,
and no proving run has been made. A proof counts only when the real
checker closes the goal under the verdict-of-record protocol in
``harness.checker`` -- model output is never evidence.
"""

__version__ = "0.1.0"
