"""Intelligent automatic recovery for failed Speed Dreams runs.

The controller classifies every failed run and takes exactly one bounded action:

===========================  ==============================================
failure_class                action
===========================  ==============================================
timeout, engine_exit,        retry the same run (fresh attempt directory)
driver_preparation
===========================  ==============================================
no_completed_lap,            preserve the failure (it is a property of the
invalid_setup                configuration) and queue a replacement candidate
                             drawn inside the verified factor ranges
===========================  ==============================================
engine_abort, missing_result, pause and report: an unexplained simulator
invalid_result, unknown      fault needs diagnostics, not another blind run
===========================  ==============================================
infrastructure              retry, but pause after
                             ``MAX_CONSECUTIVE_INFRA_FAILURES`` in a row
===========================  ==============================================

``MAX_ATTEMPTS_PER_RUN`` bounds retries of one run; ``BATCH_SIZE`` is 1 (one run at a
time, matching the experiment's ``max_concurrency``). A recovered experiment never
erases history: retries reuse the SDK's attempt mechanism, replacements are appended
as new runs consuming the remaining run budget, and every action is recorded in the
job state returned by ``recovery_status``.
"""

from __future__ import annotations

MAX_ATTEMPTS_PER_RUN = 3
MAX_CONSECUTIVE_INFRA_FAILURES = 3
BATCH_SIZE = 1

RETRYABLE_CLASSES = frozenset({"timeout", "engine_exit", "driver_preparation"})
INFEASIBLE_CLASSES = frozenset({"no_completed_lap", "invalid_setup"})
PAUSE_CLASSES = frozenset({"engine_abort", "missing_result", "invalid_result", "unknown"})


def decide(failure: str | None, attempts: int) -> str:
    """The single action for a failed run: ``retry``, ``replace``, ``pause`` or ``exhausted``.

    ``failure`` is a ``lab.failure_class`` value; ``attempts`` is the run's total attempt count.
    A run that already used ``MAX_ATTEMPTS_PER_RUN`` attempts is ``exhausted`` regardless of class —
    its history is preserved and the controller moves to the next failure."""
    if failure in RETRYABLE_CLASSES and attempts < MAX_ATTEMPTS_PER_RUN:
        return "retry"
    if failure in INFEASIBLE_CLASSES:
        return "replace"
    if failure in PAUSE_CLASSES:
        return "pause"
    if failure == "infrastructure" and attempts < MAX_ATTEMPTS_PER_RUN:
        return "retry"  # counted separately: MAX_CONSECUTIVE_INFRA_FAILURES stops the loop
    return "exhausted"
