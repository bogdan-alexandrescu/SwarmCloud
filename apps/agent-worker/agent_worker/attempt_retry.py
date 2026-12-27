"""The attempt's retryable ends that are not the publish's own: which
attempt publishes (`_publish_withheld`, archived issues 149 and 165) and a
provider-transient error the runner gave up on (issue 625).

Moved out of `lifecycle.py` (issue 68, a slice of splitting that file by
concern) when issue 625 added to it: `Worker` inherits `AttemptRetryMixin`, so
the methods keep their `self` access and every `worker._publish_withheld`
call and test still resolves. What they read from `lifecycle` is imported at
call time: a module-level import of `lifecycle` from here would be circular.

A PROVIDER ERROR ENDS THE ATTEMPT, NOT THE TASK (issue 625). The claude-code
CLI retries an overloaded 529, a 5xx and a dropped connection itself before it
exits, so one that reaches the worker is the run's end; but the outage is the
provider's, and the next attempt may not meet it. The runner carries the kind
in result.json (`runners.base.PROVIDER_ERROR_OUTPUT_KEY`), held pool account
or not, and the attempt ends through `control.fail_retryably`: READY while
`max_attempts` lasts, FAILED `runner_error` on the last. It is not a rate
limit: nothing parks, nothing moves, AIMD is untouched.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from swarm_common.models import EndCause, retries_exhausted

from .runners.base import EXIT_TERMINATED, PROVIDER_ERROR_OUTPUT_KEY
from .runners.cliagent import ACCOUNT_ERROR_KINDS

if TYPE_CHECKING:
    from .lifecycle import Outcome
    from .procman import ChildResult


def provider_error_kind(runner_result: Any) -> str | None:
    """The provider-transient error kind a failed run's result.json names
    (`PROVIDER_ERROR_OUTPUT_KEY`): one of `cliagent.ACCOUNT_ERROR_KINDS`, else
    None. Anything malformed is None."""
    if not isinstance(runner_result, dict):
        return None
    output = runner_result.get("output")
    if not isinstance(output, dict):
        return None
    carried = output.get(PROVIDER_ERROR_OUTPUT_KEY)
    if not isinstance(carried, dict):
        return None
    kind = carried.get("kind")
    return kind if isinstance(kind, str) and kind in ACCOUNT_ERROR_KINDS else None


class AttemptRetryMixin:
    """The attempt-retry methods of `lifecycle.Worker`, which inherits them."""

    # What `lifecycle.Worker` supplies to these methods; annotations only (no
    # value, so nothing is bound at runtime), so the type checker resolves them.
    _fail_retryably_terminal: Any
    _task: Any
    log: Any
    ws: Any

    def _publish_withheld(
        self,
        ran_clean: bool,
        *,
        missing: Sequence[str] = (),
        title_refused: str | None = None,
    ) -> str | None:
        """Why this attempt must not publish, or None when it may (archived issue 149, archived issue 165).

        Decided AFTER the upload, from the manifest the missing-output check
        read (`missing`), and before anything is pushed (`_publish_checked`).

        A MISSING EXPECTED OUTPUT WITHHOLDS THE PUBLISH ON EVERY ATTEMPT, the
        last one included (archived issue 165, owner decision 2026-09-28): the attempt is
        failed, retryably or not, and an attempt that is failed or retried has
        published nothing. Before, the publish ran first, from a directory
        listing, so a file present and then not uploaded (the cap, an upload
        error) published a branch and a pull request for an attempt the check
        then failed, and the last attempt published whatever it had.

        A refused pull-request title withholds only from an attempt that will
        run again, as before: the last one pushes its branch and opens no pull
        request (`_publish_git`). The count comes from the task this worker
        fetched when it started; the transaction that fails the attempt reads
        it again and decides (`control.fail_retryably`).

        Only an attempt whose runner finished cleanly is gated here: one that
        failed, timed out or was stopped ends on its own cause, unchanged.
        """
        if not ran_clean:
            return None
        if missing:
            return (
                "this attempt failed because expected outputs are missing ("
                + ", ".join(missing)
                + "); nothing is published by an attempt that is failed or retried"
            )
        if title_refused is None:
            return None
        if self._last_attempt():
            return None
        return (
            f"this attempt is retried because {title_refused}; publishing "
            f"waits for the attempt that writes a usable one"
        )

    def _last_attempt(self) -> bool:
        """Whether this attempt is the task's last, from the task this worker
        fetched when it started. The transaction that ends the attempt reads
        it again and decides (`control.fail_retryably`)."""
        task = self._task or {}
        return retries_exhausted(
            int(task.get("attempt_count", 0)), int(task.get("max_attempts", 3))
        )

    def _provider_error_of(self, result: ChildResult) -> str | None:
        """The provider error kind this runner exit ended in, or None. Read
        before the publish, which an attempt that runs again withholds; only
        a non-zero exit that was neither a timeout nor a stop can carry one."""
        if result.timed_out or result.exit_code in (0, EXIT_TERMINATED) or self.ws is None:
            return None
        from .lifecycle import _read_json

        return provider_error_kind(_read_json(self.ws.result_path))

    def _provider_error_withheld(self, kind: str | None) -> str | None:
        """Why an attempt that ended in a provider error must not publish:
        it runs again, and an attempt that runs again publishes nothing. None
        for no provider error, and on the last attempt, which publishes as any
        failed attempt does."""
        if kind is None or self._last_attempt():
            return None
        return (f"this attempt is retried after a provider error ({kind}); "
                f"the attempt that finishes the step publishes")

    def _fail_for_provider_error(
        self,
        kind: str,
        error: str,
        summary: dict[str, Any],
        *,
        exit_code: int | None,
        retry_delay_seconds: int,
    ) -> Outcome:
        """End this attempt, retryably, for a provider-transient error the
        runner gave up on: READY after `retry_delay_seconds`
        (`lifecycle.PROVIDER_ERROR_RETRY_DELAY_SECONDS`), re-admitted from the
        checkpoint `_record_finalised` took first, while `max_attempts` lasts;
        FAILED with the end cause `runner_error` on the last attempt.
        `fail_retryably` writes the attempt's end, the RETRYING event and the
        lease release in one fenced transaction; nothing else is written here.
        """
        from .lifecycle import ExitCode, Outcome

        state = self._fail_retryably_terminal(
            exit_code=exit_code,
            error=error,
            cause="provider_error",
            result_summary=summary,
            retry_delay_seconds=retry_delay_seconds,
            detail={"kind": kind},
            end_cause=EndCause.RUNNER_ERROR,
        )
        self.log.info(
            "the runner gave up on a provider error; the attempt ended retryably",
            kind=kind,
            task_state=state.value,
        )
        return Outcome(exit_code=ExitCode.FAILED, state=state)
