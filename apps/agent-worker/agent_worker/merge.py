"""The `merge` worker action: squash-merge the pull request a workflow opened (archived issue 295).

A step that runs no agent (`WorkerAction.MERGE`). Owner decisions of
2026-10-04 (recorded on archived issue 295; contract request 47) replaced the design's
GitHub-App merge with this one:

  * it uses the tenant's EXISTING `-git` token, read at merge time only;
  * it works in ANY repository a workflow runs on -- the workflow's own
    `repository_url`, which the signed spec covers; owner and repo are parsed
    from it, and nothing here names SwarmCloud's repository;
  * after the merge it closes every issue the pull request closes that is
    still open, because the App path did not (archived issue 569);
  * it is an opt-in final step, appended by swarm-api when the platform
    default or the job says so (`swarm_api.validation.plan_merge`).

WHICH PULL REQUEST. The signed `dispatch.merge_target` block names the TASK
that opened it (the integrator, or the one `direct-pr` step) and, when the
workflow has one, the review whose verdict file this step stages. The pull
request's number and pushed head are that task's recorded result: claims,
written under the tenant identity, so the live pull request is then checked
to be that task's own branch, from no fork, at exactly that head. Nothing is
read from a pointer the signed spec does not name.

A PULL REQUEST NO WORKFLOW OPENED (archived issue 352, owner decision 2026-10-07): a
`merge_pr` workflow's signed `merge_target` names no task but the pull
request's `number` and the `head_sha` the caller named, which swarm-api
checked was its head at submission (`continuation.resolve_merge_pr`). The
sha is pinned exactly as a pushed head is, and every check after it is the
same gate -- open, no fork, the base, the head, every required check green
there -- except the branch name, which no SwarmCloud task chose.

THE ORDER IS archived pull request 219's (docs/merge-step.md §2.2): the reap and every check that
needs no credential first; then the token; then the forge's facts; then the
merge, pinned to the head; then the record and the issues. A refusal ends the
step FAILED with MERGE_REFUSED and its code in `result_summary.merge.refusal`.
Three facts are waits rather than verdicts -- a required check still pending,
no check reported at all on a branch that requires none, and GitHub not having
computed mergeability -- and PARK the step on CI_PENDING (lane MS2,
docs/merge-step.md "Revised 2026-10-06" §1): no lease, no pool count, the
attempt refunded up to MERGE_CI_MAX_WAKES (invariants 1, 3 and 4). swarm-api's
wake tick marks it once the checks settle, the scheduler promotes it on that
mark or at the fallback instant, and the next attempt reads every fact again.
The merge call itself is never resent: a merge whose answer was lost ends
MERGE_FAILED, never retried blindly.

A BRANCH THAT IS BEHIND a base requiring an up-to-date branch is updated by
GitHub, not merged (lane MS3, the owner's 2026-10-06 decision): behind the
same fencing recheck as the merge, `update-branch` with `expected_head_sha`,
then a CI_PENDING park at the new head, at most MERGE_MAX_BRANCH_UPDATES
times. The head is never read from the task document: every attempt walks
first parents from GitHub's live head back to the head the workflow pushed,
and accepts only GitHub's own merges of commits already on the base. MS3 also
splits `from_fork`, `base_not_default`, `protection_refused`,
`merge_conflict`, `checks_timeout` and `behind_too_often` out of the codes
they were folded into, and gives `_close_issues` the close script's page rule.

A BASE THAT MERGES ONLY THROUGH A MERGE QUEUE is enqueued, not merged (lane
C3H, the owner's 2026-10-06 decision for SwarmCloud's own main). GitHub
answers the REST merge 405 "Changes must be made through the merge queue";
then, behind the same fencing recheck, the step enqueues through GraphQL
`enqueuePullRequest` with the same token, pinned to the head the checks are
green at, records the entry in `merge_queued`, and parks CI_PENDING with the
code MERGE_QUEUED, as every MS2 wait does. swarm-api's wake tick reads the
queue for that park; the next attempt finds the pull request merged
(success, with the record and the issues), still queued (parked again), or
removed (`merge_dequeued`, with GitHub's reason). With no queue rule nothing
here runs: the 405 is the only way in.

A PULL REQUEST THAT CONFLICTS WITH ITS BASE is never waited on for checks
(archived issue 1076): GitHub runs none on it. Mergeability is read before the checks, and
a conflict parks for a conflict fix round -- a claude-code continuation of the
branch that merges the base in, submitted by swarm-api's wake tick as a CI-fix
round is -- at most MERGE_CONFLICT_ROUNDS_MAX SPENT ones (a round that moved
the head is not spent, archived issue 3073) and MERGE_CONFLICT_ROUNDS_TOTAL_MAX of any
outcome, then `merge_conflict`.
A round's pushed head, one the PR-side CI fixer recorded for this pull
request (archived issue 1073, `_ci_fixer_heads`), and one swarm-api's tick recorded for
this pull request from a fix round of ANY workflow (epic archived issue 1334,
`_recorded_fix_heads`), is accepted as a fix round's head is: from the
platform's records and signed specs, never from the commit.

THE GITHUB SPECIFICS ARE BEHIND `ForgeMerger`, with `GitHubMerger` its only
implementation. swarm-api refuses a repository whose host has no merger at
SUBMISSION (`validation.MERGE_FORGE_HOSTS`, held equal to
`MERGEABLE_HOSTS`), so the `forge_unsupported` refusal below is a second
line, not the first.

THE OWNER QUESTIONS THE REVIEW SAID HOLD IT (archived issue 2070, owner decision
2026-10-23, option (c)). The review is given every earlier step's owner
questions (`owner_questions`) and names, in `verdict.needs_owner`, the
unanswered ones that must hold the merge. Before any credential, this step
re-reads each one's task -- a step of THIS workflow, through the same
tenant-gated upstream read -- and counts it answered when that task's
`metadata.owner_answers` holds its index, so a question answered after the
review counts as answered. While any is still open, or an entry cannot be
read, it parks for a person (`owner_wait`, `handoff.park_human_required`),
naming each question's step and index: no lease, nothing counted, the
attempt refunded within the hand-off's bound. The answer that clears the
hold brings it back (owner decision 2026-10-23, "Resume on answer, no
expiry"; QUESTION-WAKE, PR 2151): answering through `swarm_task_answer`
writes `owner_answers` on the ASKING task, and in the same transaction
swarm-api's answer route (`swarm_api.agent_questions.answer_question`)
returns this park to READY, reason `owner_questions_answered`, once every
question its `owner_questions` hold names is answered. An answer while
another named question is still open leaves it parked, and a hold the route
cannot read -- `unreadable` entries, a malformed or out-of-workflow entry --
waits for a person's `human-ready`, as before. That ready is recorded with
the verdict and head it acknowledged (10 November 2026, `_unreadable_hold`),
and the next attempt goes on past those unreadable entries; before, nothing
recorded it, and the attempt the ready started parked again on the same
entries, every time. The park also names, with its place, each earlier
step's questions.json the worker did not take (`rejected_files`, `{task_id,
step_id, file, reason}`, archived issue 3086): such a file offers no question to
cite, so the review's entry for it was a sentence, and the park said only
"unreadable: 1". They are read through the same tenant-gated upstream read;
a read that fails leaves them out and never fails the park, and swarm-api's
hold reader (`agent_questions.owner_questions_hold`) ignores the key. A
review re-running wakes nothing. Either way the next attempt reads every answer again. The
scheduler's human-wait expiry (`_expire_human_waits`) spares this park, as
it spares a `question_wait` or `release_wait` one, so it never dead-letters
at `human_park_max_seconds`. Its pull request merged or closed outside the
workflow ends it instead (MERGE-OUTSIDE-ENDS, archived issue 2441): swarm-api's wake tick
marks the hold, the scheduler wakes it, and `_ended_outside` reads the pull
request before any question and ends the step SUCCEEDED or CANCELLED. A
closed-unmerged pull request read on the wake of any park, marked or not,
ends CANCELLED the same way (`_closed_outside`, archived issue 3603): the tick never marks
a merge-train or merge-slot park, and archived pull request 3333's train wait woke on its
fallback, read its pull request closed and ended FAILED `merge_refused`. The review's `open_questions`, the ones it
judged need not hold, never stop the merge; those still unanswered are
listed, in the asking task's own words, in the comment that records the
merge -- so a merge made by `auto-merge.yml` rather than this step lists
none.

A NOT_YET VERDICT THAT NAMES `needs_owner` IS HELD TOO (archived issue 2764). A review
may record a finding that waits only on the owner's answer as NOT_YET; the
step refused it `verdict_not_merge` before the hold was read, so the lane
died instead of parking. Now a NOT_YET with `needs_owner` (or unreadable
entries) goes through the same `_ended_outside`, hold and pick-fix round as
a MERGE verdict, and only once no question is open and no pick is left to
build does it refuse `verdict_not_merge`: a NOT_YET is never merged without
a review of the head, which a re-review gives. A NOT_YET with no
`needs_owner` is never held for the owner -- not for a fix round's open
blocking question either -- but before archived issue 3149 it refused at once, before the
picks were read, and wf_f0044e94 died that way: its re-review's one finding
was that the owner's answered pick was not built, written in `findings`
rather than `needs_owner`. Now it goes through `_ended_outside` and the
unbuilt-pick check below too: an answered pick the branch did not build gets
its pick-fix round (or `owner_pick_not_built` once the rounds are spent),
and it refuses `verdict_not_merge` once no answered pick is left unbuilt --
at once, in the words it always used, when none was, and naming the
re-review when a round built them. Questions that cannot be read refuse it
`verdict_not_merge` too, as before.

ANSWERED IS NOT ENOUGH: THE PICK MUST BE WHAT THE BRANCH BUILT
(ANSWER-CONTENT-CHECK, part of archived issue 2441; owner decision 2026-10-26). Once every
`needs_owner` question is answered, the step reads the validated
`questions.json` of every step of its workflow it depends on, and of every
fix round appended to it since (`ci-fix:<n>`, `conflict-fix:<n>`,
`pick-fix:<n>`, which the merge depends on none of: PR 2878 merged past a
ci-fix:1 question's answer, archived issue 2898), and compares
each ANSWERED question's `choice` with its `built`, the option label the
asking agent said its branch implements -- the `needs_owner` ones and every
other answered one, such as a question the owner answered before the review
ran, which the review lists nowhere (PICK-FIX-ROUND, the owner 2026-10-26). A
different option, or free text that names none, is an unbuilt pick
(`unbuilt_picks`), found before any credential. `built: null` (the answer
changes nothing the branch builds) passes, and so does a question with no
`built` at all, written before this check, so a lane parked on its answers is
not stranded. A round's blocking question still unanswered holds the merge
as a `needs_owner` one does. On 2026-10-26 three lanes (VQ-CAPACITY, VQ-CONFIG-B,
BROWSER-POOL-100) would have merged the opposite of the owner's pick without
it.

AN UNBUILT PICK IS A PICK-FIX ROUND'S TO BUILD (PICK-FIX-ROUND, part of
archived issue 2441; the owner 2026-10-26), not the operator's. The step parks CI_PENDING on
`owner_pick_fix_pending`, one `pending` line per pick; swarm-api's wake tick
reads that park as it reads a CI or conflict park and submits a claude-code
round on the pull request's branch whose brief names each pick. The round
builds it, pushes to the same pull request and writes `picks-built.json`;
the merge then runs again. A round counts only for the picks its report says
it built, at a head it pushed -- or, pushing nothing, for the picks it was
sent for that its report says the branch already builds (archived issue 2858); one that did
not succeed, or left a pick it was sent for unbuilt, refuses
`owner_pick_not_built`, and at
most MERGE_PICK_ROUNDS_MAX are run, so the step never loops (`_pick_fix`).

THE RULES `auto-merge.yml` ALSO STATES are the module-level functions
`title_is_placeholder`, `other_check_blocks` and `required_check_state`, held
equal to the gate's shell from one table of cases (§8) until that workflow is
retired.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Callable, Iterable, Mapping, NamedTuple, Protocol
from urllib.parse import quote

from swarm_common.models import EndCause, utcnow
from swarm_common.profiles import RUNNER_PROFILES
from swarm_common.states import TERMINAL_STATES, TaskState

from . import forge as forge_mod
from . import inputs as inputs_mod
from . import mergeslot
from . import mergetrain
from . import owner_questions as owner_questions_mod
from . import questions as questions_mod
from . import security_review as security_review_mod
from . import verdict as verdict_mod
from .errors import ExitCode, FencedError, InputUnavailable
from .expected_outputs import NO_CHANGE_SUMMARY_KEY, left_nothing
from .post_verdict import (
    ActionContext,
    ActionOutcome,
    _outcome,
    _task_id,
    cancelled,
    forge_retry,
    pull_request_belongs,
    pull_request_number,
    refusal,
    unavailable,
)
from .control import MERGE_WAIT_METADATA_KEY
from .control import round_heads as _wait_round_heads
from .specverify import UpstreamSpecUnverified

#: The signed dispatch block naming what this step merges. swarm-api's
#: `validation.MERGE_TARGET_FIELD`, restated because the worker image carries no
#: control plane; the two are held equal.
MERGE_TARGET_FIELD = "merge_target"

#: Whether a review the size gate skipped lets the change merge (archived issue 4101).
#: The gate's verdict.json says SKIPPED, never MERGE, so nothing reads a
#: skip as an approval; this step reads the skip (`Verdict.skipped`) and
#: decides here. True by the owner's rule for the gate (2026-10-27, "risk
#: paths + over 300 lines"): a change under the gate needs no review, so it
#: merges once CI is green exactly as a reviewed MERGE does. Recorded on the
#: summary as `skipped_review` beside `verdict` SKIPPED.
SKIPPED_REVIEW_MERGES = True
#: `result_summary` key naming why the review this step merged past was
#: skipped. Not `review_skipped`: on a review's own task that key says the
#: gate ended THAT task (`swarm_api.reviewgate.REVIEW_SKIPPED_KEY`).
SKIPPED_REVIEW_KEY = "skipped_review"

#: The code an owner-question hold parks with (archived issue 2070).
OWNER_QUESTIONS_OPEN = "owner_questions_open"
#: A member's ready on an owner-question hold that named `needs_owner`
#: entries the merge cannot read (10 November 2026): swarm-api's
#: `handoff.ready_writes` records it on this task, in the transaction that
#: returns it to READY, as `{source: {by, at, review_task, verdict_digest,
#: head, round_heads, unreadable}}` -- `source` one of the two below, the
#: rest copied from the park's `acknowledges` (`_unreadable_hold`). Held
#: equal to swarm-api's `handoff.OWNER_READY_METADATA_KEY`.
OWNER_READY_METADATA_KEY = "owner_hold_ready"
OWNER_READY_REVIEW = "review"
OWNER_READY_SECURITY = "security_review"
#: What an acknowledgement must match, field for field, to be this hold's.
OWNER_READY_BASIS = ("review_task", "verdict_digest", "head", "round_heads")
#: Where the merge records that it went on past a hold's unreadable entries.
OWNER_READY_SUMMARY_KEY = "owner_unreadable_ready"
#: The code, and the HUMAN_REQUIRED park's `park_phase`, of a CI wait handed
#: to a person (part of archived issue 2688, 2026-11-06): the repair rounds are spent past
#: CI_STUCK_SECONDS, or a check that failed at a head a repair round was
#: claimed at fails again after it. Re-checking every ~16 minutes then only
#: hides the wait: task_ffe63d609c5d4662ba8e re-checked 28 times over 8
#: hours, two rounds spent and main red on the same checks, and nothing
#: raised it.
CI_WAIT_STUCK = "ci_wait_stuck"
#: How long a wait with its rounds spent re-checks before it is a person's:
#: `/sc check`'s CI_PENDING window (swarm_mcp.check.CI_PENDING_MINUTES, held
#: equal to it), so the step parks for a person when the check would first
#: flag it.
CI_STUCK_SECONDS = 90 * 60
#: The `result_summary` key listing each unanswered advisory question this
#: merge went ahead past (owner decision, 2 November 2026): `{task_id,
#: step_id, question_index, question, recommended, built}`. swarm-api's answer
#: route reads it from a SUCCEEDED merge to start a pick-fix round against the
#: default branch when the owner later picks another option
#: (`swarm_api.agent_questions.ADVISORY_MERGED_PAST_KEY`, held equal to it).
ADVISORY_MERGED_PAST_KEY = "advisory_merged_past"
#: The code a merge refuses with when the owner picked an option the asking
#: branch did not build (ANSWER-CONTENT-CHECK, owner decision 2026-10-26), the
#: `result_summary` key naming each such pick, and the code for a counted
#: `questions.json` the check could not read.
OWNER_PICK_NOT_BUILT = "owner_pick_not_built"
UNBUILT_PICKS_KEY = "unbuilt_picks"
OWNER_QUESTIONS_UNREADABLE = "owner_questions_unreadable"
#: A pick the branch did not build is a pick-fix round's to build
#: (PICK-FIX-ROUND, part of archived issue 2441; the owner 2026-10-26), not a refusal: the step
#: parks CI_PENDING on one of these codes, which swarm-api's wake tick reads
#: as it reads a CI or a conflict park. PENDING asks for the next round;
#: RUNNING waits on the one claimed. The rounds are `merge_fix.pick_rounds`,
#: beside the CI and conflict rounds and counted apart from them, each
#: `{round, head, claimed_at, pull_head, picks}` then `workflow_id` and
#: `task_id`, or `error`. TWO at most, the conflict rounds' bound: one for the
#: answers that woke the merge, one for a question answered after it; a pick a
#: round was sent for and left unbuilt is never sent again. Each `pending`
#: line of the park names one pick and starts with PICK_LINE_PREFIX, which is
#: how the tick finds the picks a round is sent for. Held equal to
#: `swarm_api.mergewake`.
OWNER_PICK_FIX_PENDING = "owner_pick_fix_pending"
OWNER_PICK_FIX_RUNNING = "owner_pick_fix_running"
PICK_FIX_CODES = frozenset({OWNER_PICK_FIX_PENDING, OWNER_PICK_FIX_RUNNING})
PICK_ROUNDS_KEY = "pick_rounds"
MERGE_PICK_ROUNDS_MAX = 2
PICK_LINE_PREFIX = "pick "
#: The most characters of a question's text a `pending` line carries.
PICK_LINE_QUESTION_MAX = 400

#: swarm-api's wake tick's record of an owner-question hold
#: (`swarm_api.mergewake.OWNER_HOLD_KEY`), inside `metadata.merge_wait`, and
#: the two wake reasons it writes when the hold's pull request was merged or
#: closed outside the workflow (MERGE-OUTSIDE-ENDS, part of archived issue 2441), held equal
#: to swarm-api's own.
OWNER_HOLD_KEY = "owner_hold"
PULL_REQUEST_MERGED = "pull_request_merged"
PULL_REQUEST_CLOSED = "pull_request_closed"
OUTSIDE_WAKE_REASONS = frozenset({PULL_REQUEST_MERGED, PULL_REQUEST_CLOSED})
#: `metadata.owner_answers`, swarm-api's record of each answer
#: (`questions.OWNER_ANSWERS_KEY`).
OWNER_ANSWERS_KEY = questions_mod.OWNER_ANSWERS_KEY

#: The worker's own placeholder title, compared case- and leading-whitespace-
#: insensitively: auto-merge.yml gate 1's rule.
PLACEHOLDER_TITLE_PREFIX = "[swarm] task_"
#: The worker's `pr-title.txt` rule (archived issue 214): the retired `[swarm] task_...`
#: shape ANYWHERE in the title, any spacing, any case. `lifecycle.
#: _RETIRED_TITLE_RE`, restated because lifecycle imports this module;
#: the two are held equal.
RETIRED_TITLE_RE = re.compile(r"\[swarm\]\s*task_", re.IGNORECASE)

#: §5.2 3: what counts as green for a REQUIRED check. The owner's rule:
#: success or skipped, nothing else -- `neutral` included.
REQUIRED_GREEN = frozenset({"success", "skipped"})
#: The conclusion of a run someone stopped: pending, never failed (archived issue 1778,
#: `cancelled_run`).
CANCELLED_CONCLUSION = "cancelled"
#: The one conclusion a check run keeps inside an Actions run that was
#: cancelled (`cancelled_by_its_workflow`, archived issue 2582): its job ran and passed.
#: `skipped` is not kept -- a job a cancelled run never ran may say it.
PASSED_IN_ITS_RUN = "success"
#: What any OTHER check may conclude without holding the merge, and what
#: every check must conclude on a base branch that requires none:
#: auto-merge.yml gate 5's own tolerance plus nothing.
OTHER_TOLERATED = frozenset({"success", "skipped", "neutral"})

#: `mergeable: null` is read again at most twice, 2 s apart (§5.1): a bounded
#: pause in seconds, not a provider wait (invariant 4).
MERGEABLE_REREADS = 2
MERGEABLE_REREAD_SECONDS = 2.0

#: How many CI_PENDING parks give their attempt back (the await park's rule,
#: `control.ControlPlane.park_ci_pending`): waiting is not failing, so a slow
#: CI does not use up the step's attempts. Past the bound a wake counts like
#: any attempt, so a pull request whose CI never settles still ends at
#: `max_attempts`. 60, the design's figure: with swarm-api's wake tick marking
#: a park as soon as its checks settle, a park lasts about one CI run, and the
#: fallback below alone gives 60 x 15 min = 15 h of waiting, past the design's
#: 6 h `MERGE_CI_MAX_SECONDS`.
MERGE_CI_MAX_WAKES = 60

#: When the scheduler wakes a CI_PENDING park nobody marked: the park instant
#: plus this, as `next_eligible_at`. A dead wake tick, or a token swarm-api
#: cannot use, then costs a wake every 15 minutes -- one lease of a few
#: seconds -- instead of stranding the merge. Not shorter, the design's 900:
#: each fallback wake is a Job execution and a cold start, which the tick
#: exists to avoid. Since 2026-11-10 the scheduler holds this fallback while
#: the tick's own reading of the park (`merge_wait.reading`) is fresh and
#: says CI has no answer (`scheduler.loop.merge_wait_due`, which restates
#: this, CI_STUCK_SECONDS and MERGE_CI_MAX_SECONDS): the park then waits for
#: the tick's mark, or for the first of those bounds, so a merge step makes
#: no attempt per check -- 5,303 attempts for 439 merges in the 7 days before.
MERGE_CI_FALLBACK_SECONDS = 900

#: How many times the step updates its branch WHILE HOLDING its repository's
#: merge slot (`mergeslot`), beyond the one catch-up update its first reading
#: after taking the slot may need, before it refuses `behind_too_often`.
#: Until 2026-10-10 this counted every update and was 3: with 16 merge steps
#: racing one `main`, every sibling's merge put the rest behind, and 7 of
#: them refused (merge race, archived issue 295). Holding the slot, no sibling merges, so
#: what is counted is only a base moved by someone outside the slot -- a
#: person's push, a merge made by hand -- and is normally zero. 5, raised
#: from 3 because the count is no longer a measure of the platform's own
#: traffic: a burst of hand merges during one CI run should not fail a
#: step, while five of them, each costing a CI run (10-20 min here) with the
#: slot held and the queue behind it waiting, is a question for a person.
#: Read again on 2026-11-02, when main's ruleset began requiring branches to
#: be up to date (archived issue 2999): every lane behind now takes the catch-up, which is
#: not counted. Even if all of main's ~54 merges a day landed outside the
#: slot (Poisson, one per ~27 min), a held update is behind again after one
#: CI run (median 944 s, plus about two minutes for the wake tick and the
#: attempt) with p ~= 1 - exp(-54 * 1124 / 86400) ~= 0.5, so six in a row,
#: the refusal, is p^6 ~= 1.6% of steps at worst; merges the slot serialises
#: never count. Raising it would hold the slot, and the queue, longer for a
#: base that is outrunning CI. Kept at 5.
MERGE_MAX_BRANCH_UPDATES = 5

#: How many of GitHub's base merges the first-parent walk accepts on top of
#: the pushed head, in all: the updates counted above, plus a catch-up each
#: time the step took the slot again (after a CI-fix round's release, or a
#: lease that ran out), plus updates an earlier attempt made before this
#: repository had a slot. Also a cap: a step at it refuses
#: `behind_too_often` rather than make an update the walk would not accept.
#: 12 = MERGE_MAX_BRANCH_UPDATES + 7 re-takes, far past any path measured.
MERGE_MAX_HEAD_UPDATES = 12

#: How long, from `merge_wait.first_parked_at`, the step waits for CI before
#: it refuses `checks_timeout`, naming what is still pending. 6 h, the
#: design's figure: about twenty of this repository's CI runs, so only a check
#: that never reports -- a required check no workflow produces, a stuck
#: runner -- reaches it.
MERGE_CI_MAX_SECONDS = 6 * 3600

#: How long a reading whose ONLY problem is cancelled runs -- nothing failed,
#: nothing still running or missing (`cancelled_since`) -- waits for its
#: re-run before the step refuses `checks_cancelled`. The owner set it on
#: 2026-10-27 (archived issue 1778, "refuse after a shorter bound", 60 min): a cancelled
#: run is pending, not failed, but nobody re-running it is not CI that has
#: yet to settle, so it does not get the 6 h of `MERGE_CI_MAX_SECONDS`. A
#: reading with anything still running keeps that bound.
MERGE_CI_CANCELLED_MAX_SECONDS = 60 * 60

#: The merge task's record of its CI-fix rounds, written only by swarm-api's
#: wake tick (`swarm_api.mergewake.MERGE_FIX_METADATA_KEY`, lane MS7):
#: `rounds`, oldest first, each `{round, head, claimed_at}` plus the round's
#: `workflow_id`/`task_id` once submitted, or an `error` when it was not.
#: Restated because the worker image carries no control plane; the two are
#: held equal. The document is tenant-writable: a round's head is accepted
#: only from its task's SIGNED spec (`_fix_round_heads`), and a forged entry
#: can at most make the step wait, which `MERGE_CI_MAX_SECONDS` bounds.
MERGE_FIX_METADATA_KEY = "merge_fix"
#: The workflow's `metadata.merge_fix_rounds`, copied onto the merge task
#: (`swarm_api.validation.MERGE_FIX_ROUNDS_KEY`), and its ceiling
#: (`MERGE_FIX_ROUNDS_MAX`, the API's): a forged count is read under it.
MERGE_FIX_ROUNDS_KEY = "merge_fix_rounds"
MERGE_FIX_ROUNDS_MAX = 5
#: The tick's free re-run of a red head's failing Actions jobs, once per head
#: and ahead of any round, even when none were asked for (SPEED-D2, archived issue 2257):
#: `merge_fix.reruns`, each `{round, head, claimed_at}` then `jobs` and
#: `requested_at`, or `error` when GitHub refused. Written only by swarm-api's
#: wake tick (`swarm_api.mergewake.RERUNS_KEY`/`RERUN_SETTLE_SECONDS`, held
#: equal to it). For the settle window
#: after `requested_at` the failed check runs this step reads are the ones
#: GitHub has not replaced yet, not the re-run's answer, so a wake inside it
#: (the MERGE_CI_FALLBACK_SECONDS fallback, any other) parks rather than
#: refusing on them: task_076d1ae89d014e4688ce refused `checks_failed` on one
#: flaky shard a re-run would have passed (archived pull request 2229). Past the window it
#: still holds while a workflow run the re-run named (`runs`) has a latest
#: attempt that has not completed (archived issue 3006: archived pull request 2973 refused at 22ef10c2 while
#: its re-run was still running); the window alone decides when that cannot
#: be read. A record with `error` re-ran nothing: after a no_change round
#: it is not the head's free re-run (`_rerun_due`). Still one free re-run
#: per head with no round there; after a no_change round, up to
#: RERUNS_PER_HEAD_MAX accepted ones (archived issue 3080).
RERUNS_KEY = "reruns"
RERUN_SETTLE_SECONDS = 600
#: How many re-runs GitHub refused at one head before the step stops
#: parking for another (archived issue 3006): the tick asks again at most once.
RERUN_REFUSALS_MAX = 2
#: How many re-runs GitHub accepted at one head the step parks `CI_RERUN_DUE`
#: for after a CI-fix round ended there `no_change` (archived issue 3080, owner decision
#: 2026-11-12): the tick's free re-run, spent before the round on one flake,
#: can answer red on another (archived pull request 3049 at dd72fa3e, archived pull request 3055 at d82d2635
#: refused unchanged and merged green on a manual re-run). Written to match
#: `swarm_api.cirerun.RERUNS_PER_HEAD_MAX` (re-exported by mergewake), held
#: equal to it. Without a round the head keeps one.
RERUNS_PER_HEAD_MAX = 2

#: The park codes of a red reading a CI-fix round may still fix: rounds are
#: left and the tick has not claimed the next one yet, or one is running at
#: this head. Never `checks_failed` while either holds.
CI_FIX_PENDING = "ci_fix_pending"
CI_FIX_RUNNING = "ci_fix_running"
#: The park code of a green head the repository's merge train ejected twice
#: (archived issue 3313): the step's free re-board at that head is spent and a CI-fix round
#: is left, so swarm-api's merge wake tick submits one with the train run's
#: failing jobs (`failed`, `train_ejection_failed`) as its excerpt. A round
#: claimed at the head parks CI_FIX_RUNNING, as a red reading's does.
TRAIN_FIX_PENDING = "train_fix_pending"
#: The park code of a red reading whose failing jobs the tick re-ran at this
#: head less than RERUN_SETTLE_SECONDS ago, or whose re-run's workflow run
#: attempt is still running past that (archived issue 3006): the re-run has not answered
#: yet. MERGE_CI_MAX_SECONDS bounds it.
CI_RERUN_PENDING = "ci_rerun_pending"
#: The park code of a red reading with no CI-fix round left to ask for and no
#: re-run recorded at this head (archived issue 2351, the owner 2026-10-27): swarm-api's wake
#: tick re-runs the failing Actions jobs only for a merge parked CI_PENDING
#: (`mergewake._rerun_first`), so refusing on the FIRST red reading meant the
#: free re-run never ran -- a transient red (trivy failing to download its
#: DB) refused a whole lane. Parked ONCE per head (`_rerun_due`): a red
#: re-run, a re-run GitHub refused, or a second red reading with nothing
#: re-run (the tick found no Actions job to re-run) refuses `checks_failed`.
#: A CI-fix round that ended at the red head with `no_change` reaches it too
#: (archived issue 2684): task_d2698b60 diagnosed a flaky shard on archived pull request 2603 and asked for
#: a re-run, and the step refused without one (task_69eb7362). There a
#: re-run GitHub refused (`error`) re-ran nothing, so it is not the head's
#: free re-run (archived issue 3006, archived pull request 2971 at a1e16b2c): the step parks again while
#: fewer than RERUN_REFUSALS_MAX refusals are recorded at the head, then
#: refuses naming the last refusal's error. After that round an accepted
#: re-run that answered red parks it again while fewer than
#: RERUNS_PER_HEAD_MAX are recorded at the head (archived issue 3080).
CI_RERUN_DUE = "ci_rerun_due"
#: The park code of a red reading no CI-fix round can fix (archived issue 2046): the
#: publish that wrote this head -- the opener's, or the CI-fix round's that
#: ended at it -- touched `.github/workflows/` and swarm-api refused the push
#: WORKFLOW_SCOPE_MISSING (the repository's registration does not have
#: `workflow_files` switched on), so the workflow lines are in
#: WORKFLOW_PATCH_FILE in that attempt's artifacts and the branch does not
#: have them. CI is red by construction, and a round can only make the same
#: edit and be refused again (task_58815d23, task_d91ca0c9: `checks_failed`
#: after the round, at the unchanged head). The step parks for the operator
#: instead, and swarm-api's tick waits for the head to move without reading
#: the checks or asking for a round (`swarm_api.mergewake.
#: WORKFLOW_PATCH_PENDING`, held equal to it).
WORKFLOW_PATCH_PENDING = "workflow_patch_pending"
#: The broker's refusal code, and the patch's name
#: (`agent_worker.lifecycle.WORKFLOW_PATCH_FILE`), restated: this module does
#: not import the lifecycle.
WORKFLOW_SCOPE_MISSING = "workflow_scope_missing"
WORKFLOW_PATCH_FILE = "workflow-lines.patch"
#: The most refused paths a park's message names.
WORKFLOW_PATHS_NAMED = 10

#: A CONFLICTING pull request is never waited on for checks: GitHub runs none
#: on it (archived issue 1076, measured on PR 1028: `checks_timeout` after 366 min while
#: GitHub said CONFLICTING and "no checks reported"). It is handed to a
#: conflict fix round instead -- a claude-code continuation on the pull
#: request's branch that merges the base in, submitted by swarm-api's wake
#: tick exactly as a CI-fix round is -- and parks on one of these two codes
#: meanwhile. Its rounds are `merge_fix.conflict_rounds`, beside the CI
#: rounds and counted apart from them
#: (`swarm_api.mergewake.CONFLICT_ROUNDS_KEY`, held equal to it).
CONFLICT_FIX_PENDING = "conflict_fix_pending"
CONFLICT_FIX_RUNNING = "conflict_fix_running"
CONFLICT_ROUNDS_KEY = "conflict_rounds"
#: How many SPENT conflict fix rounds a merge step gets before it refuses
#: `merge_conflict`. TWO, the PR-side CI fixer's own bound
#: (`swarm_api.cifix.DEFAULT_MAX_ATTEMPTS`, scripts/ci-fix.sh's
#: MAX_FIX_ATTEMPTS). A round is spent when it failed or was refused (an
#: `error`), was never submitted (no task), or ended without pushing a head
#: other than the one it was given: two rounds that could not resolve a
#: conflict will not be helped by a third. A round that resolved its
#: conflict and pushed a new head is NOT spent (archived issue 3073): a later conflict is
#: main moving again, a new conflict, not the round failing (archived pull request 3036, archived pull request 3342
#: and wf_76d8600f were refused after two rounds that both succeeded). Not
#: the workflow's `merge_fix_rounds`, which is about red CI and defaults to
#: none: a conflict nobody resolves is never mergeable at all.
MERGE_CONFLICT_ROUNDS_MAX = 2
#: The most conflict fix rounds a merge step gets WHATEVER they achieved:
#: the cost backstop (archived issue 3073). MERGE_CI_MAX_SECONDS does not bound rounds
#: across moving heads -- it is measured per head (`_ci_wait_age` starts
#: again when a round moves the head) -- so without this a base that keeps
#: moving would buy an agent run per move for ever. SIX: three times the
#: spent budget, room for a busy main to move under the branch a few times
#: while every round succeeds.
MERGE_CONFLICT_ROUNDS_TOTAL_MAX = 6

#: The PR-side CI fixer's record on its fix task (archived issue 1073): scripts/ci-fix.sh
#: submits a `continues_task` workflow for a red `swarm/<task>` pull request
#: and swarm-api stamps `metadata.ci_fix` (`swarm_api.cifix.stamp`), naming
#: the pull request, with a `postback` state only the API writes. Restated
#: because the worker image carries no control plane; held equal to it.
CI_FIX_METADATA_FIELD = "ci_fix"
CI_FIX_POSTBACK_FIELD = "postback"
CI_FIX_POSTBACK_STATES = frozenset({"pending", "posted", "gave_up"})
#: How many of the tenant's CI-fixer tasks for one pull request of one branch
#: are read. swarm-api refuses a fixer past `cifix.MAX_ATTEMPTS_CEILING` (3)
#: per pull request, so 10 is that cap with room for any a person submitted
#: by hand before it existed; past it the newest are not looked at, and an
#: unmatched head is `head_moved` as before.
CI_FIXER_TASKS_READ = 10

#: The step's summary key naming each fix-round record it could not read
#: (archived issue 2373): its own task, a round's, a recorded fixer's. At most
#: FIX_RECORDS_UNREAD_MAX of them, each reason FIX_RECORDS_UNREAD_CHARS long,
#: so a `merge_fix` record listing many rounds cannot grow the summary.
FIX_RECORDS_UNREAD_KEY = "fix_records_unread"
FIX_RECORDS_UNREAD_MAX = 5
FIX_RECORDS_UNREAD_CHARS = 200

#: swarm-api's record of every platform fix round's pushed head, against the
#: PULL REQUEST (repository + number), on the task whose `swarm/<id>` branch
#: it is on (epic archived issue 1334: HANG-LEASE's merge refused PR 1338 at the head a fix
#: task of another workflow pushed, 2026-10-15 02:16Z). Written by
#: `swarm_api.cifix.record_fix_heads`; restated because the worker image
#: carries no control plane, held equal to it.
PR_FIX_HEADS_FIELD = "pull_request_fix_heads"
#: How many of its entries are read, newest first: all that swarm-api keeps
#: (`cifix.FIX_HEADS_KEPT`), each one a task read and a signature check.
PR_FIX_HEADS_READ = 20

#: The park code after an update-branch whose new head GitHub had not made
#: within the bounded re-read: the call is asynchronous. swarm-api's tick
#: (`swarm_api.mergewake.BRANCH_UPDATE_PENDING`) then waits for the head to
#: move rather than reading the old head's checks, which were green.
BRANCH_UPDATE_PENDING = "branch_update_pending"

#: The park code of a pull request this step put in its base's merge queue:
#: swarm-api's wake tick reads the queue for it, not the checks
#: (`swarm_api.mergewake.MERGE_QUEUED`, held equal to it).
MERGE_QUEUED = "merge_queued"

#: The repository's own merge train (owner decisions 2026-10-14 "A1 Merge
#: train" and 2026-11-03, turning it on): .github/workflows/merge-train.yml
#: and scripts/merge-train.sh board green `ready` pull requests, test them
#: together on the base and squash-merge each. ONE SWITCH, the same one both
#: workflows read: the repository variable `MERGE_TRAIN`, exactly `on`
#: (`merge-train.sh tick`, auto-merge.yml's gate step 5b). Anything else, or
#: no variable, is the train off and this step exactly as before.
REPOSITORY_TRAIN_VARIABLE = "MERGE_TRAIN"
REPOSITORY_TRAIN_ON = "on"
#: The label the train boards by (`merge-train.sh select`).
REPOSITORY_TRAIN_LABEL = "ready"
#: A pull request whose review said NOT_YET (owner decision, 9 November
#: 2026). A lane's merge refused `verdict_not_merge`, an operator labelled the
#: green pull request `ready`, and native auto-merge merged on CI alone the
#: regression the review had found. So a `verdict_not_merge` refusal labels
#: the pull request with this, takes `ready` off, turns auto-merge off and
#: comments the findings once (`_hold_not_yet`); while it is on,
#: scripts/check-closing-references.sh -- which auto-merge.yml's gate and the
#: merge train both run -- refuses `ready`. Only a merge step that reads a
#: later MERGE takes it off (`_clear_not_yet`): a green CI run never does.
REVIEW_NOT_YET_LABEL = "review-not-yet"
#: The hidden first line of the NOT_YET comment, with the review's task id
#: after it: one comment per review, however often the refusal is reached.
REVIEW_NOT_YET_MARKER = "<!-- swarm-merge review-not-yet review="
#: The comment's bounds: findings listed, characters per finding, characters
#: in all. The findings are an agent's text on a page anyone with read access
#: sees, bounded and scrubbed like every other comment this step posts.
REVIEW_NOT_YET_FINDINGS_SHOWN = 20
REVIEW_NOT_YET_FINDING_CHARS = 300
REVIEW_NOT_YET_COMMENT_CHARS = 8000
#: The commit status the train posts on each head it lands, which the
#: runbook's ruleset change requires (`merge-train.sh` TRAIN_CONTEXT).
REPOSITORY_TRAIN_CONTEXT = "merge-train"
#: How the train's ejection comment begins (`merge-train.sh eject_pr`).
REPOSITORY_TRAIN_EJECTED = "**Ejected from the merge train"
#: The line a park after the step's one free re-board at a head carries in
#: its `pending` (archived issue 3313). The fenced park (`ControlPlane.park_ci_pending`)
#: keeps only the code, head, pull request, `pending` and `failed` of a
#: wait, so the re-board is recorded where `metadata.merge_wait` keeps it;
#: swarm-api's wake tick reads it only to tell a CI_FIX_RUNNING park on a
#: train round (green at its head, `mergewake.TRAIN_REBOARDED`, held equal
#: to it) from a red head's, and never rewrites it; a CI park's `pending` is
#: replaced by its own reading. Tenant-writable: a
#: forged one can at worst skip the re-board, which refuses or asks for a
#: round sooner.
TRAIN_REBOARDED = "re-boarded once after the merge train's ejection"
#: The line a park carries in its `pending` once the step put `ready` back at
#: a head its OWN conflict fix round pushed (issue 381, `_own_fix_ready_lost`):
#: the round's push moved the head, so auto-merge.yml's gate took `ready` off
#: ("head changed after the label was applied"), which is the step's own doing,
#: never the train's ejection. Recorded where TRAIN_REBOARDED is, for the same
#: reason, so the re-label is once per head: `ready` lost again at a head
#: carrying it is a person's. Tenant-writable: a forged one can at worst skip
#: the re-label, which parks for a person sooner.
OWN_FIX_RELABELLED = "labelled `ready` again after this step's own conflict fix moved the head"
#: `ci_stuck`'s `why` of a train park handed to a person (issue 381): `ready`
#: lost at a head this step's own conflict fix pushed, and the step may not
#: label it again -- no MERGE verdict, or already re-labelled at that head.
#: The park is the CI_WAIT_STUCK one, so the console leads with its line and
#: a person's "I'm ready" re-reads the pull request.
OWN_FIX_READY_LOST = "own_conflict_fix_ready_lost"
#: A failing line of the ejection comment: `- [name](url)` as `eject_pr`
#: writes it, or `* name: url`.
_EJECTION_FAILED = re.compile(
    r"^\s*[-*]\s+(?:\[(?P<link>[^\]]+)\]\(\S+\)|(?P<named>.+?):\s+\S+://\S+)\s*$")
#: The train's "does not board" comment (`merge-train.sh tell_skip`,
#: SKIP_MARKER and SKIP_HEADLINE, held equal to it): its first line is
#: `<!-- merge-train-skip head=<sha> reason=<key> -->`, its second
#: `**The merge train skips it: <why>.**`. The train decides why it passes
#: over a `ready` pull request; the step only reads what it said, at its head.
REPOSITORY_TRAIN_SKIP = "<!-- merge-train-skip"
REPOSITORY_TRAIN_SKIP_HEADLINE = "**The merge train skips it: "

#: Who commits GitHub's own merge commits -- `update-branch`, the web UI --
#: and signs them, so `verification.verified` is true. A two-parent commit
#: anyone else made can carry any tree, so the walk takes one of those only
#: once its tree is shown to be the clean merge of its parents
#: (`_merge_impurity`, FIX-MERGE-PURE-BASE-MERGE).
GITHUB_COMMITTER_EMAIL = "noreply@github.com"

#: The refusal code of a step whose pull request a person on it pushed a
#: commit to (archived issue 2505). The owner, 2026-10-27 (issue triage, epic archived issue 2525): "a distinct
#: non-failure end: superseded_by_person_push (not FAILED) when the committer
#: is not the platform identity, so failure-review stops filing it; a foreign
#: head from an unknown branch-mate still refuses." The refusal is unchanged:
#: `_accept` takes no head a person made of content, and nothing merges. A
#: person's push is a one-parent commit or, since archived issue 3601 (the owner's hand
#: merges of main into six train-parked pull requests, 2026-11-06 23:25Z), a
#: two-parent merge of the base onto an accepted head that `_merge_impurity`
#: refused: their conflict resolution is their content. The
#: step's end cause is the frozen `EndCause`, which has no such member yet, so
#: until contract request SUPERSEDED_BY_PERSON_PUSH lands the step ends
#: FAILED/MERGE_REFUSED with this code, and failure-review's `person_push`
#: rule (`swarm_api.failuredigest.SUPERSEDED_BY_PERSON_PUSH`, held equal to
#: it) skips it.
SUPERSEDED_BY_PERSON_PUSH = "superseded_by_person_push"

#: The refusal code of a step whose train-parked pull request a person took
#: `ready` off by hand (archived issue 3602; archived pull request 3490 and archived pull request 3475, each with a User comment
#: saying why and no ejection marker). The issue timeline's latest
#: `unlabeled` event for `ready` names who removed it: both platform removers
#: -- auto-merge.yml's gate and `merge-train.sh eject_pr` -- use the
#: workflow's token, so theirs is a Bot. A person's removal is a decision, not
#: a defect, and nothing merges or boards. The step's end cause is the frozen
#: `EndCause`, which has no such member, so the step ends FAILED/MERGE_REFUSED
#: with this code, and failure-review's `person_ready_removal` rule
#: (`swarm_api.failuredigest.READY_REMOVED_BY_PERSON`, held equal to it)
#: skips it.
READY_REMOVED_BY_PERSON = "ready_removed_by_person"

#: The committer addresses the platform commits under when it names no
#: person: `WorkerConfig.git_author_email`'s default and
#: `gitidentity.BOT_GIT_IDENTITY`'s, held equal. Restated, not imported, so
#: the merge action does not load the worker's whole configuration module.
PLATFORM_COMMITTER_EMAILS = frozenset({
    "swarmcloud-agent@users.noreply.github.com",
    "swarmcloud@users.noreply.github.com",
})

#: How every commit the worker pushes ends its message
#: (`Worker._worker_commit_message`: "Made by the worker for task <id>.";
#: `lifecycle.replay_agent_commits` ends each kept agent commit with it too).
#: Since archived issue 765 the worker publishes AS the person who dispatched the work, so
#: its commits' committer names that person; this line is what still says
#: the platform made them. A platform head the step did not accept is a
#: defect for failure-review, never a person's push.
WORKER_COMMIT_LINE = "Made by the worker for task "

#: The marks a task carries when it is a writer with a gate of its own, not
#: a person's plain lane: a CI-fix or PR-side fix (`ci_fix`), a round of a
#: merge step (`merge_fix_round`, `merge_conflict_round`), a fix loop's
#: review-fix round (`fix_loop_round`), pr-shepherd's conflict fix
#: (`pr_shepherd`) and an issue run's step (`issue_run`). What
#: `cifix.live_plain_continuation` skips (`PR_WRITER_KINDS` and
#: `ISSUE_RUN_METADATA_KEY`), restated because the worker image does not
#: load swarm-api (held equal to it).
#: A head such a task pushed is the platform's, and `head_moved` when not
#: accepted (`_person_lane`).
LANE_WRITER_MARKS = ("ci_fix", "merge_fix_round", "merge_conflict_round", "fix_loop_round",
                     "pr_shepherd", "issue_run")

#: The summary key listing every base merge the walk took that GitHub did not
#: commit: a person's (or anyone's) clean merge of the base on top of an
#: accepted head. The owner, 2026-10-26: "accept a pure base merge, and record who
#: made it" -- F05 of archived issue 2379, where a person's merge of main ended a parked
#: merge step FAILED head_moved that auto-merge.yml's `is_pure_base_merge`
#: accepts from anyone. Each entry is `_commit_record`'s.
PURE_BASE_MERGES_KEY = "pure_base_merges"

#: A 405/422 from the merge call that means the branch is behind: the
#: update row, not a refusal.
_OUT_OF_DATE = re.compile(r"out of date|not up to date|is behind", re.IGNORECASE)
#: A 405/422 (merge) or 422 (update-branch) that names a merge conflict.
_CONFLICT = re.compile(r"conflict", re.IGNORECASE)
#: A 422 from a branch delete that means the branch is already gone.
_REF_GONE = re.compile(r"reference does not exist", re.IGNORECASE)
#: A 405/422 from the merge call that means the base merges only through a
#: merge queue: GitHub's "Changes must be made through the merge queue",
#: alone (405) or under "Repository rule violations found" (422).
_MERGE_QUEUE = re.compile(r"merge queue", re.IGNORECASE)
#: A 403 that is GitHub's plan answer, not a missing right: a private
#: repository on a plan without rulesets (or branch protection) is answered
#: "Upgrade to GitHub Pro or make this repository public to enable this
#: feature." (measured on example-org/peer-app, 2026-10-10). Read as "the plan
#: has none", exactly as a 404 is, only on a repository GitHub's own document
#: says is private: a public one has rulesets on every plan, so there the
#: answer is not the plan's truth and reads as an outage (issue 16). Any
#: other 403 still refuses.
_PLAN_LACKS_FEATURE = re.compile(
    r"upgrade to github pro|make this repository public to enable this feature",
    re.IGNORECASE,
)
#: Where GitHub's own error bodies point. A `documentation_url` elsewhere is
#: not GitHub's plan answer, whatever its message says.
_GITHUB_DOCS = re.compile(r"^https://docs\.github\.com/", re.IGNORECASE)

#: `RequiredChecks.source`: where the required checks came from, recorded as
#: the step's `required_checks_source`. The two `none_*` sources read nothing
#: required, so every check at the head must be green and one must exist.
CHECKS_FROM_RULESETS = "rulesets"
CHECKS_FROM_CLASSIC = "classic"
CHECKS_NONE_ALL_CHECKS = "none_all_checks"
CHECKS_NONE_PLAN_LIMITED = "none_plan_limited_all_checks"

#: The hosts `GitHubMerger` can merge on: github.com, where the tenant's
#: token may be sent at all (`forge.may_receive_forge_token`, archived issue 307).
MERGEABLE_HOSTS = forge_mod.GITHUB_HOSTS

#: The closing references one merge reads: one page, the close script's own
#: (`scripts/close-merged-issues.sh` `PAGE=100`). GitHub links far fewer; past
#: a page the page is closed and `issues_beyond_page` recorded, never a
#: silent partial close.
CLOSING_PAGE = 100

_SHA = re.compile(r"^[0-9a-f]{40}$")

_CLOSING_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!) {"
    " repository(owner: $owner, name: $name) {"
    " pullRequest(number: $number) {"
    f" closingIssuesReferences(first: {CLOSING_PAGE}) {{"
    " totalCount nodes { number state repository { nameWithOwner } } } } } }"
)

_QUEUE_ENTRY = "mergeQueueEntry { id position state enqueuedAt }"

_ENQUEUE_MUTATION = (
    "mutation($pullRequestId: ID!, $expectedHeadOid: GitObjectID!) {"
    " enqueuePullRequest(input: {pullRequestId: $pullRequestId,"
    " expectedHeadOid: $expectedHeadOid}) {"
    f" {_QUEUE_ENTRY} }} }}"
)

#: Turns native auto-merge off (`_hold_not_yet`).
_DISABLE_AUTO_MERGE_MUTATION = (
    "mutation($pullRequestId: ID!) {"
    " disablePullRequestAutoMerge(input: {pullRequestId: $pullRequestId}) {"
    " pullRequest { number } } }"
)

#: Whether the pull request is in its base's merge queue, and the last reason
#: GitHub gave for taking it out.
_QUEUE_QUERY = (
    "query($owner: String!, $name: String!, $number: Int!) {"
    " repository(owner: $owner, name: $name) {"
    " pullRequest(number: $number) {"
    f" isInMergeQueue {_QUEUE_ENTRY}"
    " timelineItems(last: 1, itemTypes: [REMOVED_FROM_MERGE_QUEUE_EVENT]) {"
    " nodes { ... on RemovedFromMergeQueueEvent { reason createdAt } } } } } }"
)

# ---------------------------------------------------------------------------
# The rules auto-merge.yml also states (§8)
# ---------------------------------------------------------------------------


def title_is_placeholder(title: str) -> bool:
    """Gate 1's prefix, OR the worker's own `pr-title.txt` rule.

    Gate 1 refuses `[swarm] task_` after leading whitespace, in any case; the
    author's worker refuses a `pr-title.txt` carrying the retired shape
    anywhere, with any spacing (archived issue 214). The union is the worker's rule: STRICTER
    than gate 1 (`Fix [swarm] task_ handling` passes the gate and is refused
    here) -- §8 allows the merge to be the stricter, never the looser.
    """
    return (
        title.lstrip().lower().startswith(PLACEHOLDER_TITLE_PREFIX)
        or RETIRED_TITLE_RE.search(title) is not None
    )


def check_run_finished(run: Mapping[str, Any]) -> bool:
    """Whether a check run has finished: `status` is `completed`, OR it
    carries a conclusion together with a `completed_at`.

    The owner's decision of 2026-10-23 (CHECK-STUCK, part of archived issue 2031): a run that
    carries a conclusion and a completed_at is judged by its conclusion,
    whatever `status` says. GitHub left PR 2006's `secret scan` at
    `in_progress` with `conclusion: success` and a `completed_at`, its
    workflow run completed/success, and this step waited out its 6 h on it.
    A run with no conclusion stays pending; one `completed` with no
    conclusion is finished and, having no green conclusion, not green.
    swarm-api's `forgechecks.check_run_finished`, `merge-train.sh judge` and
    auto-merge.yml's gates 5-6 state the same rule, held equal to it.
    """
    if run.get("status") == "completed":
        return True
    return bool(run.get("conclusion")) and bool(run.get("completed_at"))


def other_check_blocks(run: Mapping[str, Any]) -> bool:
    """A check at the head that holds the merge: not finished
    (`check_run_finished`), or finished with a conclusion other than
    success, skipped or neutral. STRICTER than gate 5, which holds only on
    four conclusions (§8)."""
    if not check_run_finished(run):
        return True
    return (run.get("conclusion") or "") not in OTHER_TOLERATED


class ActionsSuite(NamedTuple):
    """What the Actions run that made one check suite says (`actions_suites`)."""

    event: str | None
    branch: str | None
    #: The Actions run's own conclusion (`cancelled_by_its_workflow`, archived issue 2582).
    conclusion: str | None = None
    #: A newer Actions run of the same workflow and event, from the same
    #: branch, is at the sha: the run that concurrency cancelled this one.
    superseded: bool = False
    #: The Actions run's id, and its LATEST attempt's status and number
    #: (GitHub serves the newest attempt): what holds a re-run the tick asked
    #: for while that run is still running (`_rerun_running`, archived issue 3006).
    run_id: int | None = None
    status: str | None = None
    run_attempt: int | None = None


_NO_SUITE = ActionsSuite(None, None)


def actions_suites(runs: Iterable[Any]) -> dict[int | None, ActionsSuite]:
    """`GET actions/runs?head_sha=` read as `ActionsSuite`s, by check suite id.

    A run is superseded when another run at the sha has the same
    `workflow_id`, event and head branch and a larger id (GitHub's run ids
    grow), finished or not: a concurrency group cancels the older run when
    the newer one starts, and the newer one may not have created a given
    check run yet (archived issue 2582). A run with no `workflow_id` is never superseded.
    """
    rows = [_mapping(run) for run in runs]
    suites: dict[int | None, ActionsSuite] = {}
    for run in rows:
        suite = _int(run.get("check_suite_id"))
        event, branch = _str(run.get("event")), _str(run.get("head_branch"))
        if suite is None or not (event or branch):
            continue
        workflow, run_id = _int(run.get("workflow_id")), _int(run.get("id"))
        superseded = workflow is not None and run_id is not None and any(
            _int(other.get("workflow_id")) == workflow
            and _str(other.get("event")) == event
            and _str(other.get("head_branch")) == branch
            and (_int(other.get("id")) or 0) > run_id
            for other in rows)
        suites[suite] = ActionsSuite(event, branch, _str(run.get("conclusion")), superseded,
                                     run_id, _str(run.get("status")),
                                     _int(run.get("run_attempt")))
    return suites


def _other_branch_push(suite: ActionsSuite | None, head_ref: str | None) -> bool:
    """Whether a check suite was triggered by a push to a known branch that
    is not `head_ref` -- another branch's result at a shared sha, not the
    pull request's (archived issue 2365). False when anything is unknown."""
    if suite is None or head_ref is None:
        return False
    return suite.event == "push" and suite.branch is not None and suite.branch != head_ref


def _event_group(run: Mapping[str, Any]) -> str | None:
    """What a run is grouped by: the event that triggered its check suite;
    without one, its check suite (a credential that cannot read Actions runs
    still never lets one suite outvote another); without either, None."""
    event = run.get("event")
    if isinstance(event, str) and event:
        return event
    suite = run.get("check_suite_id")
    return f"check suite {suite}" if suite is not None else None


def latest_per_event(runs: list[Mapping[str, Any]]) -> list[tuple[str | None, Mapping[str, Any]]]:
    """The latest run of each event among the runs of ONE check, as (event, run).

    The owner's decision of 2026-10-22 (CHECK-RULE, part of archived issue 1999 and archived issue 1778): a
    re-run replaces the earlier runs of ITS OWN event, never another's. Runs
    are ordered as `latest_reading` orders them: by GitHub's run id, which a
    re-run increases, then by position; runs with no id (commit statuses)
    first. Groups come oldest latest run first, which is the label's order.
    """
    ordered = sorted(enumerate(runs), key=lambda item: (
        item[1].get("run_id") is not None, item[1].get("run_id") or 0, item[0]))
    latest: dict[str | None, tuple[int, Mapping[str, Any]]] = {}
    for rank, (_position, run) in enumerate(ordered):
        latest[_event_group(run)] = (rank, run)
    deciding = [(event, run) for event, (_rank, run)
                in sorted(latest.items(), key=lambda item: item[1][0])]
    others = [run for _event, run in deciding]
    return [(event, {**run, "conclusion": CANCELLED_CONCLUSION}
             if cancelled_by_its_workflow(run, others) else run)
            for event, run in deciding]


def cancelled_by_its_workflow(run: Mapping[str, Any],
                              deciding: Iterable[Mapping[str, Any]]) -> bool:
    """Whether a check run that finished red is read as `cancelled` because
    its Actions run was (archived issue 2582, the owner 2026-10-28).

    `ci-gate` and security.yml's folded name-keepers run under `if: always()`,
    so inside a workflow run concurrency cancelled they still run and conclude
    `failure` over needs that were only cancelled: archived pull request 2565's push ci-gate at
    968d9949 read red, the branch's newer push run had not created its own
    yet, and the step refused `checks_failed` although no job had failed. So a
    check run that finished with any conclusion but `success`
    (`PASSED_IN_ITS_RUN`) -- `skipped` too, which is what a gate under
    `!cancelled()` may conclude in a cancelled run, and which would otherwise
    read green -- in an
    Actions run that concluded `cancelled` (`workflow_conclusion`), is read
    as cancelled -- pending, never green (`cancelled_run`) -- when a newer run
    of the same workflow and event is at the head (`workflow_superseded`) or
    another event's deciding run (`deciding`, the check's latest run of each
    event) passed the check. A red check in a run nobody cancelled stays red,
    and so does one in a cancelled run with neither: nothing then says the
    failure was not real. swarm-api's `forgechecks.cancelled_by_its_workflow`
    is the same rule, held equal to it.
    """
    if run.get("workflow_conclusion") != CANCELLED_CONCLUSION or not check_run_finished(run):
        return False
    if (run.get("conclusion") or "") in (PASSED_IN_ITS_RUN, CANCELLED_CONCLUSION):
        return False
    if run.get("workflow_superseded") is True:
        return True
    return any(other is not run and check_run_finished(other)
               and (other.get("conclusion") or "") in REQUIRED_GREEN for other in deciding)


def cancelled_run(run: Mapping[str, Any]) -> bool:
    """A run that finished `cancelled`: pending, never failed (archived issue 1778).

    The owner released bundle H09, 2026-10-27, archived issue 1778's second expectation: "a check
    whose LATEST run is cancelled is still not green and waits, rather than
    failing the merge". A cancelled run is one someone stopped -- the operator
    cancelling stranded runs to re-run them, on 2026-10-21 -- not a verdict on
    the head, so it waits for its re-run as a run still in progress does
    (`MERGE_CI_MAX_SECONDS` still bounds the wait). A red latest run of
    another event still wins: a re-run of the cancelled one cannot make it
    green. swarm-api's `forgechecks`, `merge-train.sh judge` and auto-merge.yml's
    gates 5-6 state the same rule.
    """
    return check_run_finished(run) and run.get("conclusion") == CANCELLED_CONCLUSION


def _completed_instant(run: Mapping[str, Any]) -> datetime | None:
    """A run's `completed_at` as an aware instant, or None when it has none."""
    value = run.get("completed_at")
    if not isinstance(value, str) or not value:
        return None
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return instant if instant.tzinfo is not None else None


def cancelled_since(groups: Iterable[list[Mapping[str, Any]]]) -> datetime | None:
    """When a reading became one whose ONLY problem is cancelled runs (archived issue 1778).

    `groups` are the runs of each check the decision judges, one list per
    check. The reading is cancelled-only when every check has runs, every
    event's latest run (`latest_per_event`) has finished, at least one is
    `cancelled` (`cancelled_run`) and none failed -- the caller asks only of
    a reading with nothing failed. Every deciding run having finished, the
    reading has not changed since the last of them did, so the newest
    `completed_at` among them is when the first such reading could be made:
    the start of `MERGE_CI_CANCELLED_MAX_SECONDS`. Read from GitHub, not from
    the park record, because a CI park's record (`merge_wait`) carries no
    field for it and swarm-api's park body is strict. A re-run makes a new
    latest run, still running or green, so it ends the bound; one cancelled
    again starts it afresh. None when the reading is not cancelled-only, or
    when a deciding run has no `completed_at` (a commit status): that reading
    keeps `MERGE_CI_MAX_SECONDS`.
    """
    latest: list[Mapping[str, Any]] = []
    for runs in groups:
        mine = [run for _event, run in latest_per_event(runs)]
        if not mine:
            return None
        latest.extend(mine)
    if not latest or not all(check_run_finished(run) for run in latest):
        return None
    if not any(cancelled_run(run) for run in latest):
        return None
    instants = [_completed_instant(run) for run in latest]
    if any(instant is None for instant in instants):
        return None
    return max(instant for instant in instants if instant is not None)


def _judge_latest(runs: list[Mapping[str, Any]], green: frozenset[str] | set[str]) -> str:
    latest = [run for _event, run in latest_per_event(runs)]
    if not latest:
        return "pending"
    if not all(check_run_finished(run) for run in latest):
        return "pending"
    if all((run.get("conclusion") or "") in green for run in latest):
        return "green"
    if all(cancelled_run(run) or (run.get("conclusion") or "") in green for run in latest):
        return "pending"
    return "failed"


def required_check_state(runs: list[Mapping[str, Any]]) -> str:
    """The runs of ONE required check: "green", "pending" or "failed".

    Decided by the LATEST run of EACH event that ran it (the owner, 2026-10-22):
    green only when every event's latest run is green, pending when any is
    not finished (`check_run_finished`; or there is none) or every one not
    green is cancelled (`cancelled_run`, archived issue 1778), failed otherwise. A red push run is
    never outvoted by a green pull_request run (CI-EARLY, archived issue 1694); a flake
    re-run green no longer holds the check (archived issue 1999, archived issue 1778). swarm-api's
    `forgechecks.required_check_state` is the same rule, held equal to it.
    """
    return _judge_latest(runs, REQUIRED_GREEN)


def failing_run_ids(runs: list[Mapping[str, Any]],
                    green: frozenset[str] | set[str]) -> set[int] | None:
    """GitHub's ids of the runs that make ONE check red: each event's latest
    run (`latest_per_event`) that finished with a conclusion not in `green`,
    and not `cancelled` (`cancelled_run`, archived issue 1778: pending, not red). None
    when one of them has no id -- a commit status, which no re-run
    replaces. What `_rerun_settling` matches against the jobs the tick
    re-ran: a re-run makes new ids, so a red one is no longer among them."""
    ids: set[int] = set()
    for _event, run in latest_per_event(runs):
        if (not check_run_finished(run) or cancelled_run(run)
                or (run.get("conclusion") or "") in green):
            continue
        run_id = run.get("run_id")
        if not isinstance(run_id, int) or isinstance(run_id, bool):
            return None
        ids.add(run_id)
    return ids


def required_check_label(runs: list[Mapping[str, Any]]) -> str:
    """What a failed check's label says in brackets: the latest run's
    conclusion per event, `push: success, pull_request: failure`; one
    conclusion alone when no run carries an event."""
    return ", ".join(
        str(run.get("conclusion") or run.get("status")) if event is None
        else f"{event}: {run.get('conclusion') or run.get('status')}"
        for event, run in latest_per_event(runs)
    )


def judge_other_checks(checks: list[CheckFacts]) -> tuple[list[str], list[str]]:
    """The no-required path's decision over every check at the head: the
    labels of the checks pending and of the checks failed.

    One rule for every check (the owner, 2026-10-22, CHECK-RULE-2, part of archived issue 1999):
    each check -- its name and App, so one App's run never supersedes
    another's -- is judged by the latest run of each event that ran it
    (`latest_per_event`), and only those deciding runs by
    `other_check_blocks`. A superseded failure, or a superseded run still in
    progress, no longer holds the merge. A check with an event's latest run
    failed is failed even beside one still running: waiting cannot make it
    green, and the merge refused on it before this rule too. A deciding run
    that finished `cancelled` is pending, not failed (`cancelled_run`,
    archived issue 1778). The label names the deciding run of each event, as
    `required_check_label` does.
    """
    by_check: dict[tuple[str, int | None], list[dict[str, Any]]] = {}
    for check in checks:
        by_check.setdefault((check.name, check.app_id), []).append(check.as_run())
    pending: list[str] = []
    failed: list[str] = []
    for (name, _app_id), runs in by_check.items():
        blocking = [run for _event, run in latest_per_event(runs) if other_check_blocks(run)]
        if not blocking:
            continue
        label = f"{name} ({required_check_label(runs)})"
        if any(check_run_finished(run) and not cancelled_run(run) for run in blocking):
            failed.append(label)
        else:
            pending.append(label)
    return pending, failed


def latest_reading(runs_by_check: Mapping[str, list[CheckFacts]],
                   green: frozenset[str] | set[str]) -> tuple[list[str], list[str]]:
    """What a CI park RECORDS (WAIT-RECORD, part of archived issue 1782): the checks pending
    and the checks failed, by name, each judged by its LATEST run of each
    event (`latest_per_event`), as the decision is.

    A check's runs are ordered by GitHub's run id, which a re-run increases,
    so a run cancelled and then superseded by a success of the same event is
    green here. No run is pending; so is any event's latest run not
    finished (`check_run_finished`), and a check whose every latest run not
    in `green` is cancelled (`cancelled_run`, archived issue 1778). Otherwise a check with any event's latest run's conclusion
    not in `green` is failed.

    A RECORD, NOT THE DECISION: the merge decides on `required_check_state`
    and `judge_other_checks`. The record is what the "Why it's waiting"
    panel names; it never decides anything, and for a required check it
    reads exactly what the decision reads (CHECK-RULE, part of archived issue 1999).
    """
    pending: list[str] = []
    failed: list[str] = []
    for name, runs in runs_by_check.items():
        state = _judge_latest([run.as_run() for run in runs], green)
        if state == "pending":
            pending.append(name)
        elif state == "failed":
            failed.append(name)
    return sorted(pending), sorted(failed)


# ---------------------------------------------------------------------------
# The forge, behind one small interface
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PullRequestFacts:
    number: int
    state: str
    merged: bool
    draft: bool
    title: str
    head_sha: str | None
    head_ref: str | None
    head_repo: str | None
    base_ref: str | None
    base_repo: str | None
    #: True, False, or None while GitHub has not computed it.
    mergeable: bool | None
    merge_commit_sha: str | None = None
    #: GitHub's `mergeable_state`: `behind` when the base requires an
    #: up-to-date branch and this one is not; `dirty` on a conflict.
    mergeable_state: str | None = None
    #: GraphQL's id for the pull request, which `enqueuePullRequest` takes.
    node_id: str | None = None
    #: Who merged it (GitHub's `merged_by.login`) and when (`merged_at`), as
    #: GitHub says: what a merge made outside the workflow is recorded with.
    merged_by: str | None = None
    merged_at: str | None = None
    #: The people on the pull request: its author and its assignees, each a
    #: login GitHub says is a `User` account (`_person_pusher`, archived issue 2505).
    people: tuple[str, ...] = ()
    #: The pull request's label names: `ready` boards the repository's merge
    #: train (`_board`).
    labels: tuple[str, ...] = ()
    #: Whether GitHub's native auto-merge is armed on it (REST `auto_merge`).
    auto_merge: bool = False


@dataclass(frozen=True)
class CheckFacts:
    """One check run, or one commit status read as a check run."""

    name: str
    status: str
    conclusion: str | None
    app_id: int | None = None
    #: GitHub's id for a check run, which grows with every run, a re-run
    #: included: what orders a check's runs (`latest_reading`). None for a
    #: commit status, of which GitHub serves only the newest per context.
    run_id: int | None = None
    #: The event that triggered the run's check suite (push, pull_request,
    #: ...), read from the suite's Actions run: what a check's runs are
    #: grouped by (`latest_per_event`). None for a commit status, another
    #: App's suite, or when it was not read. A push suite from a branch other
    #: than the pull request's head ref never reaches here (`checks_at`, archived issue 2365).
    event: str | None = None
    #: GitHub's id for the run's check suite: the group when no event is known.
    check_suite_id: int | None = None
    #: When GitHub says the run finished: with a conclusion, it finishes a
    #: run whatever `status` says (`check_run_finished`, CHECK-STUCK). None
    #: for a commit status, whose state alone says whether it finished.
    completed_at: str | None = None
    #: The conclusion of the Actions run whose suite made this check run, and
    #: whether a newer run of the same workflow and event, from the same
    #: branch, is at the head: what `cancelled_by_its_workflow` reads
    #: (archived issue 2582). None and False when the Actions runs were not read.
    workflow_conclusion: str | None = None
    workflow_superseded: bool = False
    #: That Actions run's id and its latest attempt's status (archived issue 3006): None
    #: when the Actions runs were not read.
    workflow_run_id: int | None = None
    workflow_status: str | None = None

    def as_run(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status, "conclusion": self.conclusion,
                "completed_at": self.completed_at, "run_id": self.run_id, "event": self.event,
                "check_suite_id": self.check_suite_id,
                "workflow_conclusion": self.workflow_conclusion,
                "workflow_superseded": self.workflow_superseded}


#: What an Actions run may conclude and not have FAILED (`unreported_failure`):
#: a run that passed produced every check it would, and a cancelled one waits
#: for its re-run (archived issue 1778).
RUN_NOT_FAILED = OTHER_TOLERATED | {CANCELLED_CONCLUSION}


def unreported_failure(checks: Iterable[CheckFacts]) -> list[CheckFacts] | None:
    """For a required check NO check run at the head reports: the failing jobs
    of the finished Actions runs that would have reported it, or None while
    it may still report (archived issue 2999).

    archived pull request 2959 at 5a5d673b7: both `application` runs concluded `failure` on a
    red shard and ended without a `ci-gate` check run, so the absent check
    read pending and this step parked 13 hours on CI_PENDING for a check no
    run would produce. Which workflow produces a check is read from the runs
    (`checks_at` stamps each check run with its Actions run, read whenever a
    check finished red): a run superseded by a newer run of its workflow,
    event and branch decides nothing; while any other run has no conclusion
    (queued, in progress, a re-run's attempt under way) the check may still
    come, None. Once every one has concluded, those that concluded other
    than `success`, `skipped`, `neutral` or `cancelled` would have produced
    it, and their finished jobs not green are what is red. None when no run
    failed, the Actions runs were not read, or a failed run left no failing
    job to name. swarm-api's `forgechecks.unreported_failure` is the same
    rule, held equal to it.
    """
    by_run: dict[int, list[CheckFacts]] = {}
    for check in checks:
        if check.workflow_run_id is not None:
            by_run.setdefault(check.workflow_run_id, []).append(check)
    failing: list[CheckFacts] = []
    for jobs in by_run.values():
        if any(job.workflow_superseded for job in jobs):
            continue
        conclusion = jobs[0].workflow_conclusion
        if not conclusion:
            return None
        if conclusion in RUN_NOT_FAILED:
            continue
        failing += [job for job in jobs
                    if check_run_finished(job.as_run()) and not cancelled_run(job.as_run())
                    and (job.conclusion or "") not in OTHER_TOLERATED]
    return failing or None


def unreported_label(context: str, jobs: list[CheckFacts]) -> str:
    """What a required check no run reported is failed as: the Actions runs
    that ended without it and their failing jobs (`unreported_failure`)."""
    runs = sorted({job.workflow_run_id for job in jobs if job.workflow_run_id is not None})
    names = sorted({job.name for job in jobs})
    return (f"{context} (not reported: Actions run {', '.join(str(r) for r in runs)} "
            f"concluded failure; failing jobs: {', '.join(names)})")


def workflow_run_states(checks: Iterable[CheckFacts]) -> dict[int, str | None] | None:
    """The status of each Actions run's latest attempt the checks at a head
    were read with, by run id (archived issue 3006); None when no check carries one: the
    Actions runs were not read (`checks_at` reads them for a red reading),
    or a credential without `actions: read` could not read them."""
    states = {check.workflow_run_id: check.workflow_status for check in checks
              if check.workflow_run_id is not None}
    return states or None


@dataclass(frozen=True)
class MergeAnswer:
    merged: bool
    status: int
    sha: str | None = None
    message: str = ""


@dataclass(frozen=True)
class ClosingIssue:
    number: int
    #: GitHub's GraphQL issue state: OPEN or CLOSED.
    state: str
    #: `owner/name` of the repository the issue is in.
    repository: str


@dataclass(frozen=True)
class ClosingReferences:
    """One page of a pull request's closing references, and how many it has."""

    issues: tuple[ClosingIssue, ...] = ()
    total: int = 0


@dataclass(frozen=True)
class CommitFacts:
    sha: str
    parents: tuple[str, ...]
    committer_email: str | None
    verified: bool
    #: The commit's tree, what a pure base merge's is compared by
    #: (`_merge_impurity`). None when GitHub did not say.
    tree: str | None = None
    #: The GitHub accounts GitHub links the committer and the author to
    #: (the response's top-level `committer`/`author`), each a login only
    #: when the account is a `User`: who a person's push was made by
    #: (`_person_pusher`). None when GitHub links none, or a bot.
    committer_login: str | None = None
    author_login: str | None = None
    #: The message's last line is the worker's (`WORKER_COMMIT_LINE`).
    by_worker: bool = False
    #: The task that line names, when it names one: the lane a worker
    #: commit came from (`_person_lane`).
    worker_task: str | None = None

    @property
    def by_github(self) -> bool:
        """Committed and signed by GitHub itself, as `update-branch` commits are."""
        return self.verified and (self.committer_email or "").lower() == GITHUB_COMMITTER_EMAIL


@dataclass(frozen=True)
class TreeFacts:
    """A recursive tree: every path that is not a directory, as (mode, object sha).

    `truncated` is GitHub saying it served only part of the tree, which then
    proves nothing about the rest."""

    entries: Mapping[str, tuple[str, str]]
    truncated: bool = False


@dataclass(frozen=True)
class UpdateAnswer:
    status: int
    message: str = ""


@dataclass(frozen=True)
class RequiredChecks:
    """What the base branch requires. `checks` empty means it requires none."""

    checks: tuple[forge_mod.RequiredCheck, ...] = ()
    protected: bool = False
    #: Which rule the checks were read by: one of the `CHECKS_*` sources.
    source: str = CHECKS_NONE_ALL_CHECKS


@dataclass(frozen=True)
class QueueFacts:
    """Where a pull request stands in its base's merge queue."""

    queued: bool
    entry: str | None = None
    position: int | None = None
    state: str | None = None
    enqueued_at: str | None = None
    #: The reason GitHub gave the last time it removed the pull request.
    removed_reason: str | None = None

    def record(self, head: str) -> dict[str, Any]:
        return {"entry": self.entry, "position": self.position, "state": self.state,
                "enqueued_at": self.enqueued_at, "head": head}


@dataclass(frozen=True)
class EnqueueAnswer:
    enqueued: bool
    status: int
    entry: QueueFacts | None = None
    message: str = ""


@dataclass(frozen=True)
class BranchFacts:
    """A branch as GitHub reads it: its head commit and whether it is protected."""

    sha: str | None
    protected: bool


@dataclass(frozen=True)
class ReadyRemoval:
    """Who last took `ready` off a pull request, as its issue timeline says
    (archived issue 3602): the actor's login, GitHub's `type` for it (`User`, `Bot`), and
    the body of that actor's latest comment on it, None when there is none."""

    actor: str
    actor_type: str
    said: str | None


class ForgeMerger(Protocol):
    """What the merge step asks of a forge. One implementation: `GitHubMerger`."""

    full_name: str

    def can_push(self) -> bool: ...

    def default_branch(self) -> str | None: ...

    def pull_request(self, number: int) -> PullRequestFacts: ...

    def required_checks(self, branch: str) -> RequiredChecks: ...

    def checks_at(self, sha: str, *, head_ref: str | None = None) -> list[CheckFacts]: ...

    def commit(self, sha: str) -> CommitFacts: ...

    def on_base(self, base: str, sha: str) -> bool: ...

    def merge_base(self, first: str, second: str) -> str | None: ...

    def tree(self, sha: str) -> TreeFacts: ...

    def update_branch(self, number: int, *, expected_head_sha: str) -> UpdateAnswer: ...

    def merge(self, number: int, *, sha: str, title: str, message: str) -> MergeAnswer: ...

    def enqueue(self, number: int, *, node_id: str, expected_head_sha: str) -> EnqueueAnswer: ...

    def queue_state(self, number: int) -> QueueFacts: ...

    def comment(self, number: int, body: str) -> bool: ...

    def closing_issues(self, number: int) -> ClosingReferences: ...

    def close_issue(self, number: int, *, comment: str) -> bool: ...

    def branch_facts(self, name: str) -> BranchFacts | None: ...

    def open_pulls_from(self, name: str) -> int: ...

    def delete_branch(self, name: str) -> bool: ...

    def repository_variable(self, name: str) -> str | None: ...

    def add_label(self, number: int, name: str) -> None: ...

    def remove_label(self, number: int, name: str) -> bool: ...

    def disable_auto_merge(self, node_id: str) -> None: ...

    def commented_with(self, number: int, marker: str) -> bool: ...

    def train_ejection(self, number: int) -> str | None: ...

    def ready_removal(self, number: int) -> ReadyRemoval | None: ...

    def train_skip(self, number: int, head: str) -> str | None: ...


class UnsupportedForge(ValueError):
    """The repository is on a host no `ForgeMerger` serves."""


def plan_lacks_feature(exc: BaseException) -> bool:
    """A 403 that is GitHub saying the repository's plan has no such feature
    (`_PLAN_LACKS_FEATURE`), with GitHub's documentation link if it gave one.
    Any other 403, and every other status, is not."""
    if getattr(exc, "status", None) != 403:
        return False
    if not _PLAN_LACKS_FEATURE.search(str(getattr(exc, "message", "") or "")):
        return False
    url = str(getattr(exc, "documentation_url", "") or "")
    return not url or _GITHUB_DOCS.search(url) is not None


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _user_login(account: Any) -> str | None:
    """A GitHub account's login when GitHub says it is a person's (`User`)."""
    account = _mapping(account)
    return _str(account.get("login")) if account.get("type") == "User" else None


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


#: A commit status's `state`, as a check run's (status, conclusion).
_STATUS_AS_RUN = {
    "success": ("completed", "success"),
    "pending": ("in_progress", None),
    "failure": ("completed", "failure"),
    "error": ("completed", "failure"),
}


class GitHubMerger:
    """`ForgeMerger` over GitHub's REST and GraphQL APIs on api.github.com.

    Every request goes through `forge.PinnedForgeClient`: one host, the token
    in the Authorization header only, no redirect followed, GETs retried on a
    transient failure and nothing else resent.
    """

    def __init__(self, client: forge_mod.PinnedForgeClient, *, owner: str, repo: str) -> None:
        self._client = client
        self.owner = owner
        self.repo = repo
        self.full_name = f"{owner}/{repo}"
        self._base = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
        self._repository: Mapping[str, Any] | None = None

    def __repr__(self) -> str:
        return f"GitHubMerger({self.full_name!r})"

    def _repository_doc(self) -> Mapping[str, Any]:
        if self._repository is None:
            self._repository = _mapping(self._client.get_ok(self._base))
        return self._repository

    def can_push(self) -> bool:
        return _mapping(self._repository_doc().get("permissions")).get("push") is True

    def default_branch(self) -> str | None:
        return _str(self._repository_doc().get("default_branch"))

    def pull_request(self, number: int) -> PullRequestFacts:
        data = _mapping(self._client.get_ok(f"{self._base}/pulls/{number}"))
        head = _mapping(data.get("head"))
        base = _mapping(data.get("base"))
        mergeable = data.get("mergeable")
        return PullRequestFacts(
            number=number,
            state=str(data.get("state") or ""),
            merged=data.get("merged") is True,
            draft=data.get("draft") is True,
            title=data.get("title") if isinstance(data.get("title"), str) else "",
            head_sha=_str(head.get("sha")),
            head_ref=_str(head.get("ref")),
            head_repo=_str(_mapping(head.get("repo")).get("full_name")),
            base_ref=_str(base.get("ref")),
            base_repo=_str(_mapping(base.get("repo")).get("full_name")),
            mergeable=mergeable if isinstance(mergeable, bool) else None,
            merge_commit_sha=_str(data.get("merge_commit_sha")),
            mergeable_state=_str(data.get("mergeable_state")),
            node_id=_str(data.get("node_id")),
            merged_by=_str(_mapping(data.get("merged_by")).get("login")),
            merged_at=_str(data.get("merged_at")),
            people=tuple(login for login in (
                _user_login(account) for account in
                [data.get("user"), *(data.get("assignees") or [])]) if login),
            labels=tuple(name for name in (
                _str(_mapping(label).get("name")) for label in (data.get("labels") or []))
                if name),
            auto_merge=isinstance(data.get("auto_merge"), Mapping),
        )

    def required_checks(self, branch: str) -> RequiredChecks:
        """Every required check on `branch`: its rulesets' and its classic protection's.

        `rules/branches/{branch}` gives the rulesets' rules; the branch's own
        read gives classic protection, which needs only read access to see
        (`protection.required_status_checks`). Both, because a repository may
        use either, and a required check read from one alone would be missed.

        A 404, or a 403 that is GitHub's plan answer (`plan_lacks_feature`: a
        private repository on a plan without rulesets), reads as "none"; any
        other answer raises. `source` records which rule the step then used.

        The plan answer is "none" only where the repository's document says
        `private: true`. On any other repository it cannot be the plan's
        truth -- a public repository has rulesets on every plan -- and
        reading it as "none" drops every required check, the train's
        `merge-train` with them: the step then merged directly into a base
        whose train was on, and GitHub refused it 403 (issue 16). There it
        raises `ForgeUnavailable`, which `_forge_outcome` reads as a
        transient outage before any merge call: retried, never a merge.
        """
        plan_limited = False
        try:
            rules = self._client.rules_for_branch(self.owner, self.repo, branch)
        except forge_mod.ForgeAnswered as exc:
            if plan_lacks_feature(exc):
                self._plan_answer_on_private()
                plan_limited = True
            elif getattr(exc, "status", None) != 404:
                raise
            rules = []
        found = {(c.context, c.app_id): c for c in forge_mod.required_status_checks(rules)}
        from_rulesets = bool(found)
        try:
            branch_doc = _mapping(
                self._client.get_ok(f"{self._base}/branches/{quote(branch, safe='')}")
            )
        except forge_mod.ForgeAnswered as exc:
            if not plan_lacks_feature(exc):
                raise
            self._plan_answer_on_private()
            plan_limited = True
            branch_doc = {}
        protection = _mapping(_mapping(branch_doc.get("protection")).get("required_status_checks"))
        for check in protection.get("checks") or []:
            check = _mapping(check)
            context = _str(check.get("context"))
            if context is not None:
                key = (context, _int(check.get("app_id")))
                found.setdefault(key, forge_mod.RequiredCheck(context, key[1]))
        for context in protection.get("contexts") or []:
            if isinstance(context, str) and context and not any(
                c == context for c, _ in found
            ):
                found[(context, None)] = forge_mod.RequiredCheck(context, None)
        protected = bool(rules) or branch_doc.get("protected") is True
        if from_rulesets:
            source = CHECKS_FROM_RULESETS
        elif found:
            source = CHECKS_FROM_CLASSIC
        elif plan_limited and not protected:
            source = CHECKS_NONE_PLAN_LIMITED
        else:
            source = CHECKS_NONE_ALL_CHECKS
        return RequiredChecks(checks=tuple(found.values()), protected=protected, source=source)

    def _plan_answer_on_private(self) -> None:
        """Raise `ForgeUnavailable` unless this repository is private, the one
        place GitHub's plan answer is the plan's truth (`required_checks`)."""
        if self._repository_doc().get("private") is not True:
            raise forge_mod.ForgeUnavailable(
                f"GitHub gave its plan answer (no rulesets or branch protection on this "
                f"plan) for {self.full_name}, a repository that is not private, so its "
                "rules are unread: an outage, not \"no rules\"")

    def checks_at(self, sha: str, *, head_ref: str | None = None) -> list[CheckFacts]:
        """Every check run, and every commit status, reported at `sha` for
        the pull request whose head branch is `head_ref`.

        A check run carries the event that triggered its check suite, read
        from the Actions runs at `sha` -- ONE more read, made only when some
        check has more than one run there, since only then does the event
        decide anything (`latest_per_event`), or when some run finished
        neither green nor tolerated, since that run may not be this pull
        request's. A head whose every check has one green run costs nothing.

        `commits/{sha}/check-runs` lists every check suite at the sha, from
        whichever branch pushed it, and swarm/ lanes branch from one another:
        at edb9c942 (archived pull request 2340) a sibling branch's red push ci-gate stood as
        the PR's push result while the PR branch's own push run was still
        running, and the step refused `checks_failed` (archived issue 2365). So with a
        `head_ref`, a run whose suite was triggered by a push to a KNOWN
        branch other than `head_ref` is dropped. pull_request suites (a
        fork's names the fork's branch), commit statuses, and suites whose
        branch is unknown (no `actions: read`, another App) are kept.
        """
        out: list[CheckFacts] = []
        for run in self._client.paginate(f"{self._base}/commits/{sha}/check-runs",
                                         key="check_runs"):
            run = _mapping(run)
            name = _str(run.get("name"))
            if name is None:
                continue
            out.append(CheckFacts(
                name=name,
                status=str(run.get("status") or ""),
                conclusion=_str(run.get("conclusion")),
                completed_at=_str(run.get("completed_at")),
                app_id=_int(_mapping(run.get("app")).get("id")),
                run_id=_int(run.get("id")),
                check_suite_id=_int(_mapping(run.get("check_suite")).get("id")),
            ))
        names = [check.name for check in out]
        red = any(check_run_finished(run) and (run.get("conclusion") or "") not in OTHER_TOLERATED
                  for run in (check.as_run() for check in out))
        if len(names) != len(set(names)) or red:
            suites = self._suite_events(sha)
            out = [replace(check, event=suite.event, workflow_conclusion=suite.conclusion,
                           workflow_superseded=suite.superseded, workflow_run_id=suite.run_id,
                           workflow_status=suite.status)
                   for check in out
                   for suite in (suites.get(check.check_suite_id, _NO_SUITE),)
                   if not _other_branch_push(suites.get(check.check_suite_id), head_ref)]
        combined = _mapping(self._client.get_ok(f"{self._base}/commits/{sha}/status"))
        for status in combined.get("statuses") or []:
            status = _mapping(status)
            name = _str(status.get("context"))
            if name is None:
                continue
            state, conclusion = _STATUS_AS_RUN.get(
                str(status.get("state") or ""), ("completed", "failure")
            )
            out.append(CheckFacts(name=name, status=state, conclusion=conclusion))
        return out

    def _suite_events(self, sha: str) -> dict[int | None, ActionsSuite]:
        """The Actions run of each check suite at `sha`, by suite id: its
        event and head branch, either None when GitHub did not say, its own
        conclusion, and whether it is superseded (`ActionsSuite`, archived issue 2582).

        A credential without `actions: read` (403), or a repository with
        Actions off (404), reads as no event and no branch: each check suite
        is then its own group, so a green suite still never outvotes a red
        one, and no suite is dropped as another branch's.
        """
        try:
            runs = self._client.paginate(f"{self._base}/actions/runs",
                                         query={"head_sha": sha}, key="workflow_runs")
        except forge_mod.ForgeAnswered as exc:
            if exc.status in (403, 404):
                return {}
            raise
        return actions_suites(runs)

    def commit(self, sha: str) -> CommitFacts:
        data = _mapping(self._client.get_ok(f"{self._base}/commits/{quote(sha, safe='')}"))
        detail = _mapping(data.get("commit"))
        parents = tuple(
            p for p in (_str(_mapping(parent).get("sha")) for parent in data.get("parents") or [])
            if p is not None
        )
        message = detail.get("message") if isinstance(detail.get("message"), str) else ""
        last = message.strip().splitlines()[-1] if message.strip() else ""
        return CommitFacts(
            sha=_str(data.get("sha")) or sha,
            parents=parents,
            committer_email=_str(_mapping(detail.get("committer")).get("email")),
            verified=_mapping(detail.get("verification")).get("verified") is True,
            tree=_str(_mapping(detail.get("tree")).get("sha")),
            committer_login=_user_login(data.get("committer")),
            author_login=_user_login(data.get("author")),
            by_worker=last.startswith(WORKER_COMMIT_LINE),
            worker_task=(_task_id(last[len(WORKER_COMMIT_LINE):].strip().rstrip("."))
                         if last.startswith(WORKER_COMMIT_LINE) else None),
        )

    def merge_base(self, first: str, second: str) -> str | None:
        """The commit `compare` says `first` and `second` both descend from."""
        data = _mapping(self._client.get_ok(
            f"{self._base}/compare/{quote(first, safe='')}...{quote(second, safe='')}"
        ))
        return _str(_mapping(data.get("merge_base_commit")).get("sha"))

    def tree(self, sha: str) -> TreeFacts:
        """The tree `sha`, recursively: blobs and submodules, never directories."""
        data = _mapping(self._client.get_ok(f"{self._base}/git/trees/{quote(sha, safe='')}",
                                            query={"recursive": "1"}))
        entries: dict[str, tuple[str, str]] = {}
        for raw in data.get("tree") or []:
            entry = _mapping(raw)
            path, kind = _str(entry.get("path")), _str(entry.get("type"))
            if path is None or kind == "tree":
                continue
            entries[path] = (_str(entry.get("mode")) or "", _str(entry.get("sha")) or "")
        return TreeFacts(entries=entries, truncated=data.get("truncated") is True)

    def on_base(self, base: str, sha: str) -> bool:
        """Whether `sha` is already on `base`: `compare` says the commit is
        behind the base, or is its tip."""
        data = _mapping(self._client.get_ok(
            f"{self._base}/compare/{quote(base, safe='')}...{quote(sha, safe='')}"
        ))
        return data.get("status") in ("behind", "identical")

    def update_branch(self, number: int, *, expected_head_sha: str) -> UpdateAnswer:
        """GitHub merges the base into the branch, if the head is still `expected_head_sha`."""
        answer = self._client.request(
            "PUT", f"{self._base}/pulls/{number}/update-branch",
            payload={"expected_head_sha": expected_head_sha},
        )
        return UpdateAnswer(status=answer.status, message=forge_mod._message_of(answer.data))

    def merge(self, number: int, *, sha: str, title: str, message: str) -> MergeAnswer:
        answer = self._client.request(
            "PUT", f"{self._base}/pulls/{number}/merge",
            payload={"merge_method": "squash", "sha": sha,
                     "commit_title": f"{title} (#{number})", "commit_message": message},
        )
        data = _mapping(answer.data)
        return MergeAnswer(
            merged=answer.status == 200 and data.get("merged") is True,
            status=answer.status,
            sha=_str(data.get("sha")),
            message=forge_mod._message_of(answer.data),
        )

    def enqueue(self, number: int, *, node_id: str, expected_head_sha: str) -> EnqueueAnswer:
        """Add the pull request to its base's merge queue, if its head is still
        `expected_head_sha`. GraphQL answers a refusal 200 with `errors`."""
        answer = self._client.request(
            "POST", "/graphql",
            payload={"query": _ENQUEUE_MUTATION,
                     "variables": {"pullRequestId": node_id,
                                   "expectedHeadOid": expected_head_sha}},
        )
        data = _mapping(answer.data)
        entry = _mapping(_mapping(_mapping(data.get("data")).get("enqueuePullRequest"))
                         .get("mergeQueueEntry"))
        if answer.status != 200 or data.get("errors") or not entry:
            return EnqueueAnswer(False, answer.status,
                                 message=_graphql_message(answer.data)
                                 or f"GitHub answered {answer.status} and enqueued nothing")
        return EnqueueAnswer(True, answer.status, _queue_entry(entry))

    def queue_state(self, number: int) -> QueueFacts:
        answer = self._client.request(
            "POST", "/graphql",
            payload={"query": _QUEUE_QUERY,
                     "variables": {"owner": self.owner, "name": self.repo, "number": number}},
        )
        data = _mapping(answer.data)
        pull = _mapping(_mapping(_mapping(data.get("data")).get("repository")).get("pullRequest"))
        if answer.status != 200 or data.get("errors") or not isinstance(
            pull.get("isInMergeQueue"), bool
        ):
            raise forge_mod.ForgeAnswered(answer.status, "/graphql",
                                          _graphql_message(answer.data)
                                          or "the merge queue could not be read")
        removals = _mapping(pull.get("timelineItems")).get("nodes") or []
        reason = _str(_mapping(removals[-1]).get("reason")) if removals else None
        if pull["isInMergeQueue"]:
            entry = _queue_entry(_mapping(pull.get("mergeQueueEntry")))
            return QueueFacts(True, entry.entry, entry.position, entry.state,
                              entry.enqueued_at, reason)
        return QueueFacts(False, removed_reason=reason)

    def comment(self, number: int, body: str) -> bool:
        answer = self._client.request(
            "POST", f"{self._base}/issues/{number}/comments", payload={"body": body}
        )
        return answer.status == 201

    def closing_issues(self, number: int) -> ClosingReferences:
        answer = self._client.request(
            "POST", "/graphql",
            payload={"query": _CLOSING_QUERY,
                     "variables": {"owner": self.owner, "name": self.repo, "number": number}},
        )
        data = _mapping(answer.data)
        if answer.status != 200 or data.get("errors"):
            raise forge_mod.ForgeAnswered(answer.status, "/graphql",
                                          forge_mod._message_of(answer.data)
                                          or "the closing references could not be read")
        pull = _mapping(_mapping(_mapping(data.get("data")).get("repository")).get("pullRequest"))
        references = _mapping(pull.get("closingIssuesReferences"))
        nodes = references.get("nodes") or []
        out: list[ClosingIssue] = []
        for node in nodes:
            node = _mapping(node)
            issue = _int(node.get("number"))
            repository = _str(_mapping(node.get("repository")).get("nameWithOwner"))
            if issue is None or issue <= 0 or repository is None:
                continue
            out.append(ClosingIssue(issue, str(node.get("state") or ""), repository))
        total = _int(references.get("totalCount"))
        return ClosingReferences(tuple(out), max(total or 0, len(nodes)))

    def close_issue(self, number: int, *, comment: str) -> bool:
        commented = self.comment(number, comment)
        answer = self._client.request(
            "PATCH", f"{self._base}/issues/{number}",
            payload={"state": "closed", "state_reason": "completed"},
        )
        return commented and answer.status == 200

    def branch_facts(self, name: str) -> BranchFacts | None:
        """The branch's head and protection; None when the branch is gone."""
        answer = self._client.get(f"{self._base}/branches/{quote(name, safe='')}")
        if answer.status == 404:
            return None
        if answer.status != 200:
            raise forge_mod.ForgeAnswered(answer.status, f"{self._base}/branches",
                                          forge_mod._message_of(answer.data))
        data = _mapping(answer.data)
        return BranchFacts(sha=_str(_mapping(data.get("commit")).get("sha")),
                           protected=data.get("protected") is True)

    def open_pulls_from(self, name: str) -> int:
        """How many open pull requests have `name`, in this repository, as their head."""
        pulls = self._client.get_ok(f"{self._base}/pulls",
                                    query={"state": "open", "head": f"{self.owner}:{name}"})
        return len(pulls) if isinstance(pulls, list) else 0

    def delete_branch(self, name: str) -> bool:
        """Delete the branch: True when this call deleted it, False when it was
        already gone (after GitHub's auto-delete of merged head branches a
        delete answers 404, or 422 "Reference does not exist"). Raises on any
        other answer."""
        path = f"{self._base}/git/refs/heads/{quote(name, safe='/')}"
        answer = self._client.request("DELETE", path)
        message = forge_mod._message_of(answer.data)
        if answer.status == 204:
            return True
        if answer.status == 404 or (answer.status == 422 and _REF_GONE.search(message)):
            return False
        raise forge_mod.ForgeAnswered(answer.status, f"{self._base}/git/refs/heads", message)

    def repository_variable(self, name: str) -> str | None:
        """An Actions repository variable's value (`vars.<name>`), None when it
        is not set (404). Any other answer raises: a 403 is a token without
        the *Variables: Read* permission, which `repository_train` reads."""
        path = f"{self._base}/actions/variables/{quote(name, safe='')}"
        answer = self._client.get(path)
        if answer.status == 404:
            return None
        if answer.status != 200:
            raise forge_mod.ForgeAnswered(answer.status, f"{self._base}/actions/variables",
                                          forge_mod._message_of(answer.data))
        value = _mapping(answer.data).get("value")
        return value if isinstance(value, str) else None

    def add_label(self, number: int, name: str) -> None:
        """Add one label to the pull request (its issue); raises unless GitHub took it."""
        path = f"{self._base}/issues/{number}/labels"
        answer = self._client.request("POST", path, payload={"labels": [name]})
        if answer.status != 200:
            raise forge_mod.ForgeAnswered(answer.status, path, forge_mod._message_of(answer.data))

    def remove_label(self, number: int, name: str) -> bool:
        """Take one label off the pull request: True when this call removed it,
        False when it was not on (404). Raises on any other answer."""
        path = f"{self._base}/issues/{number}/labels/{quote(name, safe='')}"
        answer = self._client.request("DELETE", path)
        if answer.status == 200:
            return True
        if answer.status == 404:
            return False
        raise forge_mod.ForgeAnswered(answer.status, f"{self._base}/issues/{number}/labels",
                                      forge_mod._message_of(answer.data))

    def disable_auto_merge(self, node_id: str) -> None:
        """Turn GitHub's native auto-merge off. GraphQL answers a refusal 200
        with `errors` (a token without the right: "Resource not accessible
        by integration"), which raises like any other."""
        answer = self._client.request(
            "POST", "/graphql",
            payload={"query": _DISABLE_AUTO_MERGE_MUTATION,
                     "variables": {"pullRequestId": node_id}},
        )
        data = _mapping(answer.data)
        if answer.status != 200 or data.get("errors"):
            raise forge_mod.ForgeAnswered(answer.status, "/graphql",
                                          _graphql_message(answer.data)
                                          or "auto-merge was not turned off")

    def commented_with(self, number: int, marker: str) -> bool:
        """Whether a comment on the pull request already begins with `marker`."""
        for comment in self._client.paginate(f"{self._base}/issues/{number}/comments"):
            body = _str(_mapping(comment).get("body"))
            if body is not None and body.startswith(marker):
                return True
        return False

    def train_ejection(self, number: int) -> str | None:
        """Why the pull request lost `ready`, as its comments say: the latest
        comment that is either the merge train's ejection
        (`REPOSITORY_TRAIN_EJECTED`, scripts/merge-train.sh `eject_pr`) or one
        an App wrote (auto-merge.yml's gate says why it removed `ready`), else
        None. The latest of the two, never an ejection ahead of a newer App
        comment: an earlier ejection must not turn the gate's later removal
        into the train's, which `_board` re-boards instead of refusing. The
        train's own "does not board" comment (`REPOSITORY_TRAIN_SKIP`), which
        the workflow's bot writes on a pull request still `ready`, is neither:
        it never says why `ready` was lost."""
        comments = self._client.paginate(f"{self._base}/issues/{number}/comments")
        latest = None
        for comment in comments:
            comment = _mapping(comment)
            body = _str(comment.get("body"))
            if body is None or body.startswith(REPOSITORY_TRAIN_SKIP):
                continue
            if (body.startswith(REPOSITORY_TRAIN_EJECTED)
                    or _mapping(comment.get("user")).get("type") == "Bot"):
                latest = body
        return latest

    def ready_removal(self, number: int) -> ReadyRemoval | None:
        """Who last took `ready` off the pull request: the issue timeline's
        latest `unlabeled` event for `REPOSITORY_TRAIN_LABEL`, its actor's
        login and type, and that actor's latest comment on it; None when the
        timeline holds no such event (archived issue 3602)."""
        latest: Mapping[str, Any] | None = None
        for event in self._client.paginate(f"{self._base}/issues/{number}/timeline"):
            event = _mapping(event)
            if (event.get("event") == "unlabeled"
                    and _mapping(event.get("label")).get("name") == REPOSITORY_TRAIN_LABEL):
                latest = _mapping(event.get("actor"))
        if latest is None:
            return None
        actor = _str(latest.get("login")) or ""
        said = None
        if actor:
            for comment in self._client.paginate(f"{self._base}/issues/{number}/comments"):
                comment = _mapping(comment)
                body = _str(comment.get("body"))
                if body is not None and _mapping(comment.get("user")).get("login") == actor:
                    said = body
        return ReadyRemoval(actor, _str(latest.get("type")) or "", said)

    def train_skip(self, number: int, head: str) -> str | None:
        """Why the merge train passes over the pull request at `head`, as the
        train's latest "does not board" comment at that head says
        (`REPOSITORY_TRAIN_SKIP`); None when it said nothing there."""
        return train_skip_reason(self._client.paginate(f"{self._base}/issues/{number}/comments"),
                                 head)


def train_skip_reason(comments: Iterable[Any], head: str) -> str | None:
    """The reason in the latest of `comments` that is the merge train's
    "does not board" comment at `head`, e.g. "`queue for auto-merge` failed";
    None when there is none. A comment at another head is not this head's."""
    marker = f"{REPOSITORY_TRAIN_SKIP} head={head} "
    why = None
    for comment in comments:
        lines = (_str(_mapping(comment).get("body")) or "").splitlines()
        if len(lines) < 2 or not lines[0].startswith(marker):
            continue
        said = lines[1].strip()
        if said.startswith(REPOSITORY_TRAIN_SKIP_HEADLINE) and said.endswith(".**"):
            why = said[len(REPOSITORY_TRAIN_SKIP_HEADLINE):-len(".**")].strip() or why
    return why


def _queue_entry(entry: Mapping[str, Any]) -> QueueFacts:
    return QueueFacts(True, _str(entry.get("id")), _int(entry.get("position")),
                      _str(entry.get("state")), _str(entry.get("enqueuedAt")))


def _graphql_message(data: Any) -> str:
    """GraphQL's first error message, or REST's `message`, at most 300 characters."""
    errors = data.get("errors") if isinstance(data, Mapping) else None
    if isinstance(errors, list):
        for error in errors:
            message = _str(_mapping(error).get("message"))
            if message:
                return message[:300]
    return forge_mod._message_of(data)


def merger_for(
    repository_url: str | None,
    *,
    token: str,
    transport: forge_mod.Transport | None = None,
    retry: forge_mod.RetryPolicy | None = None,
    read_again: Callable[[], str] | None = None,
) -> ForgeMerger:
    """The `ForgeMerger` for the workflow's repository, or `UnsupportedForge`.

    `read_again` reads the token afresh on the client's first 401
    (`token_reader`); without it a 401 is answered as it is.
    """
    ref = forge_mod.parse_repo(repository_url or "")
    if ref is None or ref.host not in MERGEABLE_HOSTS:
        raise UnsupportedForge(
            "the merge step merges on github.com only, and this workflow's repository "
            "is not there"
        )
    client = forge_mod.PinnedForgeClient(token=token, transport=transport, retry=retry,
                                         read_again=read_again)
    return GitHubMerger(client, owner=ref.owner, repo=ref.name)


def token_reader(ctx: ActionContext, *, call: str) -> Callable[[], str] | None:
    """The person's token read again, for the forge client's first 401 (archived issue 3223).

    swarm-api's forge refresh replaces a person's token every 15 minutes and
    GitHub ends the replaced one, so the token this step read can be refused
    mid-step. The value read again is registered for redaction before the
    client sees it; a read that raises leaves the 401 standing, which
    `_forge_outcome` refuses as `token_lacks_rights`.
    """
    read = ctx.read_git_token
    if read is None:
        return None

    def again() -> str:
        ctx.log.warning(
            "the forge refused the credential; reading its secret again and retrying once",
            call=call,
        )
        value = read()
        ctx.register_secret(value)
        return value

    return again


def mergeable_repository(repository_url: str | None) -> str | None:
    """`owner/repo` when the merge step can act on this repository, else None."""
    ref = forge_mod.parse_repo(repository_url or "")
    if ref is None or ref.host not in MERGEABLE_HOSTS:
        return None
    return ref.full_name


# ---------------------------------------------------------------------------
# What the signed spec names
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MergeTarget:
    #: The task that opened the pull request; None for a named one.
    pull_request: str | None
    #: The review whose verdict file this step staged, when there is one.
    review: str | None = None
    verdict_file: str | None = None
    #: The default branch the tenant registered the repository with, written
    #: by swarm-api at submission (lane MS1); None when it registered none.
    #: The `base_not_default` refusal reads it first, GitHub's own second.
    base: str | None = None
    #: A `merge_pr` pull request (archived issue 352): its number and the head to pin,
    #: both set, and `pull_request` None.
    number: int | None = None
    head_sha: str | None = None
    #: A merge-only continuation's (archived issue 900): the workflow the continued task
    #: `pull_request` belongs to, which swarm-api read from that task's record
    #: at submission and signed here. The opener's spec is verified against
    #: THIS workflow, not the merge's own; None for a merge inside the
    #: workflow that opened the pull request.
    pull_request_workflow: str | None = None
    #: How this step lands its pull request (TRAIN-WS): `direct`, the merge
    #: call below, or `train`, registered for the repository's merge train
    #: (`mergetrain`). Signed by swarm-api from the workspace's settings at
    #: submission; absent is direct.
    merge_mode: str = mergetrain.DIRECT
    #: A merge behind a fix loop (FL-WORKER, docs/design/fix-loop.md §4.6):
    #: the `fix-loop` step whose verified final review this step merges on,
    #: signed in place of `review` and `verdict_file`. None for any other.
    review_loop: str | None = None


class TargetInvalid(ValueError):
    pass


def parse_merge_target(dispatch: Mapping[str, Any]) -> MergeTarget:
    target = _parse_merge_target(dispatch)
    raw = dispatch.get(MERGE_TARGET_FIELD)
    mode = raw.get("merge_mode", mergetrain.DIRECT) if isinstance(raw, Mapping) else None
    if mode not in (mergetrain.DIRECT, mergetrain.TRAIN):
        raise TargetInvalid(f"{MERGE_TARGET_FIELD}.merge_mode is not direct or train")
    return replace(target, merge_mode=mode) if mode != target.merge_mode else target


def _parse_merge_target(dispatch: Mapping[str, Any]) -> MergeTarget:
    raw = dispatch.get(MERGE_TARGET_FIELD)
    if not isinstance(raw, Mapping):
        raise TargetInvalid(
            f"this step's signed dispatch block has no {MERGE_TARGET_FIELD} block naming the "
            "task that opened the pull request"
        )
    unknown = sorted(
        str(k) for k in raw
        if k not in ("pull_request", "review", "verdict_file", "base", "number", "head_sha",
                     "pull_request_workflow", "merge_mode", "review_loop")
    )
    if unknown:
        raise TargetInvalid(f"{MERGE_TARGET_FIELD} names {', '.join(unknown)}")
    base = raw.get("base")
    if "base" in raw and (not isinstance(base, str) or not base):
        raise TargetInvalid(f"{MERGE_TARGET_FIELD}.base is not a branch name")
    if "number" in raw or "head_sha" in raw:
        return _named_target(raw, base)
    pull_request = _task_id(raw.get("pull_request"))
    if pull_request is None:
        raise TargetInvalid(f"{MERGE_TARGET_FIELD}.pull_request is not a task id")
    review = raw.get("review")
    verdict_file = raw.get("verdict_file")
    if "pull_request_workflow" in raw:
        # A merge-only continuation's target (archived issue 900): the continued task and
        # its workflow, and no review -- `validation.merge_sources` gives a
        # continuation none. A workflow id has a task id's shape.
        workflow = _task_id(raw.get("pull_request_workflow"))
        if workflow is None:
            raise TargetInvalid(f"{MERGE_TARGET_FIELD}.pull_request_workflow is not a workflow id")
        if review is not None or verdict_file is not None or "review_loop" in raw:
            raise TargetInvalid(
                f"{MERGE_TARGET_FIELD} names another workflow's pull request and also a review"
            )
        return MergeTarget(pull_request, base=base, pull_request_workflow=workflow)
    if "review_loop" in raw:
        # FL-WORKER: the loop names the review, never the target beside it.
        loop = _task_id(raw.get("review_loop"))
        if loop is None:
            raise TargetInvalid(f"{MERGE_TARGET_FIELD}.review_loop is not a task id")
        if review is not None or verdict_file is not None:
            raise TargetInvalid(f"{MERGE_TARGET_FIELD} names a fix loop and also a review")
        return MergeTarget(pull_request, base=base, review_loop=loop)
    if review is None and verdict_file is None:
        return MergeTarget(pull_request, base=base)
    if _task_id(review) is None or not isinstance(verdict_file, str) or not verdict_file:
        raise TargetInvalid(
            f"{MERGE_TARGET_FIELD} names a review without its verdict file, or one without a review"
        )
    return MergeTarget(pull_request, review, verdict_file, base=base)


def _named_target(raw: Mapping[str, Any], base: Any) -> MergeTarget:
    """A `merge_pr` target: a number and a head sha, and nothing a task names."""
    beside = sorted(k for k in ("pull_request", "review", "verdict_file", "review_loop")
                    if k in raw)
    if beside:
        raise TargetInvalid(
            f"{MERGE_TARGET_FIELD} names a pull request by number and also {', '.join(beside)}"
        )
    number = _int(raw.get("number"))
    head = raw.get("head_sha")
    if number is None or number < 1:
        raise TargetInvalid(f"{MERGE_TARGET_FIELD}.number is not a pull request number")
    if not isinstance(head, str) or not _SHA.fullmatch(head):
        raise TargetInvalid(f"{MERGE_TARGET_FIELD}.head_sha is not a full commit sha")
    return MergeTarget(None, base=base, number=number, head_sha=head)


def _pushed_head(doc: Mapping[str, Any]) -> str | None:
    git = _mapping(_mapping(doc.get("result_summary")).get("git"))
    value = git.get("pushed_head")
    return value if isinstance(value, str) and _SHA.fullmatch(value) else None


def _branch_task(doc: Mapping[str, Any], task_id: str) -> str:
    """The task whose `swarm/<id>` branch the pull request is on.

    The opener's own, or -- for a continuation -- the task it continues,
    read from its SIGNED dispatch block, never from its recorded branch.
    """
    block = _mapping(_mapping(doc.get("metadata")).get("dispatch"))
    return _task_id(block.get("continues")) or task_id


# ---------------------------------------------------------------------------
# A merge behind a fix loop (FL-WORKER, docs/design/fix-loop.md §4.6)
# ---------------------------------------------------------------------------

#: The catalogue profile of a fix-loop step (FL-CONTRACT, the owner Q10).
FIX_LOOP_PROFILE = "fix-loop"
#: The loop's signed dispatch block, as FL-SUBMIT signs it
#: (`validation.FixLoopSpec.block`): `review` (and, under `integrate`, `fix`)
#: are STEP ids; `review_task_id` (and `fix_task_id`) are their TASK ids.
#: Only `review_task_id` names the declared review a round-0 merge rests on.
FIX_LOOP_DISPATCH_KEY = "fix_loop"
#: A round's signed dispatch record: `{loop_task, round, kind, head, ...}`,
#: `kind` "review" for a `re-review:<k>`, "fix" for a `review-fix:<k>`.
FIX_LOOP_ROUND_KEY = "fix_loop_round"
#: The loop's `result_summary` record (`final_review`, `rounds`, ...):
#: TENANT-WRITABLE, so every task it names is verified before it is read.
FIX_LOOP_SUMMARY_KEY = "fix_loop"
#: The refusals of a loop or a final review that does not hold.
LOOP_NOT_SUCCEEDED = "fix_loop_not_succeeded"
LOOP_NOT_A_FIX_LOOP = "fix_loop_not_a_fix_loop"
REVIEW_NOT_THE_LOOPS = "fix_loop_review_not_its_own"
LOOP_REVIEW_NOT_SUCCEEDED = "fix_loop_review_not_succeeded"
LOOP_REVIEW_HEAD_UNKNOWN = "fix_loop_review_head_unknown"


class _LoopRefused(Exception):
    """A loop's final review that this merge will not rest on; never retried."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class _LoopReview:
    #: The review the merge rests on: the final `re-review:<k>`, or for
    #: `rounds: 0` the loop's own declared review.
    task_id: str
    verdict: verdict_mod.Verdict
    #: The head that review judged, from its signed `repository_ref`; None
    #: for round 0, whose head is the opener's, the one its gate judged.
    head: str | None


def _loop_review(ctx: ActionContext, loop_id: str) -> _LoopReview:
    """The loop's verified final review and its verdict, or `_LoopRefused`.

    1. The loop: of this workflow, signed (`verify_upstream`), on the
       `fix-loop` profile, SUCCEEDED.
    2. Its `result_summary.fix_loop.final_review`, or for `rounds: 0` its
       signed `fix_loop.review_task_id` (`fix_loop.review` is the step id).
    3. That review: signed (a re-review is its own one-step workflow, so it
       is verified against the workflow its signature names), this tenant,
       SUCCEEDED, and either the loop's declared review or a round whose
       SIGNED `fix_loop_round` names this loop with `kind: "review"`. A
       forged `final_review` can name only a review this loop ran.
    4. A re-review's head is its signed `repository_ref`, a full sha, and
       the head its round record names, when it names one.

    The verdict is read through the tenant-checked artifact read
    (`inputs.artifact_reference`), bounded as a staged one is. Raises
    `UpstreamSpecUnverified` and `InputUnavailable` as the other reads here do.
    """
    loop = _mapping(ctx.fetch_upstream(loop_id))
    ctx.verify_upstream(loop_id, loop)
    profile = RUNNER_PROFILES.get(loop.get("runner_profile")) \
        if isinstance(loop.get("runner_profile"), str) else None
    if profile is None or profile.name != FIX_LOOP_PROFILE or not profile.control_plane:
        raise _LoopRefused(LOOP_NOT_A_FIX_LOOP,
                           f"task {loop_id}, which this step's target names as its fix loop, "
                           f"runs on {str(loop.get('runner_profile'))[:80]!r}, not "
                           f"{FIX_LOOP_PROFILE}")
    if loop.get("state") != TaskState.SUCCEEDED.value:
        raise _LoopRefused(LOOP_NOT_SUCCEEDED,
                           f"the fix loop {loop_id} is {str(loop.get('state'))[:40]!r}, not "
                           "SUCCEEDED: its rounds ended without a review saying MERGE")
    block = _mapping(_mapping(_mapping(loop.get("metadata")).get("dispatch"))
                     .get(FIX_LOOP_DISPATCH_KEY))
    declared = _task_id(block.get("review_task_id"))
    record = _mapping(_mapping(loop.get("result_summary")).get(FIX_LOOP_SUMMARY_KEY))
    final = record.get("final_review")
    rounds = record.get("rounds")
    if final is None and (rounds is None or rounds == []):
        final = declared
    task_id = _task_id(final)
    if task_id is None:
        raise _LoopRefused(REVIEW_NOT_THE_LOOPS,
                           f"the fix loop {loop_id} records no final review a merge can rest on")
    review = _mapping(ctx.fetch_upstream(task_id))
    head: str | None = None
    if task_id == declared:
        ctx.verify_upstream(task_id, review)
    else:
        workflow = review.get("workflow_id")
        ctx.verify_upstream(task_id, review,
                            of_workflow=workflow if isinstance(workflow, str) else "")
        own = _mapping(_mapping(_mapping(review.get("metadata")).get("dispatch"))
                       .get(FIX_LOOP_ROUND_KEY))
        if own.get("loop_task") != loop_id or own.get("kind") != "review":
            raise _LoopRefused(REVIEW_NOT_THE_LOOPS,
                               f"task {task_id}, the fix loop {loop_id}'s recorded final "
                               "review, is neither its declared review nor a re-review its "
                               "signed round record says this loop ran")
        ref = review.get("repository_ref")
        named = own.get("head")
        if not isinstance(ref, str) or not _SHA.fullmatch(ref) or (
                named is not None and named != ref):
            raise _LoopRefused(LOOP_REVIEW_HEAD_UNKNOWN,
                               f"the re-review {task_id} is not pinned to the full commit sha "
                               "its round record names, so the head it judged is unknown")
        head = ref
    if review.get("tenant_id") != ctx.tenant_id:
        raise _LoopRefused(REVIEW_NOT_THE_LOOPS,
                           f"task {task_id}, the fix loop's final review, is not this tenant's")
    if review.get("state") != TaskState.SUCCEEDED.value:
        raise _LoopRefused(LOOP_REVIEW_NOT_SUCCEEDED,
                           f"the fix loop's final review {task_id} is "
                           f"{str(review.get('state'))[:40]!r}, not SUCCEEDED")
    filename = owner_questions_mod.REVIEW_OUTPUT
    try:
        located = inputs_mod.artifact_reference(
            dict(review), tenant_id=ctx.tenant_id, upstream_task_id=task_id, filename=filename)
        if located.size_bytes > verdict_mod.MAX_VERDICT_BYTES:
            raise InputUnavailable(
                f"the verdict file {filename!r} of task {task_id} is {located.size_bytes} "
                f"bytes, over the {verdict_mod.MAX_VERDICT_BYTES}-byte bound")
        data = located.inline if located.inline is not None \
            else ctx.store.download_bytes(located.key)
        verdict = verdict_mod.read_verdict_bytes(data, task_id=task_id, filename=filename)
    except InputUnavailable as exc:
        raise _LoopRefused("verdict_unreadable", str(exc)) from None
    return _LoopReview(task_id, verdict, head)


# ---------------------------------------------------------------------------
# The action
# ---------------------------------------------------------------------------


@dataclass
class _Run:
    ctx: ActionContext
    summary: dict[str, Any] = field(default_factory=dict)
    #: The checks read at a head, as a CI park records them (`latest_reading`):
    #: (head, pending names, failed names). None until this attempt reads them.
    reading: tuple[str, list[str], list[str]] | None = None
    #: The opener's refused workflow publish (archived issue 2046): (opener task, the head
    #: it pinned, `_workflow_refusal`). None when it was not refused.
    refused_publish: tuple[str, str, dict[str, Any]] | None = None

    def refuse(self, code: str, message: str) -> ActionOutcome:
        return refusal(self.summary, EndCause.MERGE_REFUSED, code, message)

    def wait_for_owner(self, held: list[dict[str, Any]], *, unreadable: int,
                       acknowledges: dict[str, Any] | None = None) -> ActionOutcome:
        """The owner's questions are a hold no tick can clear: park for a person.

        `held` is each still-unanswered `needs_owner` question, or each
        unanswered blocking question a fix round asked (archived issue 2898), `unreadable`
        how many entries could not be read. The lifecycle writes the park in
        one fenced transaction (`handoff.park_human_required`), releases the
        lease and exits 75.

        `acknowledges` (with `unreadable`) is what a member's ready on this
        park acknowledges (`_unreadable_hold`): swarm-api records it on the
        task when the ready returns it to READY, and the next attempt goes on
        past these unreadable entries while the verdict and head are the same.
        """
        named = [f"step {q.get('step_id') or q.get('task_id')} question {q.get('question_index')}"
                 for q in held]
        if unreadable:
            named.append(f"{unreadable} needs_owner entr{'y' if unreadable == 1 else 'ies'} "
                         "the merge cannot read (a member's ready lets the merge go on past "
                         f"{'it' if unreadable == 1 else 'them'})")
        message = ("the review, or a blocking question of a fix round, says these owner "
                   "questions hold the merge, and they are unanswered: " + "; ".join(named))
        wait: dict[str, Any] = {"code": OWNER_QUESTIONS_OPEN, "questions": held,
                                "unreadable": unreadable}
        if unreadable and acknowledges is not None:
            wait["acknowledges"] = acknowledges
        # archived issue 3086: each earlier step's questions.json the worker did not take,
        # with its place, so an unreadable count is never all the park says.
        rejected = _rejected_files(self.ctx)
        if rejected:
            wait["rejected_files"] = rejected
            message += "; " + "; ".join(
                owner_questions_mod.rejected_line(entry) for entry in rejected)
        self.summary["wait"] = {"code": OWNER_QUESTIONS_OPEN, "message": message}
        return _outcome(
            TaskState.PARKED, None, self.summary, f"{OWNER_QUESTIONS_OPEN}: {message}",
            exit_code=ExitCode.PARKED, owner_wait=wait,
        )

    def hand_to_person(self, evidence: dict[str, Any]) -> ActionOutcome:
        """A CI wait no re-check will end: park HUMAN_REQUIRED with its evidence.

        The owner-question hold's park (`lifecycle._park_for_owner_questions`,
        `handoff.park_human_required`) under its own `park_phase`,
        CI_WAIT_STUCK: one fenced transaction, no lease, so the step reaches
        Needs you and `/sc check`'s owner list instead of re-checking. A
        person's "I'm ready" returns it, and restarts the wait's clock
        (`control.ci_wait_span`).
        """
        return self.park_for_person(evidence, ci_stuck_line(evidence))

    def park_for_person(self, evidence: dict[str, Any], message: str) -> ActionOutcome:
        """`hand_to_person`'s park with the caller's own `message` as its line:
        a train wait the step cannot go on with (issue 381), whose evidence
        names its own `why` (`OWN_FIX_READY_LOST`)."""
        self.summary["wait"] = {"code": CI_WAIT_STUCK, "message": message}
        return _outcome(
            TaskState.PARKED, None, self.summary, f"{CI_WAIT_STUCK}: {message}",
            exit_code=ExitCode.PARKED,
            owner_wait={"park_phase": CI_WAIT_STUCK, **evidence, "line": message},
        )

    def wait(self, code: str, message: str, *, head: str, pull_request: int,
             pending: list[str], failed: list[str] | None = None) -> ActionOutcome:
        """A fact that may change by itself: park CI_PENDING, holding nothing.

        Not a retry: the lifecycle writes the park, the refund and the
        fallback instant in one fenced transaction
        (`control.ControlPlane.park_ci_pending`), releases the lease and exits
        75. `head` is the head the checks were read at, which swarm-api's wake
        tick reads them at again.

        WHAT IS RECORDED (WAIT-RECORD, part of archived issue 1782). When this attempt read
        the checks at `head`, the park also records `failed`, the checks whose
        latest run failed, and -- where the caller names no pending check, as
        a red reading's waits do -- the reading's pending ones, so a park on a
        red check still says what else is running. A wait made before any
        check was read at `head` records no `failed` at all: not read is not
        none failed. A caller that names `failed` (a train ejection's failing
        jobs, archived issue 3313) records those instead of the reading's.
        """
        self.summary["wait"] = {"code": code, "message": message}
        ci_wait: dict[str, Any] = {"code": code, "head": head, "pull_request": pull_request,
                                   "pending": sorted(pending)}
        if self.reading is not None and self.reading[0] == head:
            _, read_pending, read_failed = self.reading
            ci_wait["pending"] = sorted(pending) or list(read_pending)
            ci_wait["failed"] = list(read_failed)
        if failed is not None:
            ci_wait["failed"] = list(failed)
        return _outcome(
            TaskState.PARKED, None, self.summary, f"{code}: {message}",
            exit_code=ExitCode.PARKED,
            ci_wait=ci_wait,
        )


def run_merge(ctx: ActionContext) -> ActionOutcome:
    """Merge the workflow's pull request, or refuse with the first failed check."""
    run = _Run(ctx, {"action": "merge", "merged_by_this_task": False})
    summary = run.summary

    # ---- §2.2 1 and 4: no credential in a process that is dumpable, or
    # beside a process that survived the reap.
    if ctx.unprotected:
        return run.refuse("worker_unprotected", ctx.unprotected)
    survivors = ctx.reap()
    if survivors:
        return run.refuse("processes_alive", f"{len(survivors)} process(es) survived the reap")

    # ---- §2.2 5: every claim that needs no credential.
    try:
        target = parse_merge_target(ctx.dispatch)
    except TargetInvalid as exc:
        return run.refuse("merge_target_invalid", str(exc))
    if target.pull_request is None:
        return _merge_named(run, target)
    summary["pull_request_task"] = target.pull_request
    if target.review is not None:
        summary["review_task"] = target.review

    looped: _LoopReview | None = None
    try:
        opener = ctx.fetch_upstream(target.pull_request)
        _verify_opener(ctx, target, opener)
        if target.review_loop is not None:
            summary["review_loop"] = target.review_loop
            looped = _loop_review(ctx, target.review_loop)
            target = replace(target, review=looped.task_id,
                             verdict_file=owner_questions_mod.REVIEW_OUTPUT)
            summary["review_task"] = looped.task_id
            if looped.head is not None:
                summary["reviewed_head"] = looped.head
        elif target.review is not None:
            ctx.verify_upstream(target.review, ctx.fetch_upstream(target.review))
    except _LoopRefused as exc:
        return run.refuse(exc.code, str(exc))
    except UpstreamSpecUnverified as exc:
        return refusal(summary, EndCause.MERGE_REFUSED, "spec_unverified", str(exc),
                       spec_check=exc.spec_check())
    except InputUnavailable as exc:
        summary["refusal"] = {"code": "upstream_unreadable", "message": str(exc)}
        return _outcome(TaskState.FAILED, EndCause.INPUTS_UNAVAILABLE, summary, str(exc))

    if target.review is not None:
        if looped is not None:
            verdict = looped.verdict
        else:
            staged = ctx.staged.get(target.verdict_file or "")
            if staged is None:
                return run.refuse("verdict_unreadable",
                                  f"the review's {target.verdict_file} was not staged")
            try:
                verdict = verdict_mod.read_verdict(
                    staged, task_id=target.review, filename=target.verdict_file or ""
                )
            except InputUnavailable as exc:
                return run.refuse("verdict_unreadable", str(exc))
        summary["verdict"] = verdict.verdict
        # archived issue 4101: the review approved the change (MERGE), or the size gate
        # skipped it and this step's rule lets a skipped review merge.
        approved = verdict.verdict == "MERGE" or (
            verdict.skipped is not None and SKIPPED_REVIEW_MERGES)
        if verdict.skipped is not None:
            summary[SKIPPED_REVIEW_KEY] = verdict.skipped
        found = f" ({len(verdict.findings)} finding(s))" if verdict.findings else ""
        # archived issue 2764: a NOT_YET that names owner questions is held and pick-fixed
        # like a MERGE verdict below, and refused only after. archived issue 3149: one that
        # names none is never held for the owner, but an answered pick its
        # branch did not build still gets its pick-fix round first: a review
        # that put "the owner's pick is not built" in `findings` rather than
        # `needs_owner` (wf_f0044e94) refused the lane the round would mend.
        owner_less_not_yet = not approved and not (
            verdict.needs_owner or verdict.needs_owner_unreadable)
        not_merge = f"the review's verdict is {verdict.verdict}, not MERGE{found}"
        # archived issue 2441: a hold woken because its pull request was merged or closed
        # outside the workflow ends here, before any question is read again:
        # a merged pull request needs no answers.
        ended = _ended_outside(run, target, opener)
        if ended is not None:
            return ended
        # archived issue 2070: the owner questions the review said hold the merge, each
        # answer re-read; then the ones it said need not, listed if open.
        held = _unanswered(ctx, verdict.needs_owner)
        # 2 November 2026: an advisory question -- not blocking, with a
        # recommended option the branch built, about nothing sensitive
        # (`owner_questions.hold_reason`) -- no longer holds the merge. It
        # is merged past, recorded, and stays open for the owner.
        held, past = _advisory_split(ctx, held)
        # 10 November 2026: unreadable entries a member said ready on, for
        # this verdict at this head, hold no more; readable ones still do.
        unreadable, basis = _unreadable_hold(run, OWNER_READY_REVIEW, target.review,
                                             verdict, target, opener)
        if held or unreadable:
            return run.wait_for_owner(held, unreadable=unreadable, acknowledges=basis)
        if past:
            summary[ADVISORY_MERGED_PAST_KEY] = past
        # ANSWER-CONTENT-CHECK: answered is not enough; the pick must be
        # the option the asking branch built -- for every answered question
        # that names `built`, held or not (PICK-FIX-ROUND). One it did not
        # build is a pick-fix round's to build, bounded. archived issue 2898: the merge's
        # own fix rounds (`ci-fix:<n>`, `conflict-fix:<n>`, `pick-fix:<n>`)
        # ran after the review, so their questions are read here, and a
        # blocking one still unanswered holds the merge as `needs_owner` does.
        try:
            asked_by_rounds = _round_questions(ctx, target, opener)
            # A merged-past question is unanswered: no pick to check yet.
            merged_past = {(q["task_id"], q["question_index"]) for q in past}
            unbuilt = _unbuilt_picks(ctx, target, tuple(
                ref for ref in verdict.needs_owner
                if (ref.task_id, ref.question_index) not in merged_past), asked_by_rounds)
        except InputUnavailable as exc:
            if owner_less_not_yet:
                # Refused as before archived issue 3149: no pick could be checked.
                return _refuse_not_yet(run, opener, verdict, target.review,
                                       f"{not_merge}; {exc}")
            summary["refusal"] = {"code": OWNER_QUESTIONS_UNREADABLE, "message": str(exc)}
            return _outcome(TaskState.FAILED, EndCause.INPUTS_UNAVAILABLE, summary, str(exc))
        if owner_less_not_yet and not unbuilt:
            # Nothing for a pick-fix round to build: the findings are a fix
            # step's, and the refusal is word for word the one before archived issue 3149.
            return _refuse_not_yet(run, opener, verdict, target.review, not_merge)
        held = [_held_row(row) for row in asked_by_rounds
                if row.get("blocking") is True and row.get("answer") is None
                and not owner_less_not_yet]
        if held:
            return run.wait_for_owner(held, unreadable=0)
        if unbuilt:
            fixing = _pick_fix(run, target, opener, unbuilt)
            if fixing is not None:
                return fixing
        # archived issue 2764, archived issue 3149: the owner's answers are in and their picks built, but
        # a NOT_YET verdict's findings still stand: never merged without a
        # review of the head.
        if not approved:
            return _refuse_not_yet(
                run, opener, verdict, target.review,
                f"{not_merge}; its owner questions are answered and their picks "
                "built, so a re-review must judge the head",
            )
        still_open = _unanswered(ctx, verdict.open_questions, asked_text=True)
        if still_open:
            summary["open_questions"] = still_open

    # The optional security review (docs/design/security-review-step.md): a
    # merge that staged its verdict requires it beside the review's.
    held_by_security = _security_hold(ctx, run, target, opener, summary)
    if held_by_security is not None:
        return held_by_security

    number = pull_request_number(opener)
    if number is None:
        return run.refuse("pull_request_unknown",
                          f"task {target.pull_request} recorded no pull request")
    pinned = _pushed_head(opener)
    if pinned is None:
        return run.refuse("head_unknown",
                          f"task {target.pull_request} recorded no pushed head to pin")
    if looped is not None and looped.head is not None:
        # FL-WORKER §4.6 4: the head the loop's final re-review judged, from
        # its signed `repository_ref`, is the one merged -- the live head is
        # accepted against it exactly as against the opener's below. Round 0
        # (no re-review) keeps the opener's, the head its gate judged.
        pinned = looped.head
    summary["pull_request"] = number
    summary["pinned"] = pinned
    refused = _workflow_refusal(opener)
    if refused is not None:
        run.refused_publish = (target.pull_request, pinned, refused)
    # The step's own record of its CI-fix rounds, and the heads they pushed:
    # task-store reads that need no credential, so before the token.
    unread: list[str] = []
    own = _own_doc(ctx, unread)
    fix_heads = _distinct(_fix_round_heads(ctx, own, opener, target.pull_request, unread)
                          + _ci_fixer_heads(ctx, opener, target.pull_request, number)
                          + _recorded_fix_heads(ctx, opener, target.pull_request, number,
                                                unread))
    if unread:
        summary[FIX_RECORDS_UNREAD_KEY] = unread[:FIX_RECORDS_UNREAD_MAX]
    return _merge_with_token(
        run, number=number, pinned=pinned,
        branch=f"{ctx.branch_prefix}{_branch_task(opener, target.pull_request)}",
        own=own, fix_heads=fix_heads,
    )


def _refuse_not_yet(run: _Run, opener: Mapping[str, Any], verdict: verdict_mod.Verdict,
                    review: str | None, message: str) -> ActionOutcome:
    """Refuse `verdict_not_merge`, after holding the pull request against
    `ready` (`_hold_not_yet`). Nothing the hold does, or fails to do, changes
    the refusal: a forge or credential failure is logged and the step still
    ends `verdict_not_merge` with `message`. Only a stale fence (FencedError)
    goes past it, because a stale worker must not touch anything."""
    ctx = run.ctx
    try:
        _hold_not_yet(run, opener, verdict, review)
    except FencedError:
        raise
    except Exception as exc:  # noqa: BLE001 - the refusal stands whatever failed
        ctx.log.warning("the NOT_YET pull request was not held against `ready`",
                        error=type(exc).__name__,
                        reason=ctx.scrub(str(exc))[:300])
    return run.refuse("verdict_not_merge", message)


def _hold_not_yet(run: _Run, opener: Mapping[str, Any], verdict: verdict_mod.Verdict,
                  review: str | None) -> None:
    """Label the refused pull request `review-not-yet`, take `ready` off,
    turn native auto-merge off and comment the findings once.

    The token is the step's own forge token, read and handled as
    `_merge_with_token` reads it, for the same client and the same scope:
    nothing new is asked of it. Each action is tried on its own, so one that
    fails -- a token that may not turn auto-merge off, say -- is logged and the
    rest still run; the gate's refusal of `review-not-yet` holds regardless.
    What was done is recorded under the summary's `review_not_yet`.
    """
    ctx, summary = run.ctx, run.summary
    number = pull_request_number(opener)
    if number is None:
        ctx.log.warning("the NOT_YET pull request is unknown: not labelled",
                        label=REVIEW_NOT_YET_LABEL)
        return
    if mergeable_repository(ctx.repository_url) is None or ctx.read_git_token is None:
        ctx.log.warning("no forge to label the NOT_YET pull request on",
                        pull_request=number, label=REVIEW_NOT_YET_LABEL)
        return
    token = ctx.read_git_token()
    ctx.register_secret(token)
    try:
        merger = merger_for(ctx.repository_url, token=token, transport=ctx.transport,
                            retry=forge_retry(ctx),
                            read_again=token_reader(ctx, call="review_not_yet"))
    finally:
        del token
    if ctx.recheck():
        return
    done: dict[str, Any] = {"pull_request": number}
    summary["review_not_yet"] = done

    def attempt(key: str, action: Callable[[], Any]) -> None:
        try:
            done[key] = action()
        except FencedError:
            raise
        except Exception as exc:  # noqa: BLE001 - logged; the next action still runs
            done[key] = False
            ctx.log.warning(f"the NOT_YET hold could not {key.replace('_', ' ')}",
                            pull_request=number, error=type(exc).__name__,
                            reason=ctx.scrub(str(exc))[:300])

    def label() -> bool:
        merger.add_label(number, REVIEW_NOT_YET_LABEL)
        return True

    attempt("label", label)
    pr: PullRequestFacts | None = None

    def read() -> bool:
        nonlocal pr
        pr = merger.pull_request(number)
        return True

    attempt("read", read)

    def auto_merge_off() -> bool:
        if pr is None or not pr.auto_merge:
            return False
        if not pr.node_id:
            raise forge_mod.ForgeError("the pull request's node id was not read")
        merger.disable_auto_merge(pr.node_id)
        return True

    def ready_off() -> bool:
        if pr is not None and REPOSITORY_TRAIN_LABEL not in pr.labels:
            return False
        return merger.remove_label(number, REPOSITORY_TRAIN_LABEL)

    attempt("disable_auto_merge", auto_merge_off)
    attempt("remove_ready", ready_off)
    marker = f"{REVIEW_NOT_YET_MARKER}{review or 'unknown'} -->"

    def comment() -> bool:
        if merger.commented_with(number, marker):
            return False
        return merger.comment(number, review_not_yet_comment(verdict, marker=marker,
                                                             scrub=ctx.scrub))

    attempt("comment", comment)
    ctx.log.info("the NOT_YET pull request is held against `ready`", **done)


def review_not_yet_comment(verdict: verdict_mod.Verdict, *, marker: str,
                           scrub: Callable[[str], str]) -> str:
    """The one comment a `verdict_not_merge` refusal posts: the review's
    findings, each its summary and, where the review said, its file and line,
    bounded and passed through the worker's redaction. The findings are an
    agent's text, UNTRUSTED: they go inside one fenced block with every run of
    three backticks broken (`verdict.pull_request_lines`), so none renders as
    a link, an image or an @-mention."""
    where = {loc.finding: loc for loc in verdict.locations}
    head = [
        marker,
        f"**Not merged: the review said {verdict.verdict}.** This pull request is "
        f"labelled `{REVIEW_NOT_YET_LABEL}`, and `{REPOSITORY_TRAIN_LABEL}` cannot merge it "
        "while that label is on.",
        "",
    ]
    tail = [
        "",
        "A later review must say MERGE before this pull request can merge: the merge "
        f"step that reads that MERGE removes `{REVIEW_NOT_YET_LABEL}`. A CI fix does not "
        "clear it, and neither does a green CI run.",
        "(apps/agent-worker/agent_worker/merge.py)",
    ]
    # Room for the findings: the bound less the rest, and the fence and the
    # "more" line, so the comment never needs cutting mid-block.
    room = REVIEW_NOT_YET_COMMENT_CHARS - len("\n".join(head + tail)) - 200
    listed: list[str] = []
    for index, finding in enumerate(verdict.findings[:REVIEW_NOT_YET_FINDINGS_SHOWN]):
        text = _one_line(scrub(str(finding)), REVIEW_NOT_YET_FINDING_CHARS)
        loc = where.get(index)
        if loc is not None:
            place = _one_line(scrub(loc.file), 200)
            if loc.line is not None:
                place = f"{place}:{loc.line}"
            text = f"{text} ({place})"
        line = f"- {text.replace('```', 'ʼʼʼ')}"
        if len(line) + 1 > room:
            break
        room -= len(line) + 1
        listed.append(line)
    body = list(head)
    if listed:
        body += ["The review's findings:", "", "```text", *listed, "```"]
    elif not verdict.findings:
        body.append("The review listed no findings.")
    more = len(verdict.findings) - len(listed) + verdict.findings_dropped
    if more > 0:
        body.append(f"{more} more finding(s) are in the review's verdict and not shown here.")
    return scrub("\n".join(body + tail))


def _clear_not_yet(run: _Run, merger: ForgeMerger, number: int) -> None:
    """A MERGE verdict clears an earlier review's `review-not-yet`, before
    anything merges or boards: the gate refuses `ready` while it is on. A
    failure is logged, and the merge goes on; the gate still refuses the
    `ready` path until the label is gone."""
    ctx = run.ctx
    try:
        removed = merger.remove_label(number, REVIEW_NOT_YET_LABEL)
    except FencedError:
        raise
    except Exception as exc:  # noqa: BLE001 - the MERGE verdict stands
        ctx.log.warning(f"`{REVIEW_NOT_YET_LABEL}` could not be removed",
                        pull_request=number, error=type(exc).__name__,
                        reason=ctx.scrub(str(exc))[:300])
        run.summary["review_not_yet_cleared"] = False
        return
    run.summary["review_not_yet_cleared"] = removed


#: The merge refusals the security review's verdict adds.
SECURITY_VERDICT_UNREADABLE = "security_verdict_unreadable"
SECURITY_VERDICT_NOT_MERGE = "security_verdict_not_merge"
SECURITY_FIX_REQUESTED = "security_fix_requested"


def _security_hold(ctx: ActionContext, run: _Run, target: MergeTarget,
                   opener: Mapping[str, Any], summary: dict[str, Any]) -> ActionOutcome | None:
    """The security review's say in the merge, or None to go on (owner, 4 November 2026).

    Only when this step staged `security_review.VERDICT_FILE`: its signed
    `input_from` named the security review, so the workflow has one. A merge
    that staged none reads exactly as it did before.

    MERGE goes on: no confirmed critical or high finding (confirmed medium,
    low and informational ones are reported, `needs_validation` never
    blocks). NOT_YET names an owner question per blocking finding in
    `needs_owner`: held for a person on the same park as the review's
    (`wait_for_owner`) until each is answered, re-read from the security
    review's own task. Then every answer must accept the risk or mark a false
    positive; any other answer -- "Fix it now", or free text naming no option
    -- refuses `security_fix_requested`, so the finding is fixed and reviewed
    before anything merges. Entries it cannot read park too; once a member's
    ready acknowledges them (`_unreadable_hold`) the merge refuses
    `security_verdict_not_merge`, since no unreadable entry accepts a risk. A NOT_YET naming no question, or a verdict that
    does not read, refuses: an unreadable security review is not a pass.
    """
    staged = ctx.staged.get(security_review_mod.VERDICT_FILE)
    if staged is None:
        return None
    try:
        verdict = verdict_mod.read_verdict(
            staged, task_id="the security review", filename=security_review_mod.VERDICT_FILE)
    except InputUnavailable as exc:
        return run.refuse(SECURITY_VERDICT_UNREADABLE, str(exc))
    record: dict[str, Any] = {"verdict": verdict.verdict}
    summary[security_review_mod.SUMMARY_KEY] = record
    if verdict.verdict == "MERGE":
        return None
    found = f" ({len(verdict.findings)} blocking finding(s))" if verdict.findings else ""
    if not (verdict.needs_owner or verdict.needs_owner_unreadable):
        return run.refuse(
            SECURITY_VERDICT_NOT_MERGE,
            f"the security review's verdict is {verdict.verdict}{found} and names no owner "
            "question to answer",
        )
    if target.review is None:
        # The review's own path already asked; this merge has no review.
        ended = _ended_outside(run, target, opener)
        if ended is not None:
            return ended
    held = _unanswered(ctx, verdict.needs_owner)
    unreadable, basis = _unreadable_hold(run, OWNER_READY_SECURITY, None, verdict, target, opener)
    if held or unreadable:
        return run.wait_for_owner(held, unreadable=unreadable, acknowledges=basis)
    if verdict.needs_owner_unreadable:
        # A ready acknowledged entries no one can read: none of them is an
        # answer that accepts a risk or marks a false positive, so the gate
        # stays closed -- refused, not parked for ever and not merged.
        return run.refuse(
            SECURITY_VERDICT_NOT_MERGE,
            f"the security review's verdict is {verdict.verdict}{found} and "
            f"{verdict.needs_owner_unreadable} of its needs_owner entries cannot be read, so no "
            "answer accepts the risk or marks a false positive for them: re-run the security "
            "review",
        )
    answers = _security_answers(ctx, verdict.needs_owner)
    record["answers"] = answers
    fix = [row for row in answers
           if security_review_mod.disposition(row.get("answer")) != "merge"]
    if fix:
        named = "; ".join(f"question {row['question_index']}: {row['question']}" for row in fix)
        return run.refuse(
            SECURITY_FIX_REQUESTED,
            f"the security review's verdict is NOT_YET{found}, and the owner did not accept "
            f"the risk or mark a false positive for {named}",
        )
    return None


def _security_answers(ctx: ActionContext, refs: tuple[verdict_mod.OwnerQuestionRef, ...]
                      ) -> list[dict[str, Any]]:
    """Each `needs_owner` question with the owner's answer, read again from its task.

    Fail closed, as `_unanswered` does: a task that cannot be read, or is not
    a step of this workflow, gives the question no answer, which is not one
    that lets the merge go on.
    """
    rows: list[dict[str, Any]] = []
    asked: dict[str, dict[int, Mapping[str, Any]]] = {}
    for ref in refs:
        try:
            doc = _mapping(ctx.fetch_upstream(ref.task_id))
        except InputUnavailable:
            doc = {}
        answer: dict[str, Any] | None = None
        if ctx.workflow_id is not None and doc.get("workflow_id") == ctx.workflow_id:
            # Only an answer to the question asked at that index now (archived issue 3349).
            entry = _answer_of(ctx, ref.task_id, doc, ref.question_index, asked)
            if entry is not None:
                answer = {"choice": entry.get("choice"), "text": entry.get("text")}
        rows.append({"task_id": ref.task_id, "step_id": ref.step_id,
                     "question_index": ref.question_index, "question": ref.question,
                     "answer": answer})
    return rows


def _ended_outside(run: _Run, target: MergeTarget,
                   opener: Mapping[str, Any]) -> ActionOutcome | None:
    """The end of a hold whose pull request was merged or closed outside the workflow.

    MERGE-OUTSIDE-ENDS (part of archived issue 2441): JOIN-UI-ADMIN's merge step stayed
    PARKED on an owner question after its PR 2387 was merged by hand, and
    nothing would ever have ended it. swarm-api's wake tick reads a held
    step's pull request and marks the hold `pull_request_merged` or
    `pull_request_closed` (`swarm_api.mergewake`); the scheduler returns it
    to READY on that mark. Only then -- the mark is on a tenant-writable
    document, so it is a reason to look, never a fact -- this reads the pull
    request again with the tenant's token:

      * merged, by anyone: SUCCEEDED, naming the merge commit, who merged it
        and when. Nothing is merged and no question is asked again;
      * closed unmerged: CANCELLED, saying so;
      * open (a forged or stale mark), not this workflow's pull request, or
        unreadable: None, and the hold parks again exactly as before.

    No mark, no read: an ordinary hold stays credential-free. An unmarked
    park still ends CANCELLED when its wake reads its own pull request closed
    unmerged: `_with_forge` ends it with `_closed_outside`, as here (archived issue 3603).
    """
    ctx, summary = run.ctx, run.summary
    wait = _mapping(_mapping(_own_doc(ctx).get("metadata")).get(MERGE_WAIT_METADATA_KEY))
    # A pick-fix park (PICK-FIX-ROUND) is marked by the tick in `merge_wait`
    # itself, as any CI_PENDING park is; an owner hold in its `owner_hold`.
    picked = wait.get("wake_reason") if wait.get("code") in PICK_FIX_CODES else None
    if (_mapping(wait.get(OWNER_HOLD_KEY)).get("wake_reason") not in OUTSIDE_WAKE_REASONS
            and picked not in OUTSIDE_WAKE_REASONS):
        return None
    assert target.pull_request is not None
    number = pull_request_number(opener)
    if number is None or mergeable_repository(ctx.repository_url) is None \
            or ctx.read_git_token is None:
        return None
    try:
        token = ctx.read_git_token()
    except Exception as exc:  # noqa: BLE001 - never the value; the type is enough
        summary["outside_unread"] = f"the forge token could not be read ({type(exc).__name__})"
        return None
    ctx.register_secret(token)
    try:
        merger = merger_for(ctx.repository_url, token=token, transport=ctx.transport,
                            retry=forge_retry(ctx),
                            read_again=token_reader(ctx, call="outside_hold"))
        pr = merger.pull_request(number)
    except Exception as exc:  # noqa: BLE001 - unread is not ended: the hold parks again
        summary["outside_unread"] = (f"pull request #{number} could not be read "
                                     f"({type(exc).__name__})")
        return None
    finally:
        del token
    branch = f"{ctx.branch_prefix}{_branch_task(opener, target.pull_request)}"
    if not pull_request_belongs(
        {"head": {"ref": pr.head_ref, "repo": {"full_name": pr.head_repo}},
         "base": {"repo": {"full_name": pr.base_repo}}},
        author_branch=branch,
    ):
        return None
    summary["pull_request"] = number
    if pr.merged:
        words = f"pull request #{number} was merged outside the workflow"
        if pr.merged_by:
            words += f" by {pr.merged_by}"
        if pr.merged_at:
            words += f" at {pr.merged_at}"
        if pr.merge_commit_sha:
            words += f" as {pr.merge_commit_sha}"
        summary.update({"merged_outside_workflow": True, "merge_commit": pr.merge_commit_sha,
                        "merged_by": pr.merged_by, "merged_at": pr.merged_at,
                        "outcome": words})
        return _outcome(TaskState.SUCCEEDED, None, summary, words)
    if pr.state == "closed":
        return _closed_outside(summary, number)
    return None


def _closed_outside(summary: dict[str, Any], number: int) -> ActionOutcome:
    """The CANCELLED end of a step whose own pull request was closed unmerged."""
    message = (f"pull request #{number} was closed without merging, outside the "
               "workflow; there is nothing left to merge")
    summary["refusal"] = {"code": "pull_request_closed", "message": message}
    return _outcome(TaskState.CANCELLED, EndCause.MERGE_REFUSED, summary,
                    f"pull_request_closed: {message}", exit_code=ExitCode.CANCELLED)


def _answer_of(ctx: ActionContext, task_id: str, doc: Mapping[str, Any], index: int,
               asked: dict[str, dict[int, Mapping[str, Any]]]) -> Mapping[str, Any] | None:
    """The task's stored answer to the question it asks at `index` now, else None.

    THE INDEX IS NOT THE QUESTION (archived issue 3349): a later attempt may ask another
    question there (`questions.answers_question`). A stamped answer is
    compared with the task's `question_digests`; one the document cannot
    check -- unstamped with its question's text, or stamped where the
    summary holds no digests -- with the question as the task's own
    validated file asks it (`owner_questions.questions_of`, read once per
    task into `asked`). FAIL CLOSED: that file unreadable, or holding no
    such index, is no answer. An answer recording no question is kept by its
    index, as before.
    """
    entry = questions_mod.stored_answers(doc.get("metadata")).get(index)
    if entry is None or not questions_mod.recorded(entry):
        return entry
    stamp = entry.get(questions_mod.ASKED_DIGEST_KEY)
    digests = questions_mod.summary_digests(doc)
    if isinstance(stamp, str) and digests is not None:
        return entry if index < len(digests) and stamp == digests[index] else None
    if task_id not in asked:
        try:
            rows = owner_questions_mod.questions_of(
                task_id, doc, store=ctx.store, tenant_id=ctx.tenant_id)
            asked[task_id] = {row["question_index"]: row for row in rows}
        except InputUnavailable:
            asked[task_id] = {}
    question = asked[task_id].get(index)
    if question is None or not questions_mod.answers_question(entry, question):
        return None
    return entry


def _answered(ctx: ActionContext, task_id: str, doc: Mapping[str, Any], index: int,
              asked: dict[str, dict[int, Mapping[str, Any]]]) -> bool:
    """Whether the task holds an answer to the question it asks at `index` now (`_answer_of`)."""
    return _answer_of(ctx, task_id, doc, index, asked) is not None


def _unbuilt_picks(ctx: ActionContext, target: MergeTarget,
                   refs: tuple[verdict_mod.OwnerQuestionRef, ...],
                   asked_by_rounds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each answered question whose pick is not the option its branch built.

    Which questions: every `refs` question -- the review's `needs_owner`,
    each answered by now (`_unanswered` found none held) -- and every other
    question a step of this workflow that this one depends on asked and the
    owner answered (`owner_questions.workflow_questions`, from the step's own
    task document, or from its signed target's review and opener when that
    cannot be read): one answered before the review ran is in neither of the
    review's lists, and its pick binds the merge all the same (PICK-FIX-ROUND,
    the owner 2026-10-26). And every answered question in `asked_by_rounds`, the
    questions this merge's own fix rounds asked (`_round_questions`): a round
    is a step appended to the workflow after the merge, which depends on none
    of them (archived issue 2898). Each step's validated `questions.json` is read again
    (`owner_questions.questions_of`, which raises `InputUnavailable` for a
    counted file it cannot read, as the walk does for a parent it cannot).

    A question passes when its asker wrote no `built` (a file from before this
    check), `built: null` (the answer changes nothing the branch builds), or
    the answer's `choice` is `built` -- as the LATEST step that asked the same
    question (`owner_questions.normalised` text) records it, nearest step
    first, so a fix step that built the other option after the question was
    asked decides it (archived issue 2858). Anything else -- another option, or free
    text with no option -- is a row naming the question, the pick (None for
    free text, with the answer's `text`) and the build.
    """
    asked: dict[str, dict[int, Mapping[str, Any]]] = {}
    keys: list[tuple[str, int]] = []
    steps: dict[tuple[str, int], str | None] = {}
    for ref in refs:
        if ref.task_id not in asked:
            doc = ctx.fetch_upstream(ref.task_id)
            rows = owner_questions_mod.questions_of(
                ref.task_id, doc, store=ctx.store, tenant_id=ctx.tenant_id)
            asked[ref.task_id] = {row["question_index"]: row for row in rows}
        key = (ref.task_id, ref.question_index)
        if key not in keys:
            keys.append(key)
            steps[key] = ref.step_id
    # From the step's own document; where that cannot be read (archived issue 2373), from
    # the steps its signed target names, which this attempt has read already.
    start = _own_doc(ctx)
    if not start.get("depends_on"):
        start = {"workflow_id": ctx.workflow_id,
                 "depends_on": [t for t in (target.review, target.pull_request) if t]}
    # The latest build of each question, by its text: the walk is nearest
    # step first, so a fix step that asked the same question again after it
    # built the other option is read before the step that first asked it
    # (archived issue 2858: PR 2855's fix built 'apply' after implement recorded
    # 'follow-up', and the owner's 'apply' was refused).
    # The rounds ran after every step the merge depends on, so they are read
    # first, newest first, as `_round_questions` orders them.
    latest: dict[str, str] = {}
    for row in [*asked_by_rounds, *owner_questions_mod.workflow_questions(
            start, fetch=ctx.fetch_upstream, store=ctx.store, tenant_id=ctx.tenant_id)]:
        asked.setdefault(row["task_id"], {}).setdefault(row["question_index"], row)
        key = (row["task_id"], row["question_index"])
        if row.get("answer") is not None and key not in keys:
            keys.append(key)
        text = owner_questions_mod.normalised(row.get("question"))
        if text and isinstance(row.get(owner_questions_mod.BUILT_KEY), str):
            latest.setdefault(text, row[owner_questions_mod.BUILT_KEY])
    out: list[dict[str, Any]] = []
    for task_id, index in keys:
        row = asked.get(task_id, {}).get(index)
        built = row.get(owner_questions_mod.BUILT_KEY) if row is not None else None
        if row is None or not isinstance(built, str):
            continue
        built = latest.get(owner_questions_mod.normalised(row.get("question")), built)
        answer = _mapping(row.get("answer"))
        choice = answer.get("choice")
        if choice == built:
            continue
        found: dict[str, Any] = {
            "task_id": task_id,
            "step_id": row.get("step_id") or steps.get((task_id, index)),
            "question_index": index,
            "question": row.get("question"),
            "picked": choice if isinstance(choice, str) else None,
            "built": built,
        }
        if found["picked"] is None and isinstance(answer.get("text"), str):
            found["text"] = answer["text"]
        out.append(found)
    return out


#: `merge_fix`'s round lists and the step each kind is appended to the
#: workflow as (`swarm_api.mergewake.round_step_id`: `<kind>-fix:<n>`).
_ROUND_STEP_KINDS = (("rounds", "ci"), (CONFLICT_ROUNDS_KEY, "conflict"),
                     (PICK_ROUNDS_KEY, "pick"))


def _round_questions(ctx: ActionContext, target: MergeTarget,
                     opener: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every question this merge's own fix rounds asked, newest round first (archived issue 2898).

    swarm-api's wake tick appends each CI-fix, conflict fix and pick-fix round
    to the merge's workflow as a step (`ci-fix:<n>`, `conflict-fix:<n>`,
    `pick-fix:<n>`) AFTER the merge step, so the merge depends on none of them
    and the `depends_on` walk never reaches them: PR 2878 merged with a
    ci-fix:1 exemption the owner had answered "forbid". The rounds are named
    by the step's own `merge_fix` record, and each is held to what
    `_pick_round_doc` holds any round to (the tenant-gated read, this tenant,
    its signed spec, its signed `continues` the branch's root), so a forged
    entry adds no question. A round that fails that, or names no task yet,
    asked nothing this merge reads. Its validated `questions.json` is read as
    any step's is (`owner_questions.questions_of`, raising `InputUnavailable`
    for a counted file it cannot read); each row's `step_id` is the step the
    round is on the workflow as.
    """
    assert target.pull_request is not None
    own = _own_doc(ctx)
    root = _branch_task(opener, target.pull_request)
    entries: list[tuple[str, Mapping[str, Any]]] = []
    for key, kind in _ROUND_STEP_KINDS:
        entries += [(kind, entry) for entry in reversed(_fix_rounds(own, key))]
    # Newest first across the kinds: the claim instants are ISO strings, and
    # sorted() is stable, so a kind's own order holds where they tie.
    entries.sort(key=lambda item: str(item[1].get("claimed_at") or ""), reverse=True)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for kind, entry in entries:
        task_id = _task_id(entry.get("task_id"))
        if task_id is None or task_id in seen:
            continue
        doc = _pick_round_doc(ctx, entry, root=root, target=target.pull_request)
        if doc is None:
            continue
        seen.add(task_id)
        step = f"{kind}-fix:{entry.get('round')}"
        for row in owner_questions_mod.questions_of(
                task_id, doc, store=ctx.store, tenant_id=ctx.tenant_id):
            rows.append({**row, "step_id": step})
    return rows


def _held_row(row: Mapping[str, Any]) -> dict[str, Any]:
    """An unanswered blocking round question as an owner hold names it."""
    return {"task_id": row.get("task_id"), "step_id": row.get("step_id"),
            "question_index": row.get("question_index"), "question": row.get("question")}


def _picks_named(rows: list[Mapping[str, Any]]) -> str:
    """Each question, what the owner picked, what the branch built, `; `-joined."""
    named = []
    for row in rows:
        where = f"step {row.get('step_id') or row.get('task_id')} question {row.get('question_index')}"
        picked = row.get("picked")
        pick = (f"picked {picked!r}" if picked is not None
                else "answered in free text that names no option")
        named.append(f"{where}: {pick}, the branch builds {row.get('built')!r}")
    return "; ".join(named)


def unbuilt_picks_message(rows: list[Mapping[str, Any]]) -> str:
    """The reason a merge does not merge: each question, the pick, the build."""
    return "the owner picked an option this pull request does not build: " + _picks_named(rows)


def _one_line(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def pick_line(row: Mapping[str, Any]) -> str:
    """One unbuilt pick as a `pending` line of the pick-fix park.

    What the tick puts in the round's brief, fenced as data: the asking task
    and question index first (`PICK_LINE_PREFIX`, which the tick parses to
    record which picks a round was sent for), then the step, the pick (or the
    owner's free text), the build, and the question as the asker wrote it.
    """
    picked = row.get("picked")
    pick = (f"picked {picked!r}" if picked is not None
            else f"answered in free text: {_one_line(row.get('text'), PICK_LINE_QUESTION_MAX)!r}")
    return (f"{PICK_LINE_PREFIX}{row.get('task_id')} question {row.get('question_index')} "
            f"(step {row.get('step_id') or row.get('task_id')}): {pick}, the branch builds "
            f"{row.get('built')!r}; question: "
            f"{_one_line(row.get('question'), PICK_LINE_QUESTION_MAX)}")


def _log_unread(ctx: ActionContext, outcome: str, task_id: str | None,
                exc: BaseException) -> None:
    """Say why an upstream task read was taken as "no" (issue 54).

    The merge reads tenant-writable task documents and takes one it cannot
    read or verify for the safe answer -- not a round, not ended, no timeout.
    That stays; this puts the failure on the step's log, which it never
    reached before, by exception type only: a verifier's or a store's text is
    not the step's to print.
    """
    if ctx.log is not None:
        ctx.log.warning(f"{outcome}: the task could not be read or verified",
                        task_id=task_id, error=type(exc).__name__)


def _pick_round_doc(ctx: ActionContext, entry: Mapping[str, Any], *, root: str,
                    target: str) -> Mapping[str, Any] | None:
    """The task of pick-fix round `entry`, when it is a round of this branch; else None.

    `merge_fix` is tenant-writable, so the round is held to what
    `_fix_round_heads` holds a CI or conflict round to: read through the
    tenant-gated upstream read, this tenant's, its signed spec verifying
    against the round's own workflow, and its SIGNED `continues` the root
    whose branch the pull request is on.
    """
    task_id = _task_id(entry.get("task_id"))
    if task_id is None or task_id in (target, root, ctx.task_id):
        return None
    try:
        doc = _mapping(ctx.fetch_upstream(task_id))
        workflow = _task_id(entry.get("workflow_id")) or _task_id(doc.get("workflow_id"))
        if workflow is None:
            return None
        ctx.verify_upstream(task_id, doc, of_workflow=workflow)
    except Exception as exc:  # noqa: BLE001 - unreadable or unsigned: not this branch's round
        _log_unread(ctx, "a fix round's task is not read as this branch's round", task_id, exc)
        return None
    if doc.get("tenant_id") != ctx.tenant_id:
        return None
    if _task_id(_mapping(_mapping(doc.get("metadata")).get("dispatch")).get("continues")) != root:
        return None
    return doc


def _round_pushed(doc: Mapping[str, Any], entry: Mapping[str, Any]) -> str | None:
    """The head round `doc` pushed, unless it pushed nothing or the head it started at."""
    pushed = _pushed_head(doc)
    start = entry.get("pull_head") or entry.get("head")
    return pushed if pushed is not None and pushed != start else None


def _round_picks(entry: Mapping[str, Any]) -> set[tuple[Any, Any]]:
    """The `(task, question index)` picks round `entry` was sent for; empty if none."""
    picks = entry.get("picks")
    return set() if not isinstance(picks, list) else {
        (_mapping(p).get("task_id"), _mapping(p).get("question_index")) for p in picks}


def _pick_fix(run: _Run, target: MergeTarget, opener: Mapping[str, Any],
              unbuilt: list[dict[str, Any]]) -> ActionOutcome | None:
    """Picks the branch did not build: a pick-fix round's, or `owner_pick_not_built`.

    PICK-FIX-ROUND (part of archived issue 2441; the owner 2026-10-26). None when the step's
    pick-fix rounds built every pick in `unbuilt`, so the merge goes on;
    otherwise the park or the refusal. The shape is `_conflicted`'s:

      * a round claimed and not yet submitted, or still running, parks
        OWNER_PICK_FIX_RUNNING; one whose submission was refused is
        `owner_pick_not_built`;
      * a round counts as building a pick only when its task is this
        branch's round (`_pick_round_doc`), SUCCEEDED, pushed a head other
        than the one it started at, and its `picks-built.json`
        (`owner_questions.picks_built`) says it builds THAT pick -- the
        owner's option as now answered, or the free text -- and the head it
        pushed is accepted by the merge like any round's (`_fix_round_heads`);
      * a round that SUCCEEDED and pushed nothing counts as finding a pick
        it was sent for ALREADY built when its `picks-built.json` says the
        branch builds THAT pick: the merge goes on, and the summary says so
        (`picks_already_built`, archived issue 2858) -- the question's recorded `built`
        can be stale, a fix step having built the other option since;
      * once the last round has ended, a round that did not succeed, pushed
        nothing and reported no pick built, or left a pick it was sent for
        unbuilt, refuses: no pick is sent to a second round, so the step
        never loops;
      * a pick no round was sent for (answered after the last one) parks
        OWNER_PICK_FIX_PENDING for the next round, at most
        MERGE_PICK_ROUNDS_MAX of them; past that, `owner_pick_not_built`.

    Before any credential, as the hold is. The park is CI_PENDING at the
    opener's pushed head: it holds nothing (invariant 1), and the next
    attempt is admitted and fenced like any other (invariant 5).
    """
    ctx, summary = run.ctx, run.summary
    assert target.pull_request is not None
    number = pull_request_number(opener)
    if number is None:
        return run.refuse("pull_request_unknown",
                          f"task {target.pull_request} recorded no pull request")
    pinned = _pushed_head(opener)
    if pinned is None:
        return run.refuse("head_unknown",
                          f"task {target.pull_request} recorded no pushed head to pin")
    root = _branch_task(opener, target.pull_request)
    own = _own_doc(ctx)
    rounds = _fix_rounds(own, PICK_ROUNDS_KEY)
    last = rounds[-1] if rounds else None

    def refuse(rows: list[dict[str, Any]], why: str) -> ActionOutcome:
        summary[UNBUILT_PICKS_KEY] = rows
        return run.refuse(OWNER_PICK_NOT_BUILT, f"{unbuilt_picks_message(rows)}; {why}")

    def wait(code: str, rows: list[dict[str, Any]], why: str) -> ActionOutcome:
        summary[UNBUILT_PICKS_KEY] = rows
        waited = _ci_wait_age(ctx, pinned)
        if waited is not None:
            return refuse(rows, f"{why}, and the step has waited {int(waited // 60)} min, "
                                f"past {MERGE_CI_MAX_SECONDS // 3600} h")
        return run.wait(code, f"{unbuilt_picks_message(rows)}; {why}", head=pinned,
                        pull_request=number, pending=[pick_line(row) for row in rows])

    if last is not None:
        n = last.get("round")
        if last.get("error"):
            return refuse(unbuilt, f"pick fix round {n} was not run: {str(last['error'])[:300]}")
        task_id = _task_id(last.get("task_id"))
        if task_id is None:
            return wait(OWNER_PICK_FIX_RUNNING, unbuilt, f"pick fix round {n} is being submitted")
        running = _round_running(ctx, task_id)
        if running is not None:
            return wait(OWNER_PICK_FIX_RUNNING, unbuilt,
                        f"pick fix round {n} ({task_id}) {running}")

    # Every ended round's report, oldest first, so a later round's word wins.
    # A round that pushed nothing reports picks the branch ALREADY built at
    # the head it started from (archived issue 2858): its finding is the build, not the
    # question's stale `built`; it counts only for picks it was sent for.
    reports: dict[tuple[str, int], tuple[str | None, bool]] = {}
    already: set[tuple[str, int]] = set()
    for entry in rounds:
        doc = _pick_round_doc(ctx, entry, root=root, target=target.pull_request)
        if doc is None or doc.get("state") != TaskState.SUCCEEDED.value:
            continue
        pushed = _round_pushed(doc, entry) is not None
        sent = _round_picks(entry)
        if not pushed and not sent:
            continue
        round_task = str(_task_id(entry.get("task_id")))
        try:
            report = owner_questions_mod.picks_built(
                round_task, doc, store=ctx.store, tenant_id=ctx.tenant_id)
        except Exception as exc:  # noqa: BLE001 - an unread report built nothing
            why = str(exc)[:300] if isinstance(exc, InputUnavailable) else type(exc).__name__
            summary.setdefault("pick_reports_unread", []).append(f"{round_task}: {why}")
            continue
        if not pushed:
            report = {key: value for key, value in report.items() if key in sent}
        for key, value in report.items():
            reports[key] = value
            if pushed:
                already.discard(key)
            else:
                already.add(key)

    def built(row: Mapping[str, Any]) -> bool:
        reported = reports.get((row["task_id"], row["question_index"]))
        return reported is not None and reported[1] is True and reported[0] == row.get("picked")

    still = [row for row in unbuilt if not built(row)]
    if not still:
        done = [{"task_id": row["task_id"], "question_index": row["question_index"],
                 "picked": row.get("picked")} for row in unbuilt]
        summary["picks_built_by_rounds"] = [
            row for row in done if (row["task_id"], row["question_index"]) not in already]
        summary["picks_already_built"] = [
            row for row in done if (row["task_id"], row["question_index"]) in already]
        return None

    if last is not None:
        n = last.get("round")
        task_id = _task_id(last.get("task_id"))
        doc = _pick_round_doc(ctx, last, root=root, target=target.pull_request)
        if doc is None:
            return refuse(still, f"pick fix round {n} ({task_id}) is not a round of this "
                                 "pull request's branch")
        state = doc.get("state")
        if state != TaskState.SUCCEEDED.value:
            return refuse(still, f"pick fix round {n} ({task_id}) ended {state} without "
                                 "building it")
        if _round_pushed(doc, last) is None:
            return refuse(still, f"pick fix round {n} ({task_id}) changed nothing: it pushed "
                                 "no new head")
        picks = last.get("picks")
        sent = _round_picks(last) if isinstance(picks, list) else None
        repeated = [row for row in still
                    if sent is None or (row["task_id"], row["question_index"]) in sent]
        if repeated:
            return refuse(repeated, f"still not built after pick fix round {n} ({task_id}), "
                                    "which was sent to build it")
    if len(rounds) >= MERGE_PICK_ROUNDS_MAX:
        return refuse(still, f"after {len(rounds)} pick fix round(s), the most a merge step "
                             "gets")
    return wait(OWNER_PICK_FIX_PENDING, still,
                f"pick fix round {len(rounds) + 1} of {MERGE_PICK_ROUNDS_MAX} is due to build it")


def _unreadable_hold(run: _Run, source: str, review_task: str | None, verdict: Any,
                     target: MergeTarget, opener: Mapping[str, Any],
                     ) -> tuple[int, dict[str, Any] | None]:
    """`(unreadable entries still holding, what a ready on them acknowledges)`.

    THE LIVE FINDING (10 November 2026): a review wrote its `needs_owner`
    entries as sentences, the merge parked on two it could not read, and
    every human-ready re-ran it into the same park for eight hours: nothing
    recorded that a person had said ready, and nothing could ever read the
    entries. Now the park names what a ready acknowledges -- the review task,
    the verdict file's digest, the head the merge pins (`reviewed_head`, else
    the opener's pushed head) and this merge's own rounds' heads -- and
    swarm-api's `ready_writes` copies it onto the task, with who and when,
    under `OWNER_READY_METADATA_KEY`. While all four are the same, this
    attempt goes on past that verdict's unreadable entries, and records so
    in `OWNER_READY_SUMMARY_KEY`. A newer review (another digest), a moved
    head or a new round's head is another hold, which parks again until
    someone says ready again. Only the UNREADABLE entries are acknowledged:
    a readable `needs_owner` question is still re-read and must still be
    answered, and the pick-built check, the checks and every later gate
    still apply. The record is the task's own document, which only a ready
    writes; a forged one could at most skip what a ready skips.
    """
    count = verdict.needs_owner_unreadable
    if not count:
        return 0, None
    ctx = run.ctx
    own = _own_doc(ctx)
    rounds = _fix_round_heads(ctx, own, opener, target.pull_request or "")
    basis: dict[str, Any] = {
        "source": source,
        "review_task": review_task,
        "verdict_digest": verdict.digest,
        "head": _str_or_none(run.summary.get("reviewed_head")) or _pushed_head(opener),
        "round_heads": sorted({head for _task, head in rounds}),
    }
    if basis["verdict_digest"] is None or basis["head"] is None:
        return count, None
    record = _mapping(_mapping(_mapping(own.get("metadata")).get(OWNER_READY_METADATA_KEY))
                      .get(source))
    if any(record.get(key) != basis[key] for key in OWNER_READY_BASIS):
        return count, basis
    run.summary.setdefault(OWNER_READY_SUMMARY_KEY, {})[source] = {
        "by": _str_or_none(record.get("by")), "at": _str_or_none(record.get("at")),
        "unreadable": count, "verdict_digest": basis["verdict_digest"], "head": basis["head"],
    }
    return 0, None


def _unanswered(ctx: ActionContext,
                refs: tuple[verdict_mod.OwnerQuestionRef, ...], *,
                asked_text: bool = False) -> list[dict[str, Any]]:
    """The `refs` still unanswered, read again from each one's task now.

    FAIL CLOSED: a task that cannot be read, or is not a step of this
    workflow, answers nothing -- an answer on another workflow's task is not
    an answer to this one's question. The step id is the task's own when it
    records one, not the verdict's word for it.

    `asked_text` (the listing on the pull request) puts the question's text
    as the asking task's own validated `questions.json` holds it
    (`owner_questions.questions_of`) in place of the review's copy, so a
    review that paraphrased a question does not put the paraphrase on the
    pull request. Where that file cannot be read, or holds no such index, the
    review's copy stays: the listing informs, it gates nothing.
    """
    out: list[dict[str, Any]] = []
    docs: dict[str, Mapping[str, Any] | None] = {}
    asked: dict[str, dict[int, Any]] = {}
    answered: dict[str, dict[int, Mapping[str, Any]]] = {}
    for ref in refs:
        if ref.task_id not in docs:
            try:
                docs[ref.task_id] = ctx.fetch_upstream(ref.task_id)
            except InputUnavailable:
                docs[ref.task_id] = None
        doc = docs[ref.task_id]
        ours = (doc is not None and ctx.workflow_id is not None
                and doc.get("workflow_id") == ctx.workflow_id)
        if ours and doc is not None \
                and _answered(ctx, ref.task_id, doc, ref.question_index, answered):
            continue
        row = ref.as_dict()
        if ours and doc is not None and isinstance(doc.get("step_id"), str) and doc["step_id"]:
            row["step_id"] = doc["step_id"]
        if asked_text and ours and doc is not None:
            if ref.task_id not in asked:
                asked[ref.task_id] = _asked_questions(ctx, ref.task_id, doc)
            text = asked[ref.task_id].get(ref.question_index)
            if isinstance(text, str) and text.strip():
                row["question"] = text
        out.append(row)
    return out


def _advisory_split(ctx: ActionContext, held: list[dict[str, Any]]
                    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """`(still held, merged past)`: the `_unanswered` rows split by `hold_reason`.

    Owner decision, 2 November 2026: advisory questions stop holding merges.
    Each row's question is read again from its asking task's own validated
    `questions.json` (`owner_questions.questions_of`), never from the
    review's copy. FAIL CLOSED: a task that cannot be read, is not a step of
    this workflow, or holds no such question still holds, as does any
    question `owner_questions.hold_reason` names a reason for. Nothing is
    answered here: a merged-past question stays open for the owner.
    """
    kept: list[dict[str, Any]] = []
    past: list[dict[str, Any]] = []
    asked: dict[str, dict[int, Mapping[str, Any]] | None] = {}
    for row in held:
        task_id = row.get("task_id")
        if isinstance(task_id, str) and task_id not in asked:
            try:
                doc = ctx.fetch_upstream(task_id)
                ours = ctx.workflow_id is not None and doc.get("workflow_id") == ctx.workflow_id
                asked[task_id] = ({q["question_index"]: q for q in owner_questions_mod.questions_of(
                    task_id, doc, store=ctx.store, tenant_id=ctx.tenant_id)} if ours else None)
            except InputUnavailable:
                asked[task_id] = None
        question = (asked.get(task_id) or {}).get(row.get("question_index")) \
            if isinstance(task_id, str) else None
        if question is None or not owner_questions_mod.merges_past(question):
            kept.append(row)
            continue
        past.append({**row, "question": question.get("question") or row.get("question"),
                     "recommended": question.get("recommended"),
                     "built": question.get(owner_questions_mod.BUILT_KEY,
                                           question.get("recommended"))})
    return kept, past


def _asked_questions(ctx: ActionContext, task_id: str,
                     doc: Mapping[str, Any]) -> dict[int, Any]:
    """`{question_index: question text}` as task `task_id` asked them; {} unreadable."""
    try:
        rows = owner_questions_mod.questions_of(
            task_id, doc, store=ctx.store, tenant_id=ctx.tenant_id)
    except InputUnavailable:
        return {}
    return {row["question_index"]: row.get("question") for row in rows}


def open_questions_lines(rows: list[Mapping[str, Any]]) -> list[str]:
    """The comment's section listing the open questions that did not hold the merge.

    The question text is an agent's, UNTRUSTED, on a page anyone with read
    access sees: inside one fenced block with every run of three backticks
    broken, as `verdict.pull_request_lines` renders findings.
    """
    if not rows:
        return []
    lines = ["", "", "Open owner questions the review judged need not hold this merge "
             "(answer them on their task):", "", "```text"]
    for row in rows:
        text = " ".join(str(row.get("question") or "").split()).replace("```", "ʼʼʼ")
        where = row.get("step_id") or row.get("task_id")
        lines.append(f"- step {where} question {row.get('question_index')} "
                     f"(task {row.get('task_id')}): {text}".replace("```", "ʼʼʼ"))
    lines.append("```")
    return lines


def advisory_lines(rows: list[Mapping[str, Any]]) -> list[str]:
    """The comment's section listing the advisory questions this merge went past.

    Untrusted agent text, fenced as `open_questions_lines` fences it. Each
    names the recommended option the branch builds: an answer picking
    another one starts a pick-fix round against the default branch.
    """
    if not rows:
        return []
    lines = ["", "", "Merged past these advisory owner questions, building each one's "
             "recommended option; they stay open (answer them on their task: another "
             "pick starts a pick-fix round against the default branch):", "", "```text"]
    for row in rows:
        text = " ".join(str(row.get("question") or "").split())
        where = row.get("step_id") or row.get("task_id")
        lines.append(f"- step {where} question {row.get('question_index')} "
                     f"(task {row.get('task_id')}), recommended {row.get('recommended')!r}: "
                     f"{text}".replace("```", "ʼʼʼ"))
    lines.append("```")
    return lines


def _verify_opener(ctx: ActionContext, target: MergeTarget, opener: Mapping[str, Any]) -> None:
    """The opener's signed spec, against the workflow IT belongs to (archived issue 900).

    Inside one workflow that is this step's own, as for every upstream. A
    merge-only continuation merges a task of an EARLIER workflow -- an issue
    run's integrator, or its last CI-fix round -- so its spec is verified
    against the workflow the merge's own signed target names, which the
    opener's signed `workflow_id` must then equal: a forged or edited spec
    is still `signature_mismatch`, and an honest spec of any other workflow
    still `workflow_mismatch`. Authority is bound separately, by this
    step's own signed spec: a continuation's dispatch block `continues` the
    branch the opener's pull request is on, or the target is not this
    continuation's to merge (`workflow_mismatch` too, fail closed).
    swarm-api bound the target to the issue run's record before signing it
    (`issueci.merge_target_unbound`).
    """
    assert target.pull_request is not None
    if target.pull_request_workflow is None:
        ctx.verify_upstream(target.pull_request, opener)
        return
    ctx.verify_upstream(target.pull_request, opener, of_workflow=target.pull_request_workflow)
    if _task_id(ctx.dispatch.get("continues")) != _branch_task(opener, target.pull_request):
        raise UpstreamSpecUnverified(target.pull_request, "workflow_mismatch")


def _merge_named(run: _Run, target: MergeTarget) -> ActionOutcome:
    """A `merge_pr` target (archived issue 352): no opener to read, so straight to the token.

    The pinned head is the sha the caller named, signed; no CI-fix round can
    exist (swarm-api refuses `merge_fix_rounds` beside `merge_pr`), and the
    branch is whatever the pull request's author called it."""
    number, pinned = target.number, target.head_sha
    if number is None or pinned is None:
        return run.refuse("merge_target_invalid",
                          f"{MERGE_TARGET_FIELD} names neither a task nor a pull request")
    run.summary["pull_request"] = number
    run.summary["pinned"] = pinned
    return _merge_with_token(run, number=number, pinned=pinned,
                             branch=None, own=_own_doc(run.ctx), fix_heads=[])


def _merge_with_token(run: _Run, *, number: int, pinned: str, branch: str | None,
                      own: Mapping[str, Any], fix_heads: list[tuple[str, str]]) -> ActionOutcome:
    """§2.2 6-10: read the token, build the merger, and act with it. `branch`
    None skips the branch-name check, and only that, for a named pull request."""
    ctx, summary = run.ctx, run.summary
    repository = mergeable_repository(ctx.repository_url)
    if repository is None:
        return run.refuse("forge_unsupported",
                          "the merge step merges on github.com only, and this workflow's "
                          "repository is not there")
    summary["repository"] = repository
    if ctx.merge_slots is None:
        return run.refuse("merge_slot_unavailable",
                          "this worker has no merge slot store, and a merge without the "
                          "repository's slot races every other merge into the same base")

    # ---- §2.2 6-7: the token, at merge time only.
    from .secrets import CredentialMissing

    if ctx.read_git_token is None:
        return run.refuse("credential_unreadable", "this worker has no forge credential reader")
    try:
        token = ctx.read_git_token()
    except CredentialMissing as exc:
        return _outcome(TaskState.PARKED, None, summary, str(exc), credential_missing=exc)
    except Exception as exc:  # noqa: BLE001 - never the value; the type is enough
        summary["refusal"] = {"code": "credential_unreadable",
                              "message": f"the forge token could not be read ({type(exc).__name__})"}
        return _outcome(TaskState.FAILED, EndCause.CANNOT_START, summary,
                        f"credential_unreadable: {type(exc).__name__}")
    ctx.register_secret(token)
    try:
        merger = merger_for(ctx.repository_url, token=token, transport=ctx.transport,
                            retry=forge_retry(ctx),
                            read_again=token_reader(ctx, call="merge"))
    except UnsupportedForge as exc:
        return run.refuse("forge_unsupported", str(exc))
    finally:
        del token
    slot = _slot_use(ctx, repository, own)
    try:
        outcome = _forge_outcome(run, merger, slot, number=number, pinned=pinned,
                                 branch=branch, own=own, fix_heads=fix_heads)
        return _settle(run, slot, merger, outcome)
    finally:
        del merger


def _forge_outcome(run: _Run, merger: ForgeMerger, slot: mergeslot.SlotUse, *, number: int,
                   pinned: str, branch: str | None, own: Mapping[str, Any],
                   fix_heads: list[tuple[str, str]]) -> ActionOutcome:
    """`_with_forge`, with the forge's errors read as the step's outcome."""
    summary = run.summary
    repository = merger.full_name
    try:
        return _with_forge(run, merger, number=number, pinned=pinned,
                           branch=branch, own=own, fix_heads=fix_heads, slot=slot)
    except forge_mod.ForgeRedirectRefused as exc:
        cause = EndCause.MERGE_FAILED if summary.get("merge_called") else EndCause.MERGE_REFUSED
        return refusal(summary, cause, exc.code, str(exc))
    except forge_mod.ForgeUnavailable as exc:
        if summary.get("merge_called"):
            # Never resent: whether it merged is GitHub's to say, and the
            # next reader of this pull request will see.
            return refusal(summary, EndCause.MERGE_FAILED, "merge_unanswered",
                           f"the merge call did not answer ({exc}); whether it merged is "
                           "unknown, so it is not sent again")
        return unavailable(summary, EndCause.MERGE_FAILED, str(exc), exc.retry_after_seconds)
    except forge_mod.ForgeError as exc:
        status = getattr(exc, "status", None)
        if status in (401, 403, 404) and not summary.get("merge_called"):
            return run.refuse("token_lacks_rights",
                              f"the tenant's token cannot read {repository} as needed ({exc})")
        cause = EndCause.MERGE_FAILED if summary.get("merge_called") else EndCause.MERGE_REFUSED
        return refusal(summary, cause, getattr(exc, "code", "forge_refused"), str(exc))


def _with_forge(run: _Run, merger: ForgeMerger, *, number: int, pinned: str,
                branch: str | None, own: Mapping[str, Any] | None = None,
                fix_heads: list[tuple[str, str]] | None = None,
                slot: mergeslot.SlotUse | None = None) -> ActionOutcome:
    """§2.2 8-10 and §5, with the token in hand. Raises the forge's errors.

    `pinned` is the head the opening step pushed; `fix_heads` the heads this
    workflow's CI-fix rounds pushed (`_fix_round_heads`). The head this
    attempt acts at is GitHub's live head, accepted only through `_accept`.
    `own` is the step's own document, for its CI-fix rounds. `slot` is the
    repository's merge slot (`mergeslot`): taken once the checks are green,
    confirmed before every forge write, given back by `_settle`.
    """
    own = own or {}
    fix_heads = fix_heads or []
    ctx, summary = run.ctx, run.summary
    # The branch task a person's lane continues (`_person_lane`); none for a
    # named pull request, which `branch` None marks.
    lane = _person_lane(ctx, None if branch is None or not branch.startswith(ctx.branch_prefix)
                        else branch[len(ctx.branch_prefix):])
    if ctx.recheck():
        return cancelled(summary)
    if not merger.can_push():
        return run.refuse("token_lacks_rights",
                          f"the tenant's token cannot write to {merger.full_name}")

    pr = merger.pull_request(number)
    summary["base"] = pr.base_ref
    # The registered default first (swarm-api wrote it into the signed
    # target, MS1), GitHub's own when the tenant registered none. Before the
    # merged row: a merge into another branch closes nothing, as the close
    # script says, so it is not this step's success either.
    default = parse_merge_target(ctx.dispatch).base or merger.default_branch()
    if not default or pr.base_ref != default:
        return run.refuse("base_not_default",
                          f"pull request #{number} targets {pr.base_ref}, not the repository's "
                          f"default branch {default or '(unreadable)'}")
    if slot is not None:
        slot.base = default
    if (run.summary.get("verdict") == "MERGE" or SKIPPED_REVIEW_KEY in run.summary) \
            and REVIEW_NOT_YET_LABEL in pr.labels:
        # The review (or the fix loop's final re-review) said MERGE: an
        # earlier NOT_YET's label comes off before anything merges or boards.
        _clear_not_yet(run, merger, number)
    elif REVIEW_NOT_YET_LABEL in pr.labels and not pr.merged:
        # A step that read no MERGE -- a named pull request, another
        # workflow's (`pull_request_workflow`), any target with no review --
        # must not merge or board what a review held: only a later MERGE
        # takes the label off.
        return run.refuse("review_not_yet",
                          f"pull request #{number} carries `{REVIEW_NOT_YET_LABEL}`: its review "
                          "said NOT_YET, and only a merge step that reads a later MERGE "
                          "verdict can merge it")
    if pr.merged:
        if pr.head_sha is not None and _accept(
            merger, head=pr.head_sha, pinned=pinned, fix_heads=fix_heads, base=default
        ) is not None:
            landed = _landed_by_train(ctx, own, head=pr.head_sha)
            if landed is not None:
                # The repository's merge train landed what this step
                # registered (TRAIN-WS): this step's merge, recorded as the
                # direct merge's is.
                summary["merged_by_this_task"] = True
                summary["merged_through_train"] = True
                summary["merge_train"] = {"entry": landed.get("entry_id"),
                                          "train": landed.get("train_id")}
                summary["merge_commit"] = pr.merge_commit_sha or landed.get("merge_commit")
                _record(summary, merger, number,
                        train_provenance(ctx, merger, number=number, head=pr.head_sha,
                                         base=default, train=landed.get("train_id")))
                _close_issues(run, merger, number)
                _delete_head_branch(summary, merger, pr, head=pr.head_sha, branch=branch,
                                    default=default)
                return _outcome(TaskState.SUCCEEDED, None, summary, "")
            if _on_repository_train(ctx, own):
                # Merged while this step waited on the repository's train:
                # the train's merge when it posted `merge-train` green at
                # this head, recorded as the direct merge's is; anyone
                # else's is `already_merged` below. Either way SUCCEEDED.
                checks = merger.checks_at(pr.head_sha, head_ref=pr.head_ref)
                if any(c.name == REPOSITORY_TRAIN_CONTEXT and c.conclusion == "success"
                       for c in checks):
                    summary["merged_by_this_task"] = True
                    summary["merged_through_repository_train"] = True
                    summary["merge_commit"] = pr.merge_commit_sha
                    _record(summary, merger, number,
                            repository_train_provenance(ctx, merger, number=number,
                                                        head=pr.head_sha, base=default))
                    _close_issues(run, merger, number)
                    _delete_head_branch(summary, merger, pr, head=pr.head_sha, branch=branch,
                                        default=default)
                    return _outcome(TaskState.SUCCEEDED, None, summary, "")
            if _queued_by_this_step(own):
                # The merge queue merged what this step enqueued (C3H): this
                # step's merge, recorded as the direct merge's is.
                summary["merged_by_this_task"] = True
                summary["merged_through_queue"] = True
                summary["merge_commit"] = pr.merge_commit_sha
                _record(summary, merger, number,
                        queued_provenance(ctx, merger, number=number, head=pr.head_sha,
                                          base=default))
                _close_issues(run, merger, number)
                _delete_head_branch(summary, merger, pr, head=pr.head_sha, branch=branch,
                                    default=default)
                return _outcome(TaskState.SUCCEEDED, None, summary, "")
            # A lost attempt that merged, or another merger after this step's
            # update: the merge stands, and the issues it closes are closed
            # below as if this attempt had made it.
            summary["already_merged"] = True
            summary["merge_commit"] = pr.merge_commit_sha
            _close_issues(run, merger, number)
            _delete_head_branch(summary, merger, pr, head=pr.head_sha, branch=branch,
                                default=default)
            return _outcome(TaskState.SUCCEEDED, None, summary, "")
        return run.refuse("merged_at_other_head",
                          f"pull request #{number} was merged at {pr.head_sha}, not {pinned}")
    if pr.state != "open":
        # A step woken from a park -- train, slot, CI or any other, marked by
        # the tick or not -- whose own pull request a person closed meanwhile
        # ends CANCELLED, as `_ended_outside` ends a marked hold (archived issue 3603). A
        # first attempt, or another branch's pull request, is refused.
        parked = _mapping(_mapping((own or {}).get("metadata")).get(MERGE_WAIT_METADATA_KEY))
        if parked.get("code") and not pr.merged and pr.head_repo is not None \
                and pr.head_repo.lower() == (pr.base_repo or "").lower() \
                and (branch is None or pull_request_belongs(
                    {"head": {"ref": pr.head_ref, "repo": {"full_name": pr.head_repo}},
                     "base": {"repo": {"full_name": pr.base_repo}}},
                    author_branch=branch)):
            summary["pull_request"] = number
            return _closed_outside(summary, number)
        return run.refuse("pull_request_closed", f"pull request #{number} is closed, not merged")
    if pr.head_repo is None or pr.head_repo.lower() != (pr.base_repo or "").lower():
        return run.refuse("from_fork",
                          f"pull request #{number} comes from {pr.head_repo or 'an unknown fork'}, "
                          f"not {merger.full_name}")
    belongs = branch is None or pull_request_belongs(
        {"head": {"ref": pr.head_ref, "repo": {"full_name": pr.head_repo}},
         "base": {"repo": {"full_name": pr.base_repo}}},
        author_branch=branch,
    )
    if not belongs:
        return run.refuse("pull_request_not_this_workflows",
                          f"pull request #{number} is not {branch} from {merger.full_name}")
    if pr.draft:
        return run.refuse("draft", f"pull request #{number} is a draft")
    head = pr.head_sha
    proven: dict[str, str | None] = {}
    accepted = None if head is None else _accept(
        merger, head=head, pinned=pinned, fix_heads=fix_heads, base=default, proven=proven
    )
    if head is None or accepted is None:
        unread = summary.get(FIX_RECORDS_UNREAD_KEY) or []
        record = None if head is None else _head_record(
            merger, head=head, pinned=pinned, fix_heads=fix_heads, base=default, proven=proven,
            people=pr.people)
        person = None if head is None else _person_push(
            merger, head=head, pr=pr, lane=lane, pinned=pinned, fix_heads=fix_heads,
            base=default, proven=proven)
        if person is not None:
            return _superseded(run, number=number, head=head, was=pinned, person=person,
                               record=record)
        outcome = run.refuse(
            "head_moved",
            f"pull request #{number}'s head is {head}, not {pinned}, "
            "the head this workflow pushed, nor one of its CI-fix or conflict "
            "fix rounds' heads, nor a head the platform's CI fixer recorded "
            "for this pull request, nor a clean merge of the base into any of them"
            + (f"; and this step could not read {'; '.join(unread)}, so a "
               "round's head there was never a candidate" if unread else "")
            + ("" if record is None else _named(record)))
        if record is not None:
            summary["refusal"]["commit"] = record
        return outcome
    updates, pushed_by, others = accepted
    summary["head"] = head
    summary["updates"] = updates
    if pushed_by is not None:
        summary["head_pushed_by"] = pushed_by
    if others:
        summary[PURE_BASE_MERGES_KEY] = others
    if title_is_placeholder(pr.title):
        return run.refuse("title_placeholder",
                          "the pull request's title is the worker's placeholder")
    if slot is not None:
        # The slot's heartbeat: a holder -- an earlier attempt of this step,
        # or a waiter a release handed it to -- renews its lease on every
        # attempt, whatever this one goes on to read.
        slot.renew(updates=updates)

    def wait(code: str, message: str, pending: list[str]) -> ActionOutcome:
        waited = _ci_wait_age(ctx, head)
        if waited is not None:
            return run.refuse("checks_timeout",
                              f"CI has not settled in {int(waited // 60)} min, past "
                              f"{MERGE_CI_MAX_SECONDS // 3600} h: {message}")
        if code not in _IN_FLIGHT:
            red = run.reading[2] if run.reading is not None and run.reading[0] == head else []
            stuck = ci_stuck(own, head=head, pull_request=number, failed=red, now=utcnow())
            if stuck is not None:
                return run.hand_to_person(stuck)
        return run.wait(code, message, head=head, pull_request=number, pending=pending)

    if _queued_by_this_step(own):
        # An earlier attempt enqueued it (C3H). Open and unmerged at an
        # accepted head: the queue still has it, or took it out.
        return _in_queue(run, merger, number=number, head=head, base=default, wait=wait)

    # Mergeability BEFORE the checks (archived issue 1076): GitHub runs no checks on a
    # pull request that conflicts with its base, so waiting for them waits
    # out MERGE_CI_MAX_SECONDS for nothing. `mergeable` None (not computed
    # yet) is not a conflict: the checks are read, and the green path below
    # reads mergeability again before it merges.
    if conflicting(pr):
        return _conflicted(run, own, head=head, number=number, base=default,
                           fixable=branch is not None, fix_heads=fix_heads)

    # The checks, at the head this attempt acts at.
    required = merger.required_checks(pr.base_ref or "")
    checks = merger.checks_at(head, head_ref=pr.head_ref)
    summary["required_checks"] = sorted({c.context for c in required.checks})
    summary["required_checks_source"] = required.source
    # A base that requires the train's own `merge-train` (the runbook's
    # ruleset change, archived issue 3179): the train posts it only on a pull request it
    # boarded, and it boards only `ready` ones, which `_board` labels below.
    # With the train on, the gate leaves it out, so a green head reaches
    # `_board` instead of parking CI_PENDING on it forever. Every other
    # required check still gates; with the train off it is an ordinary one.
    # Read here only where it matters, so every other step reads the switch
    # where it always did, and a workspace train (TRAIN-WS) never does.
    switch: dict[str, Any] | None = None
    switch_read = False
    gated = list(required.checks)
    if (parse_merge_target(ctx.dispatch).merge_mode != mergetrain.TRAIN
            and any(c.context == REPOSITORY_TRAIN_CONTEXT for c in required.checks)):
        switch, switch_read = repository_train(merger, required, ctx=ctx, own=own,
                                               labels=pr.labels), True
        if switch is not None:
            gated = [c for c in required.checks if c.context != REPOSITORY_TRAIN_CONTEXT]
            checks = [c for c in checks if c.name != REPOSITORY_TRAIN_CONTEXT]
    pending: list[str] = []
    failed: list[str] = []
    #: None once a failing check is one no re-run replaces (`failing_run_ids`).
    failing_ids: set[int] | None = set()
    #: The runs of each check the decision judges, for `cancelled_since`.
    judged: list[list[dict[str, Any]]] = []
    if gated:
        read_pending, read_failed = latest_reading(
            {check.context: [c for c in checks if c.name == check.context
                             and (check.app_id is None or c.app_id == check.app_id)]
             for check in gated},
            REQUIRED_GREEN,
        )
        for check in gated:
            mine = [c.as_run() for c in checks if c.name == check.context
                    and (check.app_id is None or c.app_id == check.app_id)]
            judged.append(mine)
            state = required_check_state(mine)
            # Reported by nothing at all: failed once every Actions run at
            # the head has finished and one that failed ended without it
            # (archived issue 2999), so the round and the free re-run go to its failing jobs.
            jobs = None if mine else unreported_failure(checks)
            if jobs is not None:
                failed.append(unreported_label(check.context, jobs))
                ids = {job.run_id for job in jobs if job.run_id is not None}
                failing_ids = _with_failing(failing_ids, ids if len(ids) == len(jobs) else None)
                read_pending = [n for n in read_pending if n != check.context]
                read_failed = sorted({*read_failed, check.context})
            elif state == "pending":
                pending.append(check.context)
            elif state == "failed":
                failed.append(f"{check.context} ({required_check_label(mine)})")
                failing_ids = _with_failing(failing_ids, failing_run_ids(mine, REQUIRED_GREEN))
        run.reading = (head, read_pending, read_failed)
    else:
        # No protection, or protection that requires no check, or a plan that
        # has neither rulesets nor protection to read (`required.source`
        # `none_plan_limited_all_checks`): every check reported at the head
        # must be green, and there must be one. So too a base whose only
        # required check is `merge-train` with the train on (`gated` above).
        by_name: dict[str, list[CheckFacts]] = {}
        for check in checks:
            by_name.setdefault(check.name, []).append(check)
        run.reading = (head, *latest_reading(by_name, OTHER_TOLERATED))
        if not checks:
            return wait("no_checks",
                        f"{pr.base_ref} requires no check and none has reported at "
                        f"{head}; the merge needs at least one green check", [])
        pending, failed = judge_other_checks(checks)
        by_check: dict[tuple[str, int | None], list[dict[str, Any]]] = {}
        for check in checks:
            by_check.setdefault((check.name, check.app_id), []).append(check.as_run())
        for runs in by_check.values():
            failing_ids = _with_failing(failing_ids, failing_run_ids(runs, OTHER_TOLERATED))
        judged = list(by_check.values())
    if failed:
        return _red(run, own, head=head, failed=failed, failing_ids=failing_ids, wait=wait,
                    run_states=workflow_run_states(checks))
    if pending:
        since = cancelled_since(judged)
        if since is not None:
            waited = (utcnow() - since).total_seconds()
            summary["cancelled_since"] = since.isoformat()
            if waited > MERGE_CI_CANCELLED_MAX_SECONDS:
                return run.refuse("checks_cancelled",
                                  f"at {head} the only checks not green were cancelled "
                                  f"{int(waited // 60)} min ago and nothing re-ran them, past "
                                  f"{MERGE_CI_CANCELLED_MAX_SECONDS // 60} min: "
                                  + ", ".join(sorted(pending)))
        return wait("checks_pending", f"at {head}: " + ", ".join(sorted(pending)), pending)

    # Green at this step's own head. In a workspace that merges in trains
    # (TRAIN-WS) the step lands nothing itself: it registers the pull request
    # for the repository's train and parks, and takes no merge slot -- the
    # train coordinator is the repository's one merger. Everything above,
    # conflicts and fix rounds included, ran exactly as in direct mode.
    if parse_merge_target(ctx.dispatch).merge_mode == mergetrain.TRAIN:
        return _train(run, merger, title=pr.title, number=number, head=head, base=default)

    # Green, in a repository whose own merge train is on: the train is its
    # one merger. The step labels the pull request `ready` and parks; it
    # takes no slot and updates no branch (docs/merge-step.md "The
    # repository's merge train").
    if not switch_read:
        switch = repository_train(merger, required, ctx=ctx, own=own, labels=pr.labels)
    if switch is not None:
        return _board(run, merger, own, pr=pr, head=head, base=default, switch=switch)

    # Green: from here on this step updates and merges, which only the
    # holder of the repository's merge slot may do. Waiting is a park.
    if slot is not None and slot.held is None:
        taken = slot.acquire(updates=updates)
        if isinstance(taken, mergeslot.Waiting):
            return _slot_wait(run, taken, head=head, number=number, base=default)

    rereads = 0
    while pr.mergeable is None and rereads < MERGEABLE_REREADS:
        rereads += 1
        ctx.sleep(MERGEABLE_REREAD_SECONDS)
        pr = merger.pull_request(number)
    if pr.head_sha != head:
        # The accepted head is `head` now, so a person's refused merge of
        # the base onto it is theirs (archived issue 3601).
        person = None if pr.head_sha is None else _person_push(
            merger, head=pr.head_sha, pr=pr, lane=lane, pinned=head, fix_heads=fix_heads,
            base=default, proven=proven)
        if person is not None:
            return _superseded(run, number=number, head=pr.head_sha, was=head, person=person,
                               record=_head_record(merger, head=pr.head_sha, pinned=head,
                                                   fix_heads=fix_heads, base=default,
                                                   proven=proven, people=pr.people))
        return run.refuse("head_moved",
                          f"pull request #{number}'s head moved to {pr.head_sha} while its "
                          f"mergeability was read at {head}")
    if conflicting(pr):
        return _conflicted(run, own, head=head, number=number, base=default,
                           fixable=branch is not None, fix_heads=fix_heads)
    if pr.mergeable is None:
        return wait("mergeability_unknown",
                    f"GitHub had not computed mergeability after {MERGEABLE_REREADS} rereads", [])
    if pr.mergeable_state == "behind":
        return _update_branch(run, merger, number=number, head=head, updates=updates,
                              base=default, slot=slot, own=own, fixable=branch is not None,
                              fix_heads=fix_heads)

    # ---- §2.2 8: fencing and cancel, immediately before the call.
    if ctx.recheck():
        return cancelled(summary)
    lost = _slot_lost(run, slot, head=head, number=number, base=default, updates=updates)
    if lost is not None:
        return lost

    # ---- §5.3: the merge, squashed, pinned to the head the checks are green at.
    message = provenance(ctx, merger, number=number, pinned=head)
    summary["merge_called"] = True
    answer = merger.merge(number, sha=head, title=pr.title, message=message)
    if not answer.merged:
        detail = f": {answer.message}" if answer.message else ""
        if answer.status == 409:
            return run.refuse("head_moved", f"GitHub answered 409: the head is no longer {head}")
        if answer.status in (405, 422):
            if _MERGE_QUEUE.search(answer.message):
                # Answered, so nothing was merged: the base merges only
                # through its merge queue, and the enqueue is a different
                # call, not the merge sent again.
                summary.pop("merge_called")
                summary["merge_answered"] = {"status": answer.status, "message": answer.message}
                return _enqueue(run, merger, number=number, node_id=pr.node_id, head=head,
                                base=default, wait=wait)
            if _OUT_OF_DATE.search(answer.message):
                # Answered, so nothing was merged: the update row, which is a
                # different call, not the merge sent again.
                summary.pop("merge_called")
                summary["merge_answered"] = {"status": answer.status, "message": answer.message}
                return _update_branch(run, merger, number=number, head=head, updates=updates,
                                      base=default, slot=slot, own=own,
                                      fixable=branch is not None, fix_heads=fix_heads)
            if _CONFLICT.search(answer.message):
                # Answered, so nothing was merged: a conflict GitHub found at
                # merge time is handed to a conflict fix round, as one read
                # from `mergeable` is.
                summary.pop("merge_called")
                summary["merge_answered"] = {"status": answer.status, "message": answer.message}
                return _conflicted(run, own, head=head, number=number, base=default,
                                   fixable=branch is not None, fix_heads=fix_heads,
                                   detail=f"GitHub refused the merge ({answer.status}){detail}")
            return run.refuse("protection_refused",
                              f"GitHub's branch protection refused the merge "
                              f"({answer.status}){detail}")
        if answer.status in (401, 403, 404):
            return run.refuse("token_lacks_rights",
                              f"GitHub refused the merge ({answer.status}){detail}")
        return refusal(summary, EndCause.MERGE_FAILED, "forge_refused",
                       f"the merge call answered {answer.status}{detail}")
    summary["merged_by_this_task"] = True
    summary["merge_commit"] = answer.sha

    # ---- §5.4: the record, then the issues. The merge stands whatever these
    # answer; each failure is recorded, never raised.
    _record(summary, merger, number, message)
    _close_issues(run, merger, number)
    _delete_head_branch(summary, merger, pr, head=head, branch=branch, default=default)
    return _outcome(TaskState.SUCCEEDED, None, summary, "")


def _train(run: _Run, merger: ForgeMerger, *, title: str, number: int, head: str,
           base: str) -> ActionOutcome:
    """Register the pull request for the repository's merge train, then park.

    Behind the fencing and cancel recheck, as every write is: a superseded
    attempt registers nothing (invariant 5). An entry the train EJECTED ends
    the step `train_ejected`, with the train's reason; any other state parks
    on `TRAIN_WAITING` until the coordinator marks the park or the fallback
    instant passes. A RETURNED entry, or one at an older head, is queued
    again by `mergetrain.register_entry`, keeping its place.
    """
    ctx, summary = run.ctx, run.summary
    trains = ctx.merge_trains
    if trains is None:
        return run.refuse("merge_train_unavailable",
                          "this step merges through the repository's merge train, and the "
                          "worker was given no train store to register it in")
    if ctx.recheck():
        return cancelled(summary)
    entry = trains.register({
        "task_id": ctx.task_id,
        "repository": merger.full_name,
        "repository_url": ctx.repository_url or "",
        "base": base,
        "number": number,
        "head": head,
        "title": title,
        "message": provenance(ctx, merger, number=number, pinned=head),
    })
    state = str(entry.get("state") or mergetrain.QUEUED)
    summary["merge_train"] = {"entry": entry.get("entry_id"), "state": state,
                              "train": entry.get("train_id")}
    if state == mergetrain.EJECTED:
        reason = str(entry.get("reason") or "no reason recorded")
        detail = str(entry.get("detail") or "")
        return run.refuse("train_ejected",
                          f"pull request #{number} was ejected from {base}'s merge train at "
                          f"{head}: {reason}" + (f": {detail}" if detail else ""))
    return run.wait(mergetrain.TRAIN_WAITING,
                    f"pull request #{number} is {state} in {base}'s merge train at {head}",
                    head=head, pull_request=number, pending=[])


def repository_train(merger: ForgeMerger, required: RequiredChecks, *,
                     ctx: ActionContext | None = None, own: Mapping[str, Any] | None = None,
                     labels: tuple[str, ...] = ()) -> dict[str, Any] | None:
    """The repository's merge train switch, read as merge-train.sh reads it;
    None when the train is off.

    `vars.MERGE_TRAIN` exactly `on` is on; unset or anything else is off.
    A token without *Variables: Read* (401/403) cannot see the variable --
    the merge App is not granted it -- and an unreadable switch the step has
    seen on must not read as off: GitHub refused the direct merge 403 into a
    base whose train was on (issue 16). The train is then on when

      * the base requires the train's own `merge-train` status -- the
        runbook's ruleset change -- because a direct merge into such a base
        is refused whatever the variable says (`required_check`);
      * this step's own last park, in `own`, was on the repository's train
        (`_on_repository_train`): it boarded on a switch it read on
        (`own_train_park`);
      * the pull request already carries `REPOSITORY_TRAIN_LABEL`, the
        train's boarding label `_board` writes (`ready_label`).

    With none of these it is off, as before: the variable read always 403s
    for the App, so an unprotected or private plan-limited base with no
    such evidence still merges directly.
    """
    try:
        value = merger.repository_variable(REPOSITORY_TRAIN_VARIABLE)
    except forge_mod.ForgeAnswered as exc:
        if getattr(exc, "status", None) not in (401, 403):
            raise
        if any(c.context == REPOSITORY_TRAIN_CONTEXT for c in required.checks):
            return {"switch": "unreadable", "on_by": "required_check"}
        if ctx is not None and own is not None and _on_repository_train(ctx, own):
            return {"switch": "unreadable", "on_by": "own_train_park"}
        if REPOSITORY_TRAIN_LABEL in labels:
            return {"switch": "unreadable", "on_by": "ready_label"}
        return None
    if value != REPOSITORY_TRAIN_ON:
        return None
    return {"switch": value, "on_by": "variable"}


def _on_repository_train(ctx: ActionContext, own: Mapping[str, Any], *,
                         head: str | None = None) -> bool:
    """Whether this step's last park was on the repository's merge train
    (at `head`, when named): `TRAIN_WAITING` -- the train park lifecycle and
    swarm-api already keep off the CI clock -- in a step whose signed target
    is not a workspace train (TRAIN-WS, `_train`). The record is
    tenant-writable: a forged one can at worst refuse `train_ejected`, or
    credit this step with a merge GitHub already shows."""
    if parse_merge_target(ctx.dispatch).merge_mode == mergetrain.TRAIN:
        return False
    wait = _mapping(_mapping(own.get("metadata")).get(MERGE_WAIT_METADATA_KEY))
    if wait.get("code") != mergetrain.TRAIN_WAITING:
        return False
    return head is None or wait.get("head") == head


def _reboarded(ctx: ActionContext, own: Mapping[str, Any], *, head: str) -> bool:
    """Whether this step's last park at `head` came after its one free
    re-board there (`TRAIN_REBOARDED` in its `pending`, archived issue 3313), in a step
    whose signed target is not a workspace train. The record is
    tenant-writable: a forged one can at worst skip the re-board."""
    if parse_merge_target(ctx.dispatch).merge_mode == mergetrain.TRAIN:
        return False
    wait = _mapping(_mapping(own.get("metadata")).get(MERGE_WAIT_METADATA_KEY))
    pending = wait.get("pending")
    return (wait.get("head") == head and isinstance(pending, list)
            and TRAIN_REBOARDED in pending)


def train_ejection_failed(body: str | None) -> list[str]:
    """The failing jobs the merge train's ejection comment names, in its order
    (`merge-train.sh eject_pr`: `- [name](url)`); [] for any other comment."""
    if not body or not body.startswith(REPOSITORY_TRAIN_EJECTED):
        return []
    names: list[str] = []
    for line in body.splitlines():
        matched = _EJECTION_FAILED.match(line)
        name = (matched.group("link") or matched.group("named")).strip() if matched else ""
        if name and name not in names:
            names.append(name[:200])
    return names[:20]


def _board(run: _Run, merger: ForgeMerger, own: Mapping[str, Any], *, pr: PullRequestFacts,
           head: str, base: str, switch: Mapping[str, Any]) -> ActionOutcome:
    """Board the repository's merge train: label `ready`, then park.

    Green at `head` with the review's MERGE, so the pull request is what the
    train boards (`merge-train.sh select`). Already `ready`: park again. A
    conflict or a red check at the head never reaches here: the gate above
    sends it to its fix round first, and a round's new head is labelled
    afresh.

    Not `ready` though this step parked on the train at this same head: a
    person took `ready` off, the train ejected it, or auto-merge.yml's gate
    took `ready` off. Who removed it, the issue timeline's latest `unlabeled`
    event for `ready` says (`ready_removal`, archived issue 3602); which of the platform's
    two, the comment `GitHubMerger.train_ejection` answers says: only one
    that begins `REPOSITORY_TRAIN_EJECTED` is the train's.

      * A person's removal -- the actor is a `User` -- is their decision, not
        a defect: refused `READY_REMOVED_BY_PERSON` at once, naming them and
        quoting their latest comment, which failure-review skips. Both
        platform removers use the workflow's token, so their actor is a Bot.
        A pull request carrying `review-not-yet` is not one: the platform's
        own NOT_YET path (`_hold_not_yet`) removed `ready`, possibly under a
        person's forge token. With no such event, a Bot's, or a timeline
        read that fails (recorded as `removal_unread`), the comments decide
        as below.
      * The gate's removal is a refusal at once, `train_ejected`, with the
        gate's comment: what it refused does not change by waiting. Except
        at a head this step's own conflict fix round pushed (issue 381):
        the round's push is what made the gate remove it, so the step labels
        `ready` again there, once, or parks for a person
        (`_own_fix_ready_lost`). Not when the timeline read failed
        (`removal_unread`): a person's removal cannot be ruled out, so it is
        refused `train_ejected` as before.
      * The train's ejection gets the path a red head gets (archived issue 3313). The head
        is green here -- its own checks were read green above -- so a train
        run of main plus this pull request alone that failed is often a
        flake (archived pull request 3212: two ladder tests timed out at vitest's 30 s on a
        loaded shard). The FIRST ejection at a head is labelled `ready`
        again, once, and parks `TRAIN_WAITING` with `TRAIN_REBOARDED`
        recorded at the head; the SECOND is a CI-fix round's
        (`_train_round`); only after it, or with no round to ask for, is it
        refused `train_ejected` with the train's reason. One re-board per
        head, so a change the train keeps ejecting cannot loop.

    Every label is behind the fencing and cancel recheck, as every forge
    write is: a superseded attempt labels nothing (invariant 5). Every park
    -- `TRAIN_WAITING` off the CI clock, waking on the fallback instant, or
    the round's -- holds no lease, capacity or merge slot (invariant 1). The
    wait record is tenant-writable: a forged one can at worst re-label once
    or refuse.
    """
    ctx, summary = run.ctx, run.summary
    number = pr.number
    record: dict[str, Any] = {**switch, "head": head, "label": REPOSITORY_TRAIN_LABEL}
    summary["repository_train"] = record
    reboarded = _reboarded(ctx, own, head=head)
    relabelled = _own_fix_relabelled(ctx, own, head=head)
    skips = None
    if REPOSITORY_TRAIN_LABEL in pr.labels:
        record["labelled"] = False
        # Already `ready` and still here: the train may be passing over it
        # for a reason that will not clear by itself (a red check the gate
        # above does not hold it for, a conflict GitHub has not reported to
        # the step yet). The train said so on the pull request; the waiting
        # line carries it. A read that fails leaves the plain line.
        try:
            skips = merger.train_skip(number, head)
        except forge_mod.ForgeError as exc:
            record["skip_unread"] = type(exc).__name__
        if skips:
            record["skips"] = skips
    elif reboarded or _on_repository_train(ctx, own, head=head):
        # Who took `ready` off, from the timeline (archived issue 3602). A read that fails
        # is recorded and the comments decide, as before.
        removal = None
        try:
            removal = merger.ready_removal(number)
        except forge_mod.ForgeError as exc:
            record["removal_unread"] = type(exc).__name__
        if (removal is not None and removal.actor_type == "User"
                and REVIEW_NOT_YET_LABEL not in pr.labels):
            record["removed_by"] = removal.actor
            quoted = (ctx.scrub(removal.said.strip())[:1000] if removal.said
                      and removal.said.strip() else "they left no comment")
            return run.refuse(READY_REMOVED_BY_PERSON,
                              f"pull request #{number} lost `{REPOSITORY_TRAIN_LABEL}` while it "
                              f"waited in {base}'s merge train at {head}, because "
                              f"{removal.actor} removed it: {quoted}")
        why = merger.train_ejection(number)
        said = why.strip()[:1000] if why else "no comment on it says why"
        message = (f"pull request #{number} lost `{REPOSITORY_TRAIN_LABEL}` while it waited in "
                   f"{base}'s merge train at {head}: {said}")
        if not why or not why.startswith(REPOSITORY_TRAIN_EJECTED):
            # Not the train's ejection. At a head this step's own conflict
            # fix pushed, the gate's removal is the step's own doing (issue
            # 381): labelled again, or a person's; anywhere else, as before.
            # A timeline read that failed cannot rule out a person's removal:
            # never relabel over it, refuse as before.
            round_task = (None if "removal_unread" in record
                          else _own_conflict_fix(run, own))
            if round_task is not None:
                return _own_fix_ready_lost(run, merger, pr=pr, head=head, base=base,
                                           switch=switch, round_task=round_task, said=said,
                                           relabelled=relabelled, reboarded=reboarded)
            return run.refuse("train_ejected", message)
        record["ejection"] = said
        if reboarded:
            return _train_round(run, own, number=number, head=head, message=message,
                                failed=train_ejection_failed(why))
        if ctx.recheck():
            return cancelled(summary)
        merger.add_label(number, REPOSITORY_TRAIN_LABEL)
        record.update(labelled=True, reboarded=True)
        return run.wait(mergetrain.TRAIN_WAITING,
                        f"pull request #{number} was ejected from {base}'s merge train at "
                        f"{head}, green there, and is `{REPOSITORY_TRAIN_LABEL}` again: its one "
                        "re-board at this head" + _switch_unread(switch, base),
                        head=head, pull_request=number, pending=[TRAIN_REBOARDED])
    else:
        if ctx.recheck():
            return cancelled(summary)
        merger.add_label(number, REPOSITORY_TRAIN_LABEL)
        record["labelled"] = True
    return run.wait(mergetrain.TRAIN_WAITING,
                    f"pull request #{number} is `{REPOSITORY_TRAIN_LABEL}` for {base}'s merge "
                    f"train at {head}" + (f"; the train skips it: {skips}" if skips else "")
                    + _switch_unread(switch, base),
                    head=head, pull_request=number,
                    pending=([TRAIN_REBOARDED] if reboarded else [])
                    + ([OWN_FIX_RELABELLED] if relabelled else []))


def _own_conflict_fix(run: _Run, own: Mapping[str, Any]) -> str | None:
    """The conflict fix round task of this step that pushed the head this
    attempt acts at, or None (issue 381).

    `head_pushed_by` is `_accept`'s answer: the round whose verified pushed
    head (`_fix_round_heads`, `_recorded_fix_heads`: the round task's own
    signed record, never the tenant-writable `merge_fix` entry) is the live
    head itself, or reaches it only through clean merges of the default
    branch. It is this step's own conflict fix when this step's
    `merge_fix.conflict_rounds` names that task. A CI-fix, pick-fix or
    PR-side fixer's head, the opener's, or any head anyone else moved is not.
    """
    pushed_by = _task_id(run.summary.get("head_pushed_by"))
    if pushed_by is None:
        return None
    for entry in _fix_rounds(own, CONFLICT_ROUNDS_KEY):
        if _task_id(entry.get("task_id")) == pushed_by:
            return pushed_by
    return None


def _own_fix_relabelled(ctx: ActionContext, own: Mapping[str, Any], *, head: str) -> bool:
    """Whether this step's last park was on the repository's train at `head`
    after it put `ready` back there for its own conflict fix
    (`OWN_FIX_RELABELLED`), and no person said "I'm ready" since the wait
    began (`_wait_restarts`): their return re-arms the one re-label."""
    if not _on_repository_train(ctx, own, head=head):
        return False
    metadata = _mapping(own.get("metadata"))
    wait = _mapping(metadata.get(MERGE_WAIT_METADATA_KEY))
    pending = wait.get("pending")
    return (isinstance(pending, list) and OWN_FIX_RELABELLED in pending
            and not _wait_restarts(metadata, wait, head))


def _own_fix_ready_lost(run: _Run, merger: ForgeMerger, *, pr: PullRequestFacts, head: str,
                        base: str, switch: Mapping[str, Any], round_task: str, said: str,
                        relabelled: bool, reboarded: bool) -> ActionOutcome:
    """`ready` lost at a head this step's own conflict fix round pushed (issue 381).

    The round merged the default branch in and pushed; that push moved the
    pull request's head, so auto-merge.yml's gate took `ready` off ("this
    pull request's head changed after the label was applied"). The step
    caused it, so it is never reported as an ejection from the train. The
    re-check a conflict fix's head needs has already passed by the time
    `_board` runs: the review's verdict and owner holds were read again, the
    head was accepted as the round's (`_accept`), and it is conflict-free and
    green on the base's required checks at this head. Then:

      * the review said MERGE and the step has not re-labelled this head yet:
        behind the fencing and cancel recheck, `ready` again, and back to
        `TRAIN_WAITING` with `OWN_FIX_RELABELLED` recorded at the head;
      * no MERGE verdict to label on (a step with no review, or a skipped
        one), or `ready` lost again at a head it already re-labelled: a
        person's, parked HUMAN_REQUIRED with the reason (`park_for_person`,
        `OWN_FIX_READY_LOST`), never FAILED with the pull request left
        unlabelled. One re-label per head, so it cannot loop.

    Every park holds no lease, capacity or merge slot (invariant 1); a
    superseded attempt labels nothing (invariant 5).
    """
    ctx, summary = run.ctx, run.summary
    number = pr.number
    record = summary["repository_train"]
    record["own_conflict_fix"] = round_task
    lost = (f"pull request #{number} lost `{REPOSITORY_TRAIN_LABEL}` at {head}, the head this "
            f"step's own conflict fix round ({round_task}) pushed, because auto-merge.yml's "
            f"gate saw that push: {said}")
    verdict = summary.get("verdict")
    why_not = None
    if verdict != "MERGE":
        why_not = (f"the step labels it only on the review's MERGE, and the verdict here is "
                   f"{verdict or 'none (this step read no review)'}")
    elif relabelled:
        why_not = (f"the step already labelled it `{REPOSITORY_TRAIN_LABEL}` again once at this "
                   "head and it was removed again")
    if why_not is not None:
        record["labelled"] = False
        return run.park_for_person(
            {"why": OWN_FIX_READY_LOST, "head": head, "pull_request": number,
             "conflict_fix_task": round_task},
            f"{lost}; {why_not}, so a person decides: label it `{REPOSITORY_TRAIN_LABEL}` for "
            f"{base}'s merge train, or say what must change, then press Ready")
    if ctx.recheck():
        return cancelled(summary)
    merger.add_label(number, REPOSITORY_TRAIN_LABEL)
    record["labelled"] = True
    return run.wait(mergetrain.TRAIN_WAITING,
                    f"pull request #{number} is `{REPOSITORY_TRAIN_LABEL}` again for {base}'s "
                    f"merge train at {head}, the head this step's own conflict fix round "
                    f"({round_task}) pushed, green there with the review's MERGE; auto-merge.yml's "
                    f"gate had removed the label for that push: {said}"
                    + _switch_unread(switch, base),
                    head=head, pull_request=number,
                    pending=([TRAIN_REBOARDED] if reboarded else []) + [OWN_FIX_RELABELLED])


#: What made `repository_train` treat an unreadable switch as on, as a park says it.
_SWITCH_EVIDENCE = {
    "own_train_park": "this step's last park was on the repository's merge train",
    "ready_label": f"the pull request already carries `{REPOSITORY_TRAIN_LABEL}`",
}


def _switch_unread(switch: Mapping[str, Any], base: str) -> str:
    """The park's word on a merge-train switch the step could not read (epic issue 21).

    Empty unless `repository_train` read the variable 401/403 and treated
    the train as on from this step's own evidence: the operator then reads
    why the step did not merge directly, and what makes the switch
    readable. A base that requires `merge-train` (`required_check`) or a
    variable read `on` parks as it always did."""
    evidence = _SWITCH_EVIDENCE.get(str(switch.get("on_by")))
    if switch.get("switch") != "unreadable" or evidence is None:
        return ""
    return (f"; the merge-train switch (vars.{REPOSITORY_TRAIN_VARIABLE}) could not be read "
            f"(401/403), and the step treats the train as on because {evidence}; granting "
            "the merge App 'Variables: Read', or requiring the "
            f"`{REPOSITORY_TRAIN_CONTEXT}` check in {base}'s ruleset, makes it readable")


def _train_round(run: _Run, own: Mapping[str, Any], *, number: int, head: str, message: str,
                 failed: list[str]) -> ActionOutcome:
    """The merge train ejected a green `head` again after the step's re-board
    there (archived issue 3313): a CI-fix round's, or `train_ejected`.

    As `_red` reads a red head's round: with a round asked and left, park
    `TRAIN_FIX_PENDING` naming the train run's failing jobs (`failed`), which
    swarm-api's merge wake tick submits the round with; a round claimed at
    this head and not ended parks `CI_FIX_RUNNING`. A round that ended at
    this head -- it found nothing to change, was refused, or was never run --
    or no round to ask for refuses. A round that moved the head reaches
    `_board` at its new head, which is labelled afresh. Every park keeps
    `TRAIN_REBOARDED`, so the next wake reads the same head's re-board, and
    is bounded by MERGE_CI_MAX_SECONDS.
    """
    rounds = _fix_rounds(own)
    last = rounds[-1] if rounds else {}

    def wait(code: str, why: str) -> ActionOutcome:
        waited = _ci_wait_age(run.ctx, head)
        if waited is not None:
            return run.refuse("train_ejected",
                              f"{message}; after one re-board, {why}, and the step has waited "
                              f"{int(waited // 60)} min, past {MERGE_CI_MAX_SECONDS // 3600} h")
        return run.wait(code, f"{message}; after one re-board, {why}", head=head,
                        pull_request=number, pending=[TRAIN_REBOARDED], failed=failed)

    if rounds and last.get("head") == head:
        n = last.get("round")
        error = last.get("error")
        if error:
            return run.refuse("train_ejected",
                              f"{message}; after one re-board and after CI fix round {n}, "
                              f"which was not run: {str(error)[:300]}")
        task_id = _task_id(last.get("task_id"))
        if task_id is None:
            return wait(CI_FIX_RUNNING, f"CI fix round {n} is being submitted")
        running = _round_running(run.ctx, task_id)
        if running is not None:
            return wait(CI_FIX_RUNNING, f"CI fix round {n} ({task_id}) {running}")
        return run.refuse("train_ejected",
                          f"{message}; after one re-board and after CI fix round {n} "
                          f"({task_id}) ended at this head")
    asked = _rounds_asked(own)
    if len(rounds) < asked:
        return wait(TRAIN_FIX_PENDING, f"CI fix round {len(rounds) + 1} of {asked} is due")
    return run.refuse("train_ejected",
                      f"{message}; after one re-board"
                      + (f" and {len(rounds)} CI fix round(s), all this step asked for"
                         if asked else ", and this step asked for no CI fix round"))


def repository_train_provenance(ctx: ActionContext, merger: ForgeMerger, *, number: int,
                                head: str, base: str) -> str:
    """The pull request comment for a merge the repository's train made. No attribution."""
    return "\n".join([
        f"Merged by SwarmCloud task {ctx.task_id} (workflow {ctx.workflow_id}, "
        f"attempt {ctx.attempt_id}) into {merger.full_name}#{number},",
        f"through {base}'s merge train, which this task boarded by labelling it "
        f"`{REPOSITORY_TRAIN_LABEL}` at {head}, the head the train squashed after its checks "
        f"were green on {base} with this change on it.",
    ])


def _landed_by_train(ctx: ActionContext, own: Mapping[str, Any], *,
                     head: str) -> Mapping[str, Any] | None:
    """This step's entry, when its last park was on the train and the train
    recorded it LANDED at `head`; None otherwise (then a merged pull request
    is `already_merged`, as before). The entry is tenant-writable: a forged
    one can at worst credit this step with a merge GitHub already shows."""
    wait = _mapping(_mapping(own.get("metadata")).get(MERGE_WAIT_METADATA_KEY))
    if wait.get("code") != mergetrain.TRAIN_WAITING or ctx.merge_trains is None:
        return None
    entry = ctx.merge_trains.peek(ctx.task_id)
    if entry is None or entry.get("state") != mergetrain.LANDED or entry.get("head") != head:
        return None
    return entry


def train_provenance(ctx: ActionContext, merger: ForgeMerger, *, number: int, head: str,
                     base: str, train: Any) -> str:
    """The pull request comment for a merge the train made (§5.4). No attribution."""
    return "\n".join([
        f"Merged by SwarmCloud task {ctx.task_id} (workflow {ctx.workflow_id}, "
        f"attempt {ctx.attempt_id}) into {merger.full_name}#{number},",
        f"through {base}'s merge train{f' {train}' if train else ''}, squashed at {head}, "
        "the head this task registered, after the base's required checks were green on "
        "the train's composed head.",
    ])


def _record(summary: dict[str, Any], merger: ForgeMerger, number: int, message: str) -> None:
    """The comment naming the task that merged the pull request, and the owner
    questions still open (archived issue 2070); a failure is recorded."""
    rows = summary.get("open_questions")
    if isinstance(rows, list) and rows:
        message = message + "\n".join(open_questions_lines(rows))
    past = summary.get(ADVISORY_MERGED_PAST_KEY)
    if isinstance(past, list) and past:
        message = message + "\n".join(advisory_lines(past))
    try:
        summary["recorded_on_pull_request"] = merger.comment(number, message)
    except forge_mod.ForgeError as exc:
        summary["recorded_on_pull_request"] = False
        summary["recorded_on_pull_request_reason"] = str(exc)[:300]


#: The merge record's key: whether the pull request's head branch is gone
#: after the merge (deleted by this step, or already gone).
BRANCH_DELETED_KEY = "branch_deleted"
#: The merge record's key: what the step did with the head branch and why
#: (`_delete_head_branch`). `outcome` "failed" is retried by swarm-api's
#: hand-off branch sweep (`swarm_api.handoffbranches`) once the workflow ends.
BRANCH_CLEANUP_KEY = "branch_cleanup"
#: The prefix of a branch the owner keeps: never deleted.
KEEP_BRANCH_PREFIX = "keep/"


def _delete_head_branch(summary: dict[str, Any], merger: ForgeMerger, pr: PullRequestFacts, *,
                        head: str | None, branch: str | None, default: str | None) -> None:
    """After a merge, delete the pull request's head branch under the owner's
    rule (2026-11-02): only a branch the platform created (the workflow's own
    `swarm/<task>` branch, in this repository), only while its head is still
    the merged commit (nothing pushed after the merge), never the default
    branch, a protected branch, a `keep/` branch or one another open pull
    request is from. A branch already gone (GitHub's auto-delete) counts as
    deleted. The merge stands whatever this answers: a failure is recorded
    as `outcome` "failed", for swarm-api's hand-off branch sweep to retry,
    never raised."""
    name = pr.head_ref
    record: dict[str, Any] = {"branch": name, "head": head}
    summary[BRANCH_CLEANUP_KEY] = record
    summary[BRANCH_DELETED_KEY] = False

    def kept(reason: str) -> None:
        record.update(outcome="kept", reason=reason)

    if name is None or branch is None or name != branch:
        return kept("not_platform_branch")
    if pr.head_repo is None or pr.head_repo.lower() != (pr.base_repo or "").lower():
        return kept("not_platform_branch")
    if name == default or name.startswith(KEEP_BRANCH_PREFIX):
        return kept("kept_branch")
    if head is None:
        return kept("head_unknown")
    try:
        facts = merger.branch_facts(name)
        if facts is None:
            summary[BRANCH_DELETED_KEY] = True
            record["outcome"] = "already_deleted"
            return None
        if facts.protected:
            return kept("protected")
        if facts.sha != head:
            record["branch_head"] = facts.sha
            return kept("head_moved")
        if merger.open_pulls_from(name) > 0:
            return kept("open_pull_request")
        deleted = merger.delete_branch(name)
    except forge_mod.ForgeError as exc:
        record.update(outcome="failed", reason=str(exc)[:300])
        return None
    except Exception as exc:  # noqa: BLE001 - the merge stands; the type is enough
        record.update(outcome="failed", reason=type(exc).__name__)
        return None
    summary[BRANCH_DELETED_KEY] = True
    record["outcome"] = "deleted" if deleted else "already_deleted"
    return None


# ---------------------------------------------------------------------------
# A base that merges only through a merge queue (lane C3H)
# ---------------------------------------------------------------------------


def _queued_by_this_step(own: Mapping[str, Any]) -> bool:
    """Whether this step's last park was in the merge queue.

    `merge_wait.code` on the step's own document, written by the fenced park.
    The document is tenant-writable, so a forged code can at worst make the
    step read the queue and refuse `merge_dequeued`, which changes nothing on
    the forge -- `_ci_wait_age`'s rule.
    """
    wait = _mapping(_mapping(own.get("metadata")).get(MERGE_WAIT_METADATA_KEY))
    return wait.get("code") == MERGE_QUEUED


def _queued_wait(run: _Run, state: QueueFacts, *, number: int, head: str, base: str,
                 wait: Any) -> ActionOutcome:
    run.summary["merge_queued"] = state.record(head)
    where = f" at position {state.position}" if state.position is not None else ""
    return wait(MERGE_QUEUED,
                f"pull request #{number} is in {base}'s merge queue{where} at {head} "
                f"(entry {state.entry or 'unnamed'}, {state.state or 'state unknown'})", [])


def _enqueue(run: _Run, merger: ForgeMerger, *, number: int, node_id: str | None, head: str,
             base: str, wait: Any) -> ActionOutcome:
    """GitHub's merge queue takes the pull request at `head`; then park on it.

    Behind the same fencing recheck as the merge: a superseded worker
    enqueues nothing (invariant 5). A refusal from GitHub is read against the
    queue once -- a lost answer, an operator or auto-merge may have queued it
    first -- and is `merge_queue_refused` only when it is not there.
    """
    ctx, summary = run.ctx, run.summary
    if node_id is None:
        return run.refuse("merge_queue_refused",
                          f"{base} merges through a merge queue, and GitHub gave no id for "
                          f"pull request #{number} to enqueue it by")
    if ctx.recheck():
        return cancelled(summary)
    answer = merger.enqueue(number, node_id=node_id, expected_head_sha=head)
    state = answer.entry
    if not answer.enqueued or state is None:
        state = merger.queue_state(number)
        if not state.queued:
            return run.refuse("merge_queue_refused",
                              f"{base} merges through a merge queue, and GitHub refused to "
                              f"add pull request #{number} to it: {answer.message}")
    return _queued_wait(run, state, number=number, head=head, base=base, wait=wait)


def _in_queue(run: _Run, merger: ForgeMerger, *, number: int, head: str, base: str,
              wait: Any) -> ActionOutcome:
    """The wake of a queued park: still queued parks again; out of the queue
    unmerged refuses with GitHub's reason, and is never enqueued again -- a
    merge group that failed would fail again."""
    state = merger.queue_state(number)
    if state.queued:
        return _queued_wait(run, state, number=number, head=head, base=base, wait=wait)
    return run.refuse("merge_dequeued",
                      f"pull request #{number} left {base}'s merge queue unmerged: "
                      f"{state.removed_reason or 'GitHub recorded no reason'}")


def queued_provenance(ctx: ActionContext, merger: ForgeMerger, *, number: int,
                      head: str | None, base: str) -> str:
    """The pull request comment for a merge the queue made (§5.4). No attribution."""
    return "\n".join([
        f"Merged by SwarmCloud task {ctx.task_id} (workflow {ctx.workflow_id}, "
        f"attempt {ctx.attempt_id}) into {merger.full_name}#{number},",
        f"through {base}'s merge queue, which this task enqueued at {head}, the head "
        "the workflow pushed or GitHub's update of it onto the base, with every "
        "required check green there.",
    ])


def _updates_onto(merger: ForgeMerger, *, head: str, pushed: str, base: str,
                  proven: dict[str, str | None] | None = None
                  ) -> tuple[int, list[dict[str, Any]]] | None:
    """How many base merges lead from `pushed` to `head`, and the record of
    each GitHub did not commit, or None.

    The first-parent walk (docs/merge-step.md "Revised 2026-10-06" §1): from
    the live head, each step down must be a two-parent commit whose second
    parent is already on `base`, and either GitHub itself committed and
    signed it or its tree is the clean merge of its two parents
    (`_merge_impurity`; the owner 2026-10-26, F05 of archived issue 2379). Its first parent is
    the next step. It must reach `pushed` within MERGE_MAX_HEAD_UPDATES
    steps. A fact about GitHub, never about the tenant-writable task
    document, so a lost attempt's update is re-derived here and a forged
    count changes nothing. Anything else is `head_moved`. `proven` caches
    `_merge_impurity` by commit across the candidates `_accept` walks.
    """
    proven = {} if proven is None else proven
    steps = 0
    others: list[dict[str, Any]] = []
    while head != pushed:
        if steps >= MERGE_MAX_HEAD_UPDATES:
            return None
        try:
            commit = merger.commit(head)
            if len(commit.parents) != 2:
                return None
            if not merger.on_base(base, commit.parents[1]):
                return None
            if not commit.by_github:
                if commit.sha not in proven:
                    proven[commit.sha] = _merge_impurity(merger, commit)
                if proven[commit.sha] is not None:
                    return None
                others.append(_commit_record(commit))
        except forge_mod.ForgeAnswered as exc:
            # A commit or comparison GitHub does not have is not an update.
            if getattr(exc, "status", None) in (404, 422):
                return None
            raise
        head = commit.parents[0]
        steps += 1
    return steps, others


def _person_pusher(commit: CommitFacts, pr: PullRequestFacts,
                   lane: Callable[[str], bool] | None = None, *,
                   refused_merge_onto_accepted: bool = False) -> str | None:
    """The login of the person on `pr` who made `commit`, or None (archived issue 2505).

    A person's push is a commit that the platform did not make -- not under
    one of its own committer addresses, nor ending with the worker's line --
    and that GitHub links to a `User` account which is the pull request's
    author or one of its assignees. GitHub commits a web-UI edit itself, so
    for those the person is the commit's author. Anyone else is an unknown
    branch-mate, and their head is `head_moved` as before.

    It is a one-parent commit, or (archived issue 3601) a two-parent merge of the base
    the caller found `refused_merge_onto_accepted`: its first parent is a
    head `_accept` takes, its second is on the base, GitHub did not commit
    it, and `_merge_impurity` refused it. That is a person's hand
    resolution of a conflict on top of the step's own head -- the owner
    merged main into six train-parked pull requests so on 2026-11-06 at
    23:25Z, each refused 'both parents change <path>' -- and so their
    content, as archived issue 2505 means. A clean merge is accepted and merged before
    this is asked; any other merge, and every commit of three or more
    parents, names nobody.

    One worker commit is a person's push: one whose line names a task
    `lane` says is a plain lane a person dispatched onto this pull
    request's branch (`_person_lane`; the recurrence of 2026-11-05, cdcbd71,
    the owner's `publish_to_pr` lane applying their own pick). The worker
    publishes as that person (archived issue 765), so the person is still the committer
    GitHub links, held to the pull request's people as any other push is.
    """
    if len(commit.parents) > 2 or (len(commit.parents) == 2
                                   and not refused_merge_onto_accepted):
        return None
    if commit.by_worker and (lane is None or commit.worker_task is None
                             or not lane(commit.worker_task)):
        return None
    email = (commit.committer_email or "").lower()
    if email in PLATFORM_COMMITTER_EMAILS:
        return None
    login = commit.author_login if email == GITHUB_COMMITTER_EMAIL else commit.committer_login
    if login is None:
        return None
    people = {p.lower() for p in pr.people}
    return login if login.lower() in people else None


def _person_push(merger: ForgeMerger, *, head: str, pr: PullRequestFacts,
                 lane: Callable[[str], bool] | None = None, pinned: str,
                 fix_heads: list[tuple[str, str]], base: str,
                 proven: dict[str, str | None] | None = None) -> str | None:
    """`_person_pusher` of the commit at `head`, read best-effort: a read that
    fails names nobody, and the refusal stays `head_moved`.

    For a two-parent commit it first reads what `_person_pusher` takes as
    given (archived issue 3601): whether its first parent is a head `_accept` takes from
    `pinned` and `fix_heads`, its second is on `base`, and, GitHub not
    having committed it, `_merge_impurity` refused it (through `proven`,
    the walk's cache, so no tree is proved twice)."""
    proven = {} if proven is None else proven
    try:
        commit = merger.commit(head)
        refused = False
        if len(commit.parents) == 2 and not commit.by_github:
            first, second = commit.parents
            if (_accept(merger, head=first, pinned=pinned, fix_heads=fix_heads, base=base,
                        proven=proven) is not None
                    and merger.on_base(base, second)):
                if commit.sha not in proven:
                    proven[commit.sha] = _merge_impurity(merger, commit)
                refused = proven[commit.sha] is not None
        return _person_pusher(commit, pr, lane, refused_merge_onto_accepted=refused)
    except (forge_mod.ForgeError, ValueError):
        return None


def _person_lane(ctx: ActionContext, root: str | None) -> Callable[[str], bool] | None:
    """Whether a task is a person's plain lane on `root`'s branch (archived issue 2505).

    The 2026-11-05 recurrence: PR 3323's merge step parked
    `owner_pick_fix_pending`, and the owner applied the pick through a
    one-step `publish_to_pr` lane (task_568ad862, wf_31277a25) whose worker
    published cdcbd71 as the owner, ending with the worker's line. That is
    the person's push the decision means, made through the platform. The
    task must be read through the tenant-gated upstream read, be this
    tenant's, verify against its own signed workflow -- never this merge's,
    whose tasks are this merge's own heads -- and continue `root` by its
    signed `continues` or `publish_to_pr.task_id`, the two kinds
    `cifix.live_plain_continuation` reads. It carries no writer's mark
    (`LANE_WRITER_MARKS`): a round of this merge, a CI fix, pr-shepherd or
    an issue run is the platform's, and its head the step did not accept
    stays `head_moved` for failure-review. Anything unread is no lane.
    None (a named pull request with no branch task): no task is a lane.
    """
    if root is None:
        return None

    def lane(task_id: str) -> bool:
        if task_id in (root, ctx.task_id):
            return False
        try:
            doc = _mapping(ctx.fetch_upstream(task_id))
            if doc.get("tenant_id") != ctx.tenant_id:
                return False
            single = doc.get("workflow_id") is None
            if single:
                if not _single_task_verified(ctx, task_id, doc):
                    return False
            else:
                workflow = _task_id(doc.get("workflow_id"))
                if workflow is None or workflow == ctx.workflow_id:
                    return False
                ctx.verify_upstream(task_id, doc, of_workflow=workflow)
        except Exception as exc:  # noqa: BLE001 - unread or unsigned: not a lane
            _log_unread(ctx, "a task is not read as a person's lane", task_id, exc)
            return False
        metadata = _mapping(doc.get("metadata"))
        if any(mark in metadata for mark in LANE_WRITER_MARKS):
            return False
        block = _mapping(metadata.get("dispatch"))
        published = _task_id(_mapping(block.get("publish_to_pr")).get("task_id"))
        if single:
            # A single task continues nothing: only its signed `publish_to_pr`.
            return published == root
        return root in (_task_id(block.get("continues")), published)

    return lane


def _single_task_verified(ctx: ActionContext, task_id: str, doc: Mapping[str, Any]) -> bool:
    """Whether `doc`, a task whose `workflow_id` is null, is a SIGNED single task.

    The owner, 2026-11-13: "workflows now, single tasks next". A single task
    sent with `publish_to_pr` (`swarm_dispatch`) has no workflow to verify it
    against, and `verify_upstream` refuses a null workflow -- so that night
    two merge steps refused such a task's head `head_moved`, 'not a person's
    plain lane'. `verify_upstream` asked `single_task=True`
    (`specverify.verify_upstream_spec`'s explicit single-task mode, the
    owner's pick on archived pull request 4092) checks the signature over the canonical spec, which
    covers `workflow_id`, and requires the signed `workflow_id` to be null;
    nothing here is inferred from a refusal. Every refusal -- unsigned,
    forged, rewritten, a foreign key, a workflow -- is not a single task.
    """
    if doc.get("workflow_id") is not None:
        return False
    try:
        ctx.verify_upstream(task_id, doc, single_task=True)
    except UpstreamSpecUnverified:
        return False
    return True


def _superseded(run: _Run, *, number: int, head: str, was: str, person: str,
                record: Mapping[str, Any] | None = None) -> ActionOutcome:
    """A person on the pull request pushed `head` over the head this step
    acts at: refused as `head_moved` is -- nothing merges -- and named
    `SUPERSEDED_BY_PERSON_PUSH`, with who and, where read, the commit."""
    outcome = run.refuse(
        SUPERSEDED_BY_PERSON_PUSH,
        f"pull request #{number}'s head is {head}, a commit {person} pushed, a person on "
        f"the pull request, over {was}: the merge is theirs now, and this step merges "
        "nothing a person pushed"
        + ("" if record is None else _named(record, why_unnamed=False)))
    run.summary["refusal"]["person"] = person
    if record is not None:
        run.summary["refusal"]["commit"] = record
    return outcome


def _named(record: Mapping[str, Any], *, why_unnamed: bool = True) -> str:
    """`_head_record`, as the clause a `head_moved` message ends with.

    `why_unnamed` False drops `_unnamed`'s clause, for `_superseded`: a person
    WAS named there, and 'which is not a person's plain lane' would say the
    opposite of the code it ends (a single follow-up's superseded refusal
    read so, 2026-11-13)."""
    if "unreadable" in record:
        return f"; {record['sha']} could not be read ({record['unreadable']})"
    parents = ", ".join(str(p)[:12] for p in record.get("parents") or []) or "none"
    signed = "signed" if record.get("verified") else "unsigned"
    return (f"; {record['sha']} was committed by {record.get('committer_email') or 'nobody named'} "
            f"({signed}), parents {parents}: {record.get('why') or 'not taken'}"
            + (_unnamed(record) if why_unnamed else ""))


def _unnamed(record: Mapping[str, Any]) -> str:
    """Why `_person_pusher` named nobody, from `_head_record`'s person facts."""
    if "people" not in record:
        return ""
    lane = record.get("worker_task")
    people = ", ".join(record["people"]) or "nobody"
    return (f"; GitHub links its committer to {record.get('committer_login') or 'no person'} and "
            f"its author to {record.get('author_login') or 'no person'}, the pull request's "
            f"people are {people}"
            + (f", and its last line says worker task {lane} made it, which is not a "
               "person's plain lane on this branch" if lane else
               ", and its last line is the worker's" if record.get("by_worker") else ""))


def _commit_record(commit: CommitFacts) -> dict[str, Any]:
    """Who made a commit the walk read, as the step's summary records it."""
    return {"sha": commit.sha, "parents": list(commit.parents),
            "committer_email": commit.committer_email, "verified": commit.verified}


def _merge_impurity(merger: ForgeMerger, commit: CommitFacts) -> str | None:
    """None when `commit`'s tree is the clean merge of its two parents; else why not.

    What auto-merge.yml's `is_pure_base_merge` asks of `git merge-tree`,
    asked of GitHub's tree API, since the merge step has no clone. Path by
    path over the merge base B, the first parent O and the second T (each a
    (mode, sha), or absent): O and T agree, or one of them is B and the other
    is taken, and the merge must carry exactly that. Then `_rename_risk`.

    THIS PROOF MAY REFUSE WHAT GIT ACCEPTS, NEVER ACCEPT WHAT GIT REFUSES. So a
    path both parents changed differently is not shown clean, even on lines
    apart: a line merge here (difflib) aligned lines differently from git's
    diff and took merges git conflicts on or merges to other bytes (the
    review of FIX-MERGE-PURE-BASE-MERGE measured 107 of 1427). Nor is a tree
    GitHub truncated. A merge not shown clean stays head_moved.
    """
    ours, theirs = commit.parents
    base = merger.merge_base(ours, theirs)
    if base is None:
        return "its parents share no merge base"
    tree_of: dict[str, TreeFacts] = {}
    for name, sha in (("the merge base", base), ("its first parent", ours),
                      ("its second parent", theirs), ("the merge", commit.sha)):
        tree = commit.tree if sha == commit.sha else merger.commit(sha).tree
        if tree is None:
            return f"{name}'s tree is unreadable"
        facts = merger.tree(tree)
        if facts.truncated:
            return f"GitHub truncated {name}'s tree"
        tree_of[sha] = facts
    b, o, t, m = (tree_of[sha].entries for sha in (base, ours, theirs, commit.sha))
    for path in sorted(set(b) | set(o) | set(t) | set(m)):
        at_b, at_o, at_t, at_m = b.get(path), o.get(path), t.get(path), m.get(path)
        if at_o == at_t:
            want = at_o
        elif at_o == at_b:
            want = at_t
        elif at_t == at_b:
            want = at_o
        else:
            return f"both parents change {path}"
        if at_m != want:
            return f"{path} is not the clean merge of its parents"
    return _rename_risk(b, o, t)


def _rename_risk(base: Mapping[str, Any], *sides: Mapping[str, Any]) -> str | None:
    """Why git's rename detection might merge these trees differently from
    the path-wise walk, or None.

    The walk merges path by path; git pairs a side's deleted path with one
    it added as a rename, and a directory a side removes entirely as a
    directory rename. A rename on one side meets the other only through its
    source, its target or that directory, so the trees are refused when one
    side both deletes and adds paths (it may have renamed) and the other
    changes or deletes a path it deleted (rename/delete, rename/rename) or
    adds a path it added (rename/add); or when one side adds a path under a
    directory the other removed entirely (git moves it, and merge-tree
    reports the move as a conflict).
    """
    for side, other in ((sides[0], sides[1]), (sides[1], sides[0])):
        removed = sorted(p for p in base if p not in side)
        added = sorted(p for p in side if p not in base)
        if removed and added:
            for path in removed:
                if other.get(path) != base[path]:
                    return (f"{path} is deleted by one parent, which may have renamed it, "
                            "and changed or deleted by the other")
            for path in added:
                if path in other:
                    return (f"{path} is added by one parent, which may have renamed a file "
                            "to it, and by the other")
        gone = {d for p in base for d in _dirs(p)} - {d for p in side for d in _dirs(p)}
        for path in sorted(p for p in other if p not in base):
            for d in _dirs(path):
                if d in gone:
                    return (f"{path} is added in {d}/, which the other parent removes "
                            "entirely, so git may move it as a directory rename")
    return None


def _dirs(path: str) -> list[str]:
    """Every directory `path` sits under, outermost first."""
    parts = path.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def _update_branch(run: _Run, merger: ForgeMerger, *, number: int, head: str, updates: int,
                   base: str, slot: mergeslot.SlotUse | None = None,
                   own: Mapping[str, Any] | None = None,
                   fixable: bool = False,
                   fix_heads: list[tuple[str, str]] | None = None) -> ActionOutcome:
    """GitHub merges the base into a branch that is behind; then park at the new head.

    A write to the forge, so the fencing and cancel recheck runs first and a
    stale worker raises out of it with no call made (invariant 5), and then
    the slot is confirmed this step's. `expected_head_sha` is the head the
    checks were read at: GitHub refuses the update if anyone pushed in
    between.

    THE ALLOWANCE COUNTS ONLY WHAT MOVED THE BASE WHILE THIS STEP HELD THE
    SLOT. Updates already on the head when the slot was taken
    (`Held.updates_at_acquire`) were caused by the merges this step queued
    behind, and the first update after taking it catches up with them; any
    further one means the base moved under a held slot, which no SwarmCloud
    merge does. `MERGE_MAX_BRANCH_UPDATES` of those is `behind_too_often`.
    """
    ctx, summary = run.ctx, run.summary
    held = slot.held if slot is not None else None
    since = max(0, updates - (held.updates_at_acquire if held is not None else 0))
    summary["updates_while_held"] = since
    if since > MERGE_MAX_BRANCH_UPDATES or updates >= MERGE_MAX_HEAD_UPDATES:
        return run.refuse("behind_too_often",
                          f"pull request #{number} is behind {base} again after {since} "
                          f"update(s) while it held the merge slot ({updates} in all; at most "
                          f"{MERGE_MAX_BRANCH_UPDATES} past the catch-up, "
                          f"{MERGE_MAX_HEAD_UPDATES} in all): the base moves under the slot "
                          "faster than CI")
    if ctx.recheck():
        return cancelled(summary)
    lost = _slot_lost(run, slot, head=head, number=number, base=base, updates=updates)
    if lost is not None:
        return lost
    answer = merger.update_branch(number, expected_head_sha=head)
    detail = f": {answer.message}" if answer.message else ""
    if answer.status == 422:
        if _CONFLICT.search(answer.message):
            # GitHub could not merge the base in by itself: a conflict fix
            # round's to resolve (archived issue 1076), as a conflict read from `mergeable`.
            summary["update_answered"] = {"status": answer.status, "message": answer.message}
            return _conflicted(run, own or {}, head=head, number=number, base=base,
                               fixable=fixable, fix_heads=fix_heads, detail=f"GitHub could not merge {base} into "
                               f"#{number}{detail}")
        return run.refuse("head_moved",
                          f"GitHub refused to update #{number} at {head}{detail}")
    if answer.status in (401, 403, 404):
        return run.refuse("token_lacks_rights",
                          f"GitHub refused to update #{number} ({answer.status}){detail}")
    if answer.status not in (200, 202):
        return run.refuse("forge_refused",
                          f"the update-branch call answered {answer.status}{detail}")
    # GitHub makes the merge commit ASYNCHRONOUSLY: the 202 only says it will.
    # The new head is read again a bounded few times (invariant 4: seconds,
    # not a provider wait). A head that moved is parked at, and the tick reads
    # the checks there. One that has not is parked at as it is, with
    # BRANCH_UPDATE_PENDING, on which the tick waits for the head to move
    # rather than reading this head's checks -- green, since it was only
    # behind -- and the fallback instant covers an update GitHub never makes.
    # Either way nothing merges here: the old head is never merged after an
    # update was asked for, and the next wake re-reads everything.
    new_head = merger.pull_request(number).head_sha
    rereads = 0
    while (not new_head or new_head == head) and rereads < MERGEABLE_REREADS:
        rereads += 1
        ctx.sleep(MERGEABLE_REREAD_SECONDS)
        new_head = merger.pull_request(number).head_sha
    if not new_head or new_head == head:
        summary["branch_updated"] = {"from": head, "to": None, "updates": updates + 1}
        return run.wait(BRANCH_UPDATE_PENDING,
                        f"GitHub accepted the update of #{number} at {head} and had not made "
                        f"it after {MERGEABLE_REREADS} rereads; the step waits for the new head",
                        head=head, pull_request=number, pending=[])
    summary["branch_updated"] = {"from": head, "to": new_head, "updates": updates + 1}
    return run.wait("branch_updated",
                    f"GitHub merged {base} into #{number} at {head}; the checks run again "
                    f"at {new_head}",
                    head=new_head, pull_request=number, pending=[])


def _accept(merger: ForgeMerger, *, head: str, pinned: str,
            fix_heads: list[tuple[str, str]], base: str,
            proven: dict[str, str | None] | None = None
            ) -> tuple[int, str | None, list[dict[str, Any]]] | None:
    """(base merges on top, the CI-fix round's task or None, the record of each
    base merge GitHub did not commit), or None.

    The live head is accepted when it is the pinned head or a head one of
    this workflow's CI-fix rounds pushed (`fix_heads`, newest first), itself
    or under clean base merges (`_updates_onto`). Exact matches are tried
    first, so the common case reads nothing more from GitHub. `proven` caches
    `_merge_impurity` by commit, and is shared with `_head_record`.
    """
    candidates: list[tuple[str | None, str]] = [(None, pinned), *fix_heads]
    for task_id, pushed in candidates:
        if head == pushed:
            return 0, task_id, []
    proven = {} if proven is None else proven
    for task_id, pushed in candidates:
        walked = _updates_onto(merger, head=head, pushed=pushed, base=base, proven=proven)
        if walked is not None:
            return walked[0], task_id, walked[1]
    return None


def _head_record(merger: ForgeMerger, *, head: str, pinned: str,
                 fix_heads: list[tuple[str, str]], base: str,
                 proven: dict[str, str | None] | None = None,
                 people: Iterable[str] | None = None) -> dict[str, Any]:
    """The commit a `head_moved` refusal names: its parents, who committed it,
    whether it is signed, whether its first parent is an accepted head, and
    the first reason the walk did not take it. Read best-effort: a read that
    fails says so in `unreadable`, and the refusal stands either way.
    `proven` is the walk's `_merge_impurity` cache, so no tree is proved twice.

    Given the pull request's `people`, it also records what `_person_pusher`
    compared (archived issue 2505): the logins GitHub links the committer and the author
    to, the task a worker line names, and those people -- logins only, so
    the next refusal of a person's push says why it named nobody."""
    proven = {} if proven is None else proven
    record: dict[str, Any] = {"sha": head}
    try:
        commit = merger.commit(head)
        record.update(_commit_record(commit))
        if people is not None:
            record.update(committer_login=commit.committer_login,
                          author_login=commit.author_login, by_worker=commit.by_worker,
                          worker_task=commit.worker_task, people=list(people))
        first = commit.parents[0] if commit.parents else None
        accepted = first is not None and _accept(
            merger, head=first, pinned=pinned, fix_heads=fix_heads, base=base,
            proven=proven) is not None
        record["first_parent_accepted"] = accepted
        if len(commit.parents) != 2:
            record["why"] = "it is not a two-parent merge"
        elif not accepted:
            record["why"] = "its first parent is not an accepted head"
        elif not merger.on_base(base, commit.parents[1]):
            record["why"] = f"its second parent is not on {base}"
        elif not commit.by_github:
            if commit.sha not in proven:
                proven[commit.sha] = _merge_impurity(merger, commit)
            record["why"] = proven[commit.sha] or "it is the clean merge of its parents"
    except (forge_mod.ForgeError, ValueError) as exc:
        record["unreadable"] = f"{type(exc).__name__}: {getattr(exc, 'status', None) or exc}"[:200]
    return record


# ---------------------------------------------------------------------------
# The repository's merge slot (merge race, archived issue 295; `mergeslot`)
# ---------------------------------------------------------------------------

#: The park codes on which a holder gives the slot back: a CI-fix or conflict
#: fix round runs an agent for as long as it takes, and a merge queue or a
#: merge train serialises the merges itself (a step that held the slot when
#: the repository's train was turned on hands it on as it boards). The next
#: green reading takes the slot again.
_RELEASE_ON_PARK = frozenset({CI_FIX_PENDING, CI_FIX_RUNNING, TRAIN_FIX_PENDING,
                              CONFLICT_FIX_PENDING, CONFLICT_FIX_RUNNING, MERGE_QUEUED,
                              mergetrain.TRAIN_WAITING})


def _slot_use(ctx: ActionContext, repository: str,
              own: Mapping[str, Any]) -> mergeslot.SlotUse:
    """This attempt's view of its repository's slot. FIFO is by the step's
    `created_at`, its submission; one that cannot be read queues as of now."""
    slots = ctx.merge_slots
    submitted = own.get("created_at")
    if not isinstance(submitted, datetime) or submitted.tzinfo is None:
        submitted = slots.now()
    return mergeslot.SlotUse(
        slots=slots,
        me=mergeslot.Claimant(ctx.task_id, ctx.attempt_id, submitted),
        repository=repository,
        task_state=lambda task_id: _task_state(ctx, task_id),
        log=ctx.log,
    )


def _task_state(ctx: ActionContext, task_id: str) -> TaskState | None:
    """A task's state through the tenant-gated read; None when it cannot be read."""
    try:
        return TaskState(_mapping(ctx.fetch_upstream(task_id)).get("state"))
    except Exception as exc:  # noqa: BLE001 - unreadable is not ended: a live holder keeps its slot
        _log_unread(ctx, "a merge slot holder's task is not read as ended", task_id, exc)
        return None


def _slot_wait(run: _Run, waiting: mergeslot.Waiting, *, head: str, number: int,
               base: str) -> ActionOutcome:
    """Another step holds the slot: park CI_PENDING as `MERGE_SLOT_WAIT`, holding nothing."""
    return run.wait(mergeslot.MERGE_SLOT_WAIT,
                    f"#{number} is green at {head} and waits for {base}'s merge slot, held by "
                    f"{waiting.holder or 'nobody'}: {waiting.position} of {waiting.waiters} "
                    "waiting, in submission order",
                    head=head, pull_request=number, pending=[])


def _slot_lost(run: _Run, slot: mergeslot.SlotUse | None, *, head: str, number: int,
               base: str, updates: int) -> ActionOutcome | None:
    """None when this attempt still holds its slot, immediately before a forge write.

    A slot that ran out and was taken over is queued for again, as on any
    green reading: a park, or -- handed straight back -- the write goes on
    at the new generation."""
    if slot is None:
        return None
    try:
        slot.confirm()
        return None
    except mergeslot.SlotLost as exc:
        run.summary["merge_slot_lost"] = str(exc)
    taken = slot.acquire(updates=updates)
    if isinstance(taken, mergeslot.Waiting):
        return _slot_wait(run, taken, head=head, number=number, base=base)
    return None


def _settle(run: _Run, slot: mergeslot.SlotUse, merger: ForgeMerger,
            outcome: ActionOutcome) -> ActionOutcome:
    """Give the slot back on every exit that ends the step, or stops it merging.

    Merged, refused, failed and cancelled release it, handing it to the first
    live waiter and waking that waiter's park. A CI wait while holding keeps
    it (the holder renews it on its next attempt); a CI-fix round or a merge
    queue gives it back (`_RELEASE_ON_PARK`); a retry keeps it, and if the
    retry never comes the lease runs out. A crash releases nothing: the lease
    does, or the first waiter that reads the holder's task ended. A stale
    worker never reaches here -- `FencedError` raises past it.

    A slot write that fails is recorded and the outcome stands: what the
    step did on the forge is done, and the lease frees the slot.
    """
    wait = outcome.ci_wait
    code = wait.get("code") if isinstance(wait, Mapping) else None
    try:
        if code == mergeslot.MERGE_SLOT_WAIT or outcome.retryable or (
            outcome.credential_missing is not None
        ):
            pass
        elif wait is not None and code not in _RELEASE_ON_PARK:
            pass
        else:
            if slot.base is None:
                slot.base = _slot_base(run.ctx, merger)
            refused = _mapping(outcome.summary.get("refusal")).get("code")
            slot.release(str(code or refused or outcome.state.value.lower()))
    except FencedError:
        raise
    except Exception as exc:  # noqa: BLE001 - the lease frees what a failed write kept
        slot.record["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        if run.ctx.log is not None:
            run.ctx.log.warning("merge slot not released", error=type(exc).__name__)
    if slot.record:
        outcome.summary["merge_slot"] = dict(slot.record)
    return outcome


def _slot_base(ctx: ActionContext, merger: ForgeMerger) -> str | None:
    """The base an exit before the pull request was read releases the slot of."""
    try:
        base = parse_merge_target(ctx.dispatch).base
    except TargetInvalid:
        return None
    return base or merger.default_branch()


def _unread(ctx: ActionContext, unread: list[str] | None, what: str, exc: Exception) -> None:
    """Note in `unread` that `what` could not be read, and why (archived issue 2373).

    A record the step cannot read names no round, so the head that round
    pushed is `head_moved` -- the right answer, and on 2026-10-25 the only
    one four MERGE-verdict PRs got, with nothing saying the read was what
    failed (a tenant on the state routes, whose `state/upstream` serves
    neither the step's own task nor a round's). The refusal now says so.
    The reason is the exception's own text, scrubbed and bounded: an id and
    a refusal code, never a document.
    """
    if unread is None:
        return
    reason = ctx.scrub(str(exc) or type(exc).__name__)[:FIX_RECORDS_UNREAD_CHARS]
    unread.append(f"{what} ({reason})")


def _rejected_files(ctx: ActionContext) -> list[dict[str, Any]]:
    """`owner_questions.rejected_files` for this merge, [] when it cannot be read (archived issue 3086).

    Walked from the step's own document, or, where that names no parent,
    from the steps its signed target names, as `_unbuilt_picks` walks.
    Through the same tenant-gated `ctx.fetch_upstream`. A read that fails
    leaves the list out: it informs the park, and never fails it.
    """
    try:
        start = _own_doc(ctx)
        if not start.get("depends_on"):
            target = _mapping(ctx.dispatch.get(MERGE_TARGET_FIELD))
            start = {"workflow_id": ctx.workflow_id, "depends_on": [
                t for t in (target.get("review"), target.get("pull_request"))
                if isinstance(t, str) and t]}
        return owner_questions_mod.rejected_files(start, ctx.fetch_upstream)
    except Exception as exc:  # noqa: BLE001 - the park goes on without the list
        ctx.log.warning("the questions.json files the worker did not take were not read",
                        task_id=ctx.task_id,
                        reason=ctx.scrub(str(exc) or type(exc).__name__)[:FIX_RECORDS_UNREAD_CHARS])
        return []


def _own_doc(ctx: ActionContext, unread: list[str] | None = None) -> Mapping[str, Any]:
    """The step's own task document, or {} when it cannot be read."""
    try:
        return _mapping(ctx.fetch_upstream(ctx.task_id))
    except Exception as exc:  # noqa: BLE001 - an unreadable record has no rounds
        _unread(ctx, unread, f"its own task {ctx.task_id}, which records its rounds", exc)
        return {}


def _fix_rounds(own: Mapping[str, Any], key: str = "rounds") -> list[Mapping[str, Any]]:
    """The tick's record of one kind of round: CI-fix `rounds`, or `CONFLICT_ROUNDS_KEY`."""
    rounds = _mapping(_mapping(own.get("metadata")).get(MERGE_FIX_METADATA_KEY)).get(key)
    return [r for r in rounds if isinstance(r, Mapping)] if isinstance(rounds, list) else []


_ROUND_KINDS = (("CI", "rounds"), ("conflict", CONFLICT_ROUNDS_KEY), ("pick", PICK_ROUNDS_KEY))


def _live_round(ctx: ActionContext,
                own: Mapping[str, Any]) -> tuple[str, Mapping[str, Any], str] | None:
    """The first fix round of any kind whose task is still running, at any head
    (archived issue 2577), with `_round_running`'s word on it.

    One writer per pull request: while a round's task has not ended, the
    next round would push onto the same branch and fail to replay over it.
    A round whose task cannot be read has not ended (issue 52): it may still
    be pushing. A round without a task (claimed, not submitted yet) is the
    tick's to hold for LOST_ROUND_SECONDS; an errored one never ran."""
    for kind, key in _ROUND_KINDS:
        for entry in _fix_rounds(own, key):
            if entry.get("error"):
                continue
            task_id = _task_id(entry.get("task_id"))
            running = None if task_id is None else _round_running(ctx, task_id)
            if running is not None:
                return kind, entry, running
    return None


def _with_failing(ids: set[int] | None, more: set[int] | None) -> set[int] | None:
    """The union of two `failing_run_ids` answers; None when either is None."""
    return None if ids is None or more is None else ids | more


def _rerun_settling(own: Mapping[str, Any], head: str, failing_ids: set[int] | None,
                    run_states: Mapping[int, str | None] | None = None) -> datetime | None:
    """When the tick's last accepted re-run at `head` was requested, while it settles.

    None unless GitHub accepted it (the last record at `head` with no
    `error`) and EVERY failing run this step reads (`failing_ids`) is one of
    the jobs it re-ran: the reading is still the one the re-run replaces. A
    red check it did not re-run -- another job, a commit status
    (`failing_ids` None), or a re-run job's own red answer under a new id --
    is a failure no waiting changes, so it holds nothing even while another
    re-run job settles (PR 2268 re-review; the tick's `_rerunnable` likewise
    re-runs only a reading made wholly of Actions jobs).

    It settles for RERUN_SETTLE_SECONDS after `requested_at`, and past that
    for as long as a workflow run it re-ran (`runs`) has a latest attempt
    this reading says has not completed (`run_states`, `_rerun_running`):
    archived pull request 2973 refused at 22ef10c2 while its re-run's attempt was still
    running (archived issue 3006). The window is the floor whenever that status cannot be
    read -- no `runs` recorded, or no Actions runs read (403/404).

    The document is tenant-writable, so only an instant the tick could have
    written counts: a tz-aware datetime not in the future, or its ISO 8601
    text, which is how swarm-api's state routes serve a Firestore instant
    (`attemptstate.jsonable`). A forged instant, or forged `runs` naming a
    run still going, can at most make the step wait, which
    MERGE_CI_MAX_SECONDS bounds.
    """
    mine = [r for r in _fix_rounds(own, RERUNS_KEY) if r.get("head") == head
            and not r.get("error")]
    if not mine:
        return None
    entry = mine[-1]
    jobs = entry.get("jobs")
    asked = {j for j in jobs if isinstance(j, int) and not isinstance(j, bool)} if isinstance(
        jobs, list) else set()
    if not failing_ids or not failing_ids <= asked:
        return None
    since = entry.get("requested_at")
    if isinstance(since, str):
        try:
            since = datetime.fromisoformat(since)
        except ValueError:
            return None
    if not isinstance(since, datetime) or since.tzinfo is None:
        return None
    age = (utcnow() - since).total_seconds()
    if age < 0:
        return None
    return since if age < RERUN_SETTLE_SECONDS or _rerun_running(entry, run_states) else None


def _rerun_running(entry: Mapping[str, Any], run_states: Mapping[int, str | None] | None) -> bool:
    """Whether a workflow run a re-run record names (`runs`) has a latest
    attempt that has not completed, as this reading's Actions runs say
    (archived issue 3006). False when either is missing: the settle window decides."""
    runs = entry.get("runs")
    if not run_states or not isinstance(runs, list):
        return False
    return any(isinstance(r, int) and not isinstance(r, bool) and r in run_states
               and run_states[r] != "completed" for r in runs)


def _rerun_due(own: Mapping[str, Any], head: str, failing_ids: set[int] | None, *,
               after_no_change: bool = False) -> bool:
    """Whether a red reading at `head` parks `CI_RERUN_DUE` for the tick's free re-run (archived issue 2351).

    Without a round at `head`, only while nothing there has answered it: no
    re-run is recorded at `head` (answered or settling -- `_rerun_settling`
    holds the latter). One free re-run per head.

    After a CI-fix round ended at `head` with nothing to change
    (`after_no_change`), while fewer than RERUNS_PER_HEAD_MAX re-runs GitHub
    accepted are recorded there (archived issue 3080, owner decision 2026-11-12): the
    free re-run spent before the round on one flake can answer red on
    another, which the round reads as a flake too (archived pull request 3049 at dd72fa3e,
    archived pull request 3055 at d82d2635). One still settling never reaches here
    (`_rerun_settling` parks `CI_RERUN_PENDING`), so every one counted has
    answered. A re-run GitHub refused (`error`) re-ran nothing and does not
    count (archived issue 3006, archived pull request 2971 at a1e16b2c): the step parks again while fewer
    than RERUN_REFUSALS_MAX refusals are recorded at `head` -- the tick asks
    again only then -- so a credential that cannot re-run costs one more
    request, not a loop. The tick's `mergewake._rerun_first` applies the
    same two bounds.

    Either way, never twice for the same request: when this step's own last
    park (`merge_wait`) was already `CI_RERUN_DUE` at `head`, it parks again
    only when the tick has recorded a re-run at `head` since -- the newest
    record's `claimed_at` (else `requested_at`) is later than the park's
    `parked_at`, and not in the future (`_rerun_since_park`). So a tick that
    found no Actions job to re-run and woke the step red is answered with
    the refusal, not a second park, while one that re-ran and was answered
    red can be given the next re-run the bounds allow.
    Never for a failing run no re-run replaces (`failing_ids` None, a commit
    status): waiting changes nothing. The document is tenant-writable; a
    forged record can at most refuse at once, as before archived issue 2351, or park,
    which MERGE_CI_MAX_SECONDS bounds.
    """
    if not failing_ids:
        return False
    mine = [r for r in _fix_rounds(own, RERUNS_KEY) if r.get("head") == head]
    if not after_no_change:
        if mine:
            return False
    else:
        accepted = sum(1 for r in mine if not r.get("error"))
        if accepted >= RERUNS_PER_HEAD_MAX or len(mine) - accepted >= RERUN_REFUSALS_MAX:
            return False
    parked = _mapping(_mapping(own.get("metadata")).get(MERGE_WAIT_METADATA_KEY))
    if parked.get("code") != CI_RERUN_DUE or parked.get("head") != head:
        return True
    return _rerun_since_park(mine, parked)


def _rerun_since_park(mine: list[Mapping[str, Any]], parked: Mapping[str, Any]) -> bool:
    """Whether the newest re-run recorded at the head was claimed after the
    step's `CI_RERUN_DUE` park there (`_rerun_due`, archived issue 3080).

    The tick claims a re-run (`claimed_at`) only after it read that park, so
    a later claim is the park's answer. The record and the park are
    tenant-writable: an instant that cannot be read, on either side, or a
    claim in the future proves nothing, and the step refuses as before.
    """
    if not mine:
        return False
    since = _stored_instant(parked.get("parked_at"))
    entry = mine[-1]
    claimed = _stored_instant(entry.get("claimed_at")) or _stored_instant(entry.get("requested_at"))
    if since is None or claimed is None:
        return False
    return since < claimed <= utcnow()


def _rerun_refused(own: Mapping[str, Any], head: str) -> str | None:
    """The error of the last re-run recorded at `head`, when GitHub refused it (archived issue 3006)."""
    mine = [r for r in _fix_rounds(own, RERUNS_KEY) if r.get("head") == head]
    error = mine[-1].get("error") if mine else None
    return str(error) if error else None


def _rounds_asked(own: Mapping[str, Any]) -> int:
    value = _mapping(own.get("metadata")).get(MERGE_FIX_ROUNDS_KEY)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return 0
    return min(value, MERGE_FIX_ROUNDS_MAX)


def _fix_round_heads(ctx: ActionContext, own: Mapping[str, Any], opener: Mapping[str, Any],
                     target: str, unread: list[str] | None = None) -> list[tuple[str, str]]:
    """(task, pushed head) of each CI-fix, conflict fix and pick-fix round of this merge, newest first.

    The rounds are named by the tenant-writable `merge_fix` record, so each
    is held to facts the record cannot forge, the rule swarm-api's
    `issueci._pushing_task` applies, rechecked here: the round's task is
    read through the tenant-gated upstream read, is this tenant's, its
    signed spec verifies, and its SIGNED dispatch block `continues` the same
    root as the signed target -- the branch the pull request is on. Its
    pushed head is its own `result_summary`, as the opener's is. A round
    that fails any of these is not a candidate, and its head is `head_moved`.

    A round is its OWN workflow -- the tick submits it with
    `submit_workflow` -- so its spec is verified against the workflow the
    round's entry names (or, for an entry without one, its own signed
    `workflow_id`), never this merge's: against this merge's workflow every
    round would be `workflow_mismatch`, and its head refused. What binds it
    to this merge is the signed `continues`, not the workflow.

    A round's task that cannot be read at all is noted in `unread` (archived issue 2373);
    one that reads but fails a check is not: that is the guard working.
    """
    root = _branch_task(opener, target)
    heads: list[tuple[str, str]] = []
    entries = [*reversed(_fix_rounds(own, CONFLICT_ROUNDS_KEY)),
               *reversed(_fix_rounds(own, PICK_ROUNDS_KEY)), *reversed(_fix_rounds(own))]
    for entry in entries:
        task_id = _task_id(entry.get("task_id"))
        if task_id is None or task_id in (target, root, ctx.task_id):
            continue
        try:
            doc = _mapping(ctx.fetch_upstream(task_id))
        except Exception as exc:  # noqa: BLE001 - unreadable: not a round's head
            _unread(ctx, unread, f"round task {task_id}", exc)
            continue
        try:
            workflow = _task_id(entry.get("workflow_id")) or _task_id(doc.get("workflow_id"))
            if workflow is None:
                continue
            ctx.verify_upstream(task_id, doc, of_workflow=workflow)
        except Exception as exc:  # noqa: BLE001 - unreadable or unsigned: not a round's head
            _log_unread(ctx, "a fix round is not read as a round's head", task_id, exc)
            continue
        if doc.get("tenant_id") != ctx.tenant_id:
            continue
        block = _mapping(_mapping(doc.get("metadata")).get("dispatch"))
        if _task_id(block.get("continues")) != root:
            continue
        pushed = _pushed_head(doc)
        if pushed is not None:
            heads.append((task_id, pushed))
    return heads


def _ci_fixer_heads(ctx: ActionContext, opener: Mapping[str, Any], target: str,
                    number: int) -> list[tuple[str, str]]:
    """(task, pushed head) of each fix the PR-side CI fixer pushed FOR THIS pull request (archived issue 1073).

    scripts/ci-fix.sh, run by GitHub Actions on a red `swarm/<task>` pull
    request, submits a fix workflow that `continues_task` the branch's task;
    its pushed head moves the pull request under a parked merge step, which
    until archived issue 1073 refused it `head_moved` (PR 1071, merge task
    task_f745c31a39014359bccd). Such a head counts as one of this merge's
    fix rounds when -- and only when -- the platform's own records say the
    fixer pushed it for THIS pull request:

      * the task is this tenant's (the query asks, and this asks again);
      * its signed spec verifies, against its own signed workflow;
      * its SIGNED dispatch block `continues` the root whose branch the
        pull request is on, and its SIGNED `repository_url` is this
        merge's repository: the branch and the repository, both facts;
      * its `metadata.ci_fix` names THIS pull request's number and carries
        the `postback` state only swarm-api's `cifix.stamp` writes;
      * it recorded a pushed head.

    Never the commit's author or message, which anyone with push access
    writes. The `ci_fix` record is tenant-writable, as the opener's pushed
    head is; a forged one can name only a head pushed to this same branch
    of this same repository by a task whose spec swarm-api signed. Any other
    head is still `head_moved`.
    """
    find = ctx.find_ci_fix_tasks
    if find is None:
        return []
    root = _branch_task(opener, target)
    repository = mergeable_repository(ctx.repository_url)
    if repository is None:
        return []
    try:
        found = list(find(number, root))
    except Exception:  # noqa: BLE001 - an unreadable query names no fixer
        if ctx.log is not None:
            ctx.log.warning("merge: the CI fixer's tasks could not be read",
                            pull_request=number)
        return []
    heads: list[tuple[str, str]] = []
    for task_id, raw in found[:CI_FIXER_TASKS_READ]:
        doc = _mapping(raw)
        task_id = _task_id(task_id)
        if task_id is None or task_id in (target, root, ctx.task_id):
            continue
        if doc.get("tenant_id") != ctx.tenant_id:
            continue
        record = _mapping(_mapping(doc.get("metadata")).get(CI_FIX_METADATA_FIELD))
        if _int(record.get("pull_request")) != number:
            continue
        if record.get(CI_FIX_POSTBACK_FIELD) not in CI_FIX_POSTBACK_STATES:
            continue
        pushed = _fixer_head(ctx, task_id, doc, root=root, repository=repository)
        if pushed is not None:
            heads.append((task_id, pushed))
    return heads


def _fixer_head(ctx: ActionContext, task_id: str, doc: Mapping[str, Any], *,
                root: str, repository: str) -> str | None:
    """The head fix task `task_id` pushed to `root`'s branch of `repository`, or None.

    The facts no tenant-writable record can forge, shared by every fixer a
    record names (`_ci_fixer_heads`, `_recorded_fix_heads`): the task is this
    tenant's; its SIGNED dispatch block `continues` the root whose branch the
    pull request is on; its SIGNED `repository_url` is this merge's
    repository; its signed spec verifies, against its own signed workflow;
    and it recorded a pushed head.
    """
    if doc.get("tenant_id") != ctx.tenant_id:
        return None
    block = _mapping(_mapping(doc.get("metadata")).get("dispatch"))
    if _task_id(block.get("continues")) != root:
        return None
    theirs = mergeable_repository(doc.get("repository_url")
                                  if isinstance(doc.get("repository_url"), str) else None)
    if theirs is None or theirs.lower() != repository.lower():
        return None
    workflow = _task_id(doc.get("workflow_id"))
    if workflow is None:
        return None
    try:
        ctx.verify_upstream(task_id, doc, of_workflow=workflow)
    except Exception as exc:  # noqa: BLE001 - unsigned or edited: not the fixer's head
        _log_unread(ctx, "a fix round's pushed head is not accepted", task_id, exc)
        return None
    return _pushed_head(doc)


def _recorded_fix_heads(ctx: ActionContext, opener: Mapping[str, Any], target: str,
                        number: int, unread: list[str] | None = None) -> list[tuple[str, str]]:
    """(task, pushed head) of each fix round swarm-api recorded for THIS pull request
    (epic archived issue 1334), newest first, whichever workflow the round ran in.

    HANG-LEASE's merge step refused PR 1338 `head_moved` at 34ce829e
    (2026-10-15 02:16Z), the head fix task task_fcdff76b pushed from its own
    workflow wf_87a59d23: this step's `merge_fix` record never named it.
    swarm-api's merge-wake tick now appends every terminal fix round's
    pushed head -- a PR-side CI fix, a merge step's CI-fix round, a conflict
    fix round -- to `PR_FIX_HEADS_FIELD` on the task whose `swarm/<id>`
    branch the pull request is on, keyed by the repository and the pull
    request's number (`swarm_api.cifix.record_fix_heads`). That task is read
    through the tenant-gated upstream read.

    An entry only NAMES a task: it counts when it is for this repository
    and this pull request, and the task it names passes `_fixer_head` and
    pushed the head the entry says. Anything else is still `head_moved`.
    """
    root = _branch_task(opener, target)
    repository = mergeable_repository(ctx.repository_url)
    if repository is None:
        return []
    try:
        branch_doc = opener if root == target else _mapping(ctx.fetch_upstream(root))
    except Exception as exc:  # noqa: BLE001 - an unreadable branch task records no round
        # Noted, as an unreadable round task is: the refusal says the read failed.
        _unread(ctx, unread, f"branch task {root}", exc)
        return []
    if branch_doc.get("tenant_id") != ctx.tenant_id:
        return []
    entries = _mapping(branch_doc.get("metadata")).get(PR_FIX_HEADS_FIELD)
    if not isinstance(entries, list):
        return []
    heads: list[tuple[str, str]] = []
    for entry in [e for e in reversed(entries) if isinstance(e, Mapping)][:PR_FIX_HEADS_READ]:
        task_id = _task_id(entry.get("task_id"))
        if task_id is None or task_id in (target, root, ctx.task_id):
            continue
        if _int(entry.get("pull_request")) != number:
            continue
        recorded = entry.get("repository")
        if not isinstance(recorded, str) or recorded.lower() != repository.lower():
            continue
        try:
            doc = _mapping(ctx.fetch_upstream(task_id))
        except Exception as exc:  # noqa: BLE001 - unreadable: not a round's head
            _unread(ctx, unread, f"recorded fix task {task_id}", exc)
            continue
        pushed = _fixer_head(ctx, task_id, doc, root=root, repository=repository)
        if pushed is not None and pushed == entry.get("head"):
            heads.append((task_id, pushed))
    return heads


def _distinct(heads: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """`heads` in order, each (task, head) once: two records may name one round."""
    distinct: list[tuple[str, str]] = []
    for head in heads:
        if head not in distinct:
            distinct.append(head)
    return distinct


def conflicting(pr: PullRequestFacts) -> bool:
    """GitHub says the pull request conflicts with its base: `mergeable`
    false, or `mergeable_state` `dirty` (GraphQL's CONFLICTING / DIRTY).
    `mergeable` None -- not computed yet -- is not a conflict."""
    return pr.mergeable is False or (pr.mergeable_state or "").lower() == "dirty"


def _conflicted(run: _Run, own: Mapping[str, Any], *, head: str, number: int, base: str,
                fixable: bool, fix_heads: list[tuple[str, str]] | None = None,
                detail: str = "") -> ActionOutcome:
    """A pull request that conflicts with `base` at `head`: a conflict fix round's, or
    `merge_conflict` (archived issue 1076).

    Never a wait for checks: GitHub runs none on a conflicting pull request.
    The shape is `_red`'s. A round running at this head, or one due that the
    tick has not claimed yet, parks (CONFLICT_FIX_RUNNING / _PENDING, which
    release the merge slot). A round that ended at this head without moving
    it is `merge_conflict` at once.

    THE BUDGET COUNTS SPENT ROUNDS ONLY (archived issue 3073, `_conflict_rounds_spent`):
    a round that failed or was refused, was never submitted, or did not
    push a head other than the one it was given. A round whose task pushed
    a new head resolved its conflict; the next one is main moving again.
    `fix_heads` are the heads this merge's rounds pushed, each read from the
    round task's own record and verified (`_fix_round_heads`), never from
    the tenant-writable `merge_fix` record. With MERGE_CONFLICT_ROUNDS_MAX
    spent, MERGE_CONFLICT_ROUNDS_TOTAL_MAX run whatever they achieved, or
    for a pull request no SwarmCloud task's branch carries (`fixable`
    False: a `merge_pr` target, whose branch no round may push to), the
    step fails fast with `merge_conflict`, naming the pull request. A park
    past MERGE_CI_MAX_SECONDS is `merge_conflict` too.

    One writer per pull request (archived issue 2577): while an earlier round of any kind
    (CI-fix, conflict or pick) is still running at another head, the step
    parks CONFLICT_FIX_RUNNING, naming it, rather than _PENDING (which tells
    the tick the next round is due) or the rounds-spent refusal: a second
    round on the same branch cannot replay its merge over the first's.
    """
    message = f"pull request #{number} conflicts with {base} at {head}"
    if detail:
        message += f" ({detail})"
    if not fixable:
        return run.refuse("merge_conflict",
                          f"{message}; it is not on a SwarmCloud task's branch, so no conflict "
                          "fix round can push to it")

    def wait(code: str, why: str) -> ActionOutcome:
        waited = _ci_wait_age(run.ctx, head)
        if waited is not None:
            return run.refuse("merge_conflict",
                              f"{message}; {why}, and the step has waited {int(waited // 60)} "
                              f"min, past {MERGE_CI_MAX_SECONDS // 3600} h")
        return run.wait(code, f"{message}; {why}", head=head, pull_request=number, pending=[])

    rounds = _fix_rounds(own, CONFLICT_ROUNDS_KEY)
    last = rounds[-1] if rounds else {}
    if rounds and last.get("head") == head:
        n = last.get("round")
        error = last.get("error")
        if error:
            return run.refuse("merge_conflict",
                              f"{message}; conflict fix round {n} was not run: {str(error)[:300]}")
        task_id = _task_id(last.get("task_id"))
        if task_id is None:
            return wait(CONFLICT_FIX_RUNNING, f"conflict fix round {n} is being submitted")
        running = _round_running(run.ctx, task_id)
        if running is not None:
            return wait(CONFLICT_FIX_RUNNING, f"conflict fix round {n} ({task_id}) {running}")
        return run.refuse("merge_conflict",
                          f"{message}, after conflict fix round {n} ({task_id}) ended at this "
                          "head")
    live = _live_round(run.ctx, own)
    if live is not None:
        kind, entry, running = live
        return wait(CONFLICT_FIX_RUNNING,
                    f"{kind} fix round {entry.get('round')} ({_task_id(entry.get('task_id'))}) "
                    f"{'is still running' if running == _ROUND_RUNNING else running} at "
                    f"{str(entry.get('head') or '?')[:12]}")
    if len(rounds) >= MERGE_CONFLICT_ROUNDS_TOTAL_MAX:
        return run.refuse("merge_conflict",
                          f"{message}, after {len(rounds)} conflict fix round(s) of any outcome, "
                          f"the ceiling of {MERGE_CONFLICT_ROUNDS_TOTAL_MAX} a merge step gets")
    spent = _conflict_rounds_spent(rounds, fix_heads or [])
    if spent >= MERGE_CONFLICT_ROUNDS_MAX:
        return run.refuse("merge_conflict",
                          f"{message}, after {spent} conflict fix round(s) spent "
                          f"({len(rounds)} run), the most a merge step gets")
    moved = len(rounds) - spent
    due = f"conflict fix round {len(rounds) + 1} of {MERGE_CONFLICT_ROUNDS_MAX} is due"
    if moved:
        due = (f"conflict fix round {len(rounds) + 1} is due: {spent} of "
               f"{MERGE_CONFLICT_ROUNDS_MAX} spent, {moved} moved the head")
    return wait(CONFLICT_FIX_PENDING, due)


def _conflict_rounds_spent(rounds: list[Mapping[str, Any]],
                           fix_heads: list[tuple[str, str]]) -> int:
    """How many of `rounds` count against MERGE_CONFLICT_ROUNDS_MAX (archived issue 3073).

    Spent: an `error` (failed or refused), no task (never submitted), or no
    verified push of a head other than the entry's `head` -- the round
    ended where it began, or its task is unreadable or fails
    `_fix_round_heads`' checks. `fix_heads` is (task, pushed head) as the
    tasks' own verified records say; the entry only names the task. Held
    equal to swarm-api's `mergewake._conflict_rounds_spent`.
    """
    pushed: dict[str, str] = {}
    for task, head in fix_heads:
        pushed.setdefault(task, head)
    spent = 0
    for entry in rounds:
        task_id = _task_id(entry.get("task_id"))
        if entry.get("error") or task_id is None or pushed.get(task_id) in (None,
                                                                            entry.get("head")):
            spent += 1
    return spent


_ROUND_RUNNING = "is running"


def _round_running(ctx: ActionContext, task_id: str) -> str | None:
    """None once a round's task has ended; else why the step still waits for it.

    A task that cannot be read has NOT ended (issue 52), as `_task_state`
    reads it: a transient failure of the read (a 5xx, a network blip) read
    as ended refused `merge_conflict` "after the round ended" while it may
    still have been running, and let `_live_round` start a second round on
    the same branch. The step waits instead, naming the failed read, and the
    wait's own MERGE_CI_MAX_SECONDS bound still ends a read that never
    recovers. `fetch_upstream` has no not-found error of its own --
    `InputUnavailable` is a missing document, another tenant's or an
    undeclared one alike -- so no failure reads as ended.
    """
    try:
        state = _mapping(ctx.fetch_upstream(task_id)).get("state")
        ended = TaskState(state) in TERMINAL_STATES
    except Exception as exc:  # noqa: BLE001 - unreadable is not ended: wait, never refuse
        ctx.log.warning("a fix round's task could not be read; waiting for it",
                        task_id=task_id,
                        error=ctx.scrub(f"{type(exc).__name__}: {exc}")[:200])
        return f"could not be read: {type(exc).__name__}; waiting"
    return None if ended else _ROUND_RUNNING


def _red(run: _Run, own: Mapping[str, Any], *, head: str, failed: list[str],
         failing_ids: set[int] | None, wait: Any,
         run_states: Mapping[int, str | None] | None = None) -> ActionOutcome:
    """A failing required check at `head`: a CI-fix round's to fix, or `checks_failed`.

    docs/merge-step.md "Revised 2026-10-06" §1: with rounds left the tick
    hands the red reading to a round first, so the refusal only runs once
    the rounds are spent or there were none. A round running at this head,
    or one due that the tick has not claimed yet, parks (`wait`, which
    `MERGE_CI_MAX_SECONDS` bounds). A round that ended at this head without
    moving it, or was never submitted, is spent.

    Before the budget is read, a re-run of the failing Actions jobs the tick
    asked GitHub for at this head (archived issue 2257), accepted and inside
    RERUN_SETTLE_SECONDS -- or past it while a workflow run it re-ran is
    still running by this reading's Actions runs (`run_states`, archived issue 3006) --
    parks `CI_RERUN_PENDING` whatever the budget, even none, while every
    failing run is one it re-ran (`failing_ids`): the reading is the one the
    re-run replaces. Once any of it answers red -- a failing run is a new
    id, inside the window or not -- or a check it did not re-run is red,
    this refuses (or hands it to a round) as before.

    With no round left to ask for, the FIRST red reading at a head with no
    re-run recorded there parks once `CI_RERUN_DUE` (archived issue 2351), so the tick's
    free re-run runs; its red answer refuses here as before. A round that
    ended at this head having found nothing to change (`no_change`,
    `_round_left_nothing`) gets the same: the re-run settling parks
    `CI_RERUN_PENDING`, none recorded at the head parks `CI_RERUN_DUE` once,
    and anything else refuses after the round (archived issue 2684). There a re-run the
    tick asked for at this head that answered red -- the free re-run spent
    before the round, which can answer red on a different flake -- parks
    `CI_RERUN_DUE` again while fewer than RERUNS_PER_HEAD_MAX accepted
    re-runs are recorded at the head (archived issue 3080, owner decision 2026-11-12);
    the last one's red answer refuses. With no round at the head it is
    still one free re-run per head. A re-run GitHub refused re-ran nothing,
    so it does not count (archived issue 3006, archived pull request 2971 at a1e16b2c): the step parks
    `CI_RERUN_DUE` for one more request, and a second refusal refuses
    `checks_failed` naming its error.

    A head written by a publish swarm-api refused WORKFLOW_SCOPE_MISSING --
    the opener's pinned head, or the head a round ended at -- parks
    WORKFLOW_PATCH_PENDING for the operator instead (archived issue 2046): no round is
    asked for, and none ended there is read as spent.
    """
    message = f"at {head}: " + ", ".join(sorted(failed))
    rounds = _fix_rounds(own)
    last = rounds[-1] if rounds else {}
    if rounds and last.get("head") == head:
        number = last.get("round")
        error = last.get("error")
        if error:
            return run.refuse("checks_failed",
                              f"{message}; CI fix round {number} was not run: {str(error)[:300]}")
        task_id = _task_id(last.get("task_id"))
        if task_id is None:
            return wait(CI_FIX_RUNNING, f"{message}; CI fix round {number} is being submitted", [])
        running = _round_running(run.ctx, task_id)
        if running is not None:
            return wait(CI_FIX_RUNNING, f"{message}; CI fix round {number} ({task_id}) {running}",
                        [])
        ended = _ended_round(run.ctx, task_id)
        if isinstance(ended, str):
            return wait(CI_FIX_RUNNING, f"{message}; CI fix round {number} ({task_id}) {ended}",
                        [])
        refused = _round_refusal(run.ctx, ended)
        if refused is not None:
            return _await_workflow_patch(run, message, task_id, refused, wait)
        if _round_left_nothing(run.ctx, ended):
            parked = _rerun_wait(own, head, failing_ids, wait,
                                 f"{message}; CI fix round {number} ({task_id}) found "
                                 "nothing to change", run_states=run_states,
                                 after_no_change=True)
            if parked is not None:
                return parked
            rerun_error = _rerun_refused(own, head)
            if rerun_error is not None:
                return run.refuse("checks_failed",
                                  f"{message}, after CI fix round {number} ({task_id}) ended at "
                                  f"this head; its re-run was refused: {rerun_error[:300]}")
        return run.refuse("checks_failed",
                          f"{message}, after CI fix round {number} ({task_id}) ended at this head")
    if run.refused_publish is not None and run.refused_publish[1] == head:
        opener, _, refused = run.refused_publish
        return _await_workflow_patch(run, message, opener, refused, wait)
    parked = _rerun_wait(own, head, failing_ids, wait, message, due=False,
                         run_states=run_states)
    if parked is not None:
        return parked
    stuck = ci_stuck(own, head=head, pull_request=_int_or_none(_mapping(
        _mapping(own.get("metadata")).get(MERGE_WAIT_METADATA_KEY)).get("pull_request")),
        failed=failed, now=utcnow())
    if stuck is not None and stuck["why"] == SAME_CHECK_AFTER_ROUND:
        # The same check failed after a repair round: a next round, or the
        # refusal, would only repeat it. A person's (part of archived issue 2688).
        return run.hand_to_person(stuck)
    asked = _rounds_asked(own)
    if len(rounds) < asked:
        return wait(CI_FIX_PENDING,
                    f"{message}; CI fix round {len(rounds) + 1} of {asked} is due", [])
    parked = _rerun_wait(own, head, failing_ids, wait, message, run_states=run_states)
    if parked is not None:
        return parked
    if asked:
        message += f", after {len(rounds)} CI fix round(s)"
    return run.refuse("checks_failed", message)


def _rerun_wait(own: Mapping[str, Any], head: str, failing_ids: set[int] | None, wait: Any,
                message: str, *, due: bool = True,
                run_states: Mapping[int, str | None] | None = None,
                after_no_change: bool = False) -> ActionOutcome | None:
    """The park a red reading at `head` owes the tick's free re-run, or None.

    `CI_RERUN_PENDING` while a re-run at `head` settles (`_rerun_settling`);
    then, with `due`, `CI_RERUN_DUE` when the head is due one (`_rerun_due`:
    once with none recorded there, up to RERUNS_PER_HEAD_MAX accepted after
    a no_change round, archived issue 3080). One rule for a red reading with no round at the head and
    for a round that ended there with nothing to change (archived issue 2684). `run_states`
    is this reading's Actions runs (`workflow_run_states`): a re-run whose
    run is still going holds past the window (archived issue 3006).
    """
    requested_at = _rerun_settling(own, head, failing_ids, run_states)
    if requested_at is not None:
        return wait(CI_RERUN_PENDING,
                    f"{message}; the failing jobs were re-run at {requested_at.isoformat()}, "
                    "and the re-run has not answered yet", [])
    if due and _rerun_due(own, head, failing_ids, after_no_change=after_no_change):
        return wait(CI_RERUN_DUE,
                    f"{message}; the failing jobs are due a re-run at this head", [])
    return None


def _ended_round(ctx: ActionContext, task_id: str) -> dict[str, Any] | str:
    """The document of a CI-fix round's task that has ended, read ONCE; else why not.

    `_round_refusal` and `_round_left_nothing` decide from it. Each used to
    read it again and take a failed read for "no" (issue 54): a transient
    failure there refused the step `checks_failed` after a round that found
    nothing to change, or whose workflow push was refused -- the misreading
    `_round_running` already refuses (issue 52). An unreadable round waits
    instead, naming the failed read, and MERGE_CI_MAX_SECONDS still bounds it.
    """
    try:
        return _mapping(ctx.fetch_upstream(task_id))
    except Exception as exc:  # noqa: BLE001 - unreadable is no answer: wait, never refuse
        ctx.log.warning("an ended fix round's task could not be read; waiting for it",
                        task_id=task_id,
                        error=ctx.scrub(f"{type(exc).__name__}: {exc}")[:200])
        return f"could not be read: {type(exc).__name__}; waiting"


def _round_left_nothing(ctx: ActionContext, doc: Mapping[str, Any]) -> bool:
    """Whether a CI-fix round's task SUCCEEDED having found nothing to change (archived issue 2684).

    Its `result_summary.no_change` is True (`expected_outputs.left_nothing`):
    the round read the failure as a flake, or one outside the branch, and
    pushed nothing. Only this tenant's task counts. `doc` is the round's
    task as `_ended_round` read it. The round's document is tenant-writable,
    so a forged one can at most park the step once for the re-run, which
    MERGE_CI_MAX_SECONDS bounds.
    """
    if doc.get("tenant_id") != ctx.tenant_id or doc.get("state") != TaskState.SUCCEEDED.value:
        return False
    return left_nothing(doc.get("result_summary")) == NO_CHANGE_SUMMARY_KEY


def _workflow_refusal(doc: Mapping[str, Any]) -> dict[str, Any] | None:
    """A task's workflow publish swarm-api refused WORKFLOW_SCOPE_MISSING, with its patch.

    Read from the task's `result_summary.git`, as the lifecycle's
    `_workflow_push_refused` writes it: `workflow_refused.code`, the patch's
    `workflow_patch` entry and `workflow_paths`. None for any other refusal
    (`fenced` and `api_unavailable` are not a switch a round lacks) or with
    no patch recorded, which would leave the operator nothing to push.
    """
    git = _mapping(_mapping(doc.get("result_summary")).get("git"))
    refused = _mapping(git.get("workflow_refused"))
    patch = _mapping(git.get("workflow_patch"))
    if refused.get("code") != WORKFLOW_SCOPE_MISSING or not patch:
        return None
    paths = git.get("workflow_paths")
    return {
        "paths": [p for p in paths if isinstance(p, str)] if isinstance(paths, list) else [],
        "patch": _str(patch.get("uri")),
    }


def _round_refusal(ctx: ActionContext, doc: Mapping[str, Any]) -> dict[str, Any] | None:
    """`_workflow_refusal` of a CI-fix round's task that ended, when it is this tenant's.

    `doc` is the round's task as `_ended_round` read it. The round's document
    is tenant-writable, so a forged refusal can at most park the step for the
    operator instead of refusing: nothing on the forge changes, and
    MERGE_CI_MAX_SECONDS still ends the wait.
    """
    if doc.get("tenant_id") != ctx.tenant_id:
        return None
    return _workflow_refusal(doc)


def _await_workflow_patch(run: _Run, message: str, task_id: str, refused: Mapping[str, Any],
                          wait: Any) -> ActionOutcome:
    """Park WORKFLOW_PATCH_PENDING: the operator pushes the patch, and the head moves (archived issue 2046)."""
    paths = list(refused.get("paths") or [])
    named = ", ".join(paths[:WORKFLOW_PATHS_NAMED]) or "a workflow file"
    if len(paths) > WORKFLOW_PATHS_NAMED:
        named += f" and {len(paths) - WORKFLOW_PATHS_NAMED} more"
    where = f" ({refused['patch']})" if refused.get("patch") else ""
    run.summary["workflow_refused"] = {"task_id": task_id, "paths": paths,
                                       "patch": refused.get("patch")}
    return wait(WORKFLOW_PATCH_PENDING,
                f"{message}; task {task_id}'s push of {named} was refused "
                f"{WORKFLOW_SCOPE_MISSING}, so a CI fix round could only be refused again: "
                f"an operator pushes {WORKFLOW_PATCH_FILE}{where} to the branch, and this "
                "step reads the pull request again once its head moves", [])


#: The parks a stuck wait does not interrupt: a repair round running, and a
#: re-run settling -- each a fix in flight whose answer is still to come.
_IN_FLIGHT = frozenset({CI_FIX_RUNNING, CI_RERUN_PENDING})
#: `ci_stuck`'s two reasons.
SAME_CHECK_AFTER_ROUND = "same_check_failed_after_round"
ROUNDS_SPENT = "rounds_spent"


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def ci_stuck(own: Mapping[str, Any], *, head: str, pull_request: int | None,
             failed: list[str], now: datetime) -> dict[str, Any] | None:
    """The evidence that this CI wait is a person's, or None (part of archived issue 2688).

    From the step's own record (`merge_wait`, `control.ci_wait_span`;
    `merge_fix`, the tick's): the wait's first park across its re-checks and
    the heads its repair rounds pushed, how many re-checks, the checks
    failing now, the CI-fix rounds run and asked for, and whether the
    default branch is red on the same checks. A person's when

      * a check failing now failed at a head a CI-fix round was claimed at,
        and this head is another: the same check fails after a repair
        round (`SAME_CHECK_AFTER_ROUND`);
      * or the rounds asked for are all spent and the wait is older than
        CI_STUCK_SECONDS (`ROUNDS_SPENT`).

    A step with no rounds asked for keeps MERGE_CI_MAX_SECONDS's bound.
    None, too, for a wait the park about to be made starts afresh
    (`_wait_restarts`): a person's "I'm ready" re-checks, it is not handed
    straight back.
    The record is tenant-writable: a forged one can at most hand the step
    to a person early, which changes nothing on the forge.
    """
    metadata = _mapping(own.get("metadata"))
    wait = _mapping(metadata.get(MERGE_WAIT_METADATA_KEY))
    if _wait_restarts(metadata, wait, head):
        return None
    rounds = _fix_rounds(own)
    asked = _rounds_asked(own)
    round_heads = {str(r.get("head")) for r in rounds if r.get("head")}
    seen = _mapping(wait.get("failed_heads"))
    again = sorted(name for name in failed
                   if isinstance(seen.get(name), list) and (set(seen[name]) & round_heads) - {head})
    started = _stored_instant(wait.get("wait_started_at")) or _stored_instant(wait.get("first_parked_at"))
    waited = (now - started).total_seconds() if started is not None else None
    spent = asked > 0 and len(rounds) >= asked
    if again:
        why = SAME_CHECK_AFTER_ROUND
    elif spent and waited is not None and waited > CI_STUCK_SECONDS:
        why = ROUNDS_SPENT
    else:
        return None
    main = _mapping(wait.get("main_red"))
    main_checks = [str(n) for n in main.get("checks") or [] if isinstance(n, str)]
    return {
        "why": why,
        "head": head,
        "pull_request": pull_request,
        "wait_started_at": started.isoformat() if started is not None else None,
        "waited_minutes": int(waited // 60) if waited is not None else None,
        # This park is the wait's next re-check.
        "re_checks": _count(wait.get("rechecks")) + 1,
        "failed_checks": sorted(failed),
        "failed_again_after_round": again,
        "fix_rounds_ran": len(rounds),
        "fix_rounds_asked": asked,
        "fix_rounds_spent": spent,
        "main_red_on_same": sorted(set(main_checks) & set(failed)) if main_checks else [],
        "main_red_head": _str_or_none(main.get("head")),
    }


def _wait_restarts(metadata: Mapping[str, Any], wait: Mapping[str, Any], head: str) -> bool:
    """Whether the recorded wait ends here, the rule `control.ci_wait_span`
    applies at the next park: the record was left at a head no repair round
    worked from, or a person said "I'm ready" (`human_ready.at`) after it
    started. `ci_stuck` reads the record before that park, so without this a
    person's return was handed straight back to them (review, part of archived issue 2688)."""
    started = _stored_instant(wait.get("wait_started_at"))
    if started is None:
        return False
    previous = wait.get("head")
    if previous and previous != head and previous not in _wait_round_heads(metadata):
        return True
    returned = _stored_instant(_mapping(metadata.get("human_ready")).get("at"))
    return returned is not None and returned > started


def _str_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def ci_stuck_line(evidence: Mapping[str, Any]) -> str:
    """`ci_stuck`'s evidence as one line: how long, how many re-checks, what
    fails, the rounds, and main."""
    waited = evidence.get("waited_minutes")
    hours, minutes = divmod(waited, 60) if isinstance(waited, int) else (None, None)
    span = (f"{hours} h {minutes} m" if hours else f"{minutes} m") if minutes is not None else "an unrecorded time"
    on = f"PR #{evidence['pull_request']}" if evidence.get("pull_request") else "its pull request"
    parts = [f"CI on {on} waited {span} over {evidence.get('re_checks')} re-checks"]
    failed = evidence.get("failed_checks") or []
    if failed:
        parts.append("failing: " + ", ".join(failed[:5]) + (", ..." if len(failed) > 5 else ""))
    asked = evidence.get("fix_rounds_asked") or 0
    if asked:
        parts.append(f"fix rounds {evidence.get('fix_rounds_ran')} of {asked}"
                     + (" spent" if evidence.get("fix_rounds_spent") else ""))
    if evidence.get("failed_again_after_round"):
        parts.append("failed again after a fix round: " + ", ".join(evidence["failed_again_after_round"][:5]))
    if evidence.get("main_red_on_same"):
        parts.append("main is red on " + ", ".join(evidence["main_red_on_same"][:5]) + " too")
    return "; ".join(parts)


def _ci_wait_age(ctx: ActionContext, head: str) -> float | None:
    """Seconds this step has waited for CI at `head`, when past MERGE_CI_MAX_SECONDS.

    `merge_wait.first_parked_at` on the step's own document, written by the
    fenced park (`control.ControlPlane.park_ci_pending`, or swarm-api's
    `attemptstate` CI park on the state routes). The document is
    tenant-writable, so a forged instant can at worst end the step early as a
    refusal, which changes nothing on the forge; an unreadable one waits on,
    and `max_attempts` still bounds the wakes.

    THE INSTANT IS READ IN EITHER SHAPE (archived issue 3033). Direct Firestore hands back
    a datetime; a tenant on the state routes reads its own document through
    `GET state/upstream`, which serves it as JSON (`attemptstate.jsonable`),
    so the same instant arrives as an ISO string. Reading only the datetime
    returned None on every wake of an `eng` merge step (dev's
    `state_via_api_tenants`): task_5c00c810495e4f949212 parked 56 times at
    one head over 13 hours and the 6 h limit never fired.

    THE CLOCK IS THIS HEAD'S. A record left at another head is a wait that
    ended (a fix round or a branch update moved the head), so the wait about
    to park at `head` starts afresh and reads no age; a record naming no head
    is read as this head's. A clock paused by a
    merge-slot or merge-train wait (`ci_paused_at`) counts only to the pause:
    a queue for the slot is not CI time.
    """
    try:
        doc = ctx.fetch_upstream(ctx.task_id)
    except Exception as exc:  # noqa: BLE001 - an unreadable record is no timeout
        _log_unread(ctx, "the step's CI wait is not timed", ctx.task_id, exc)
        return None
    wait = _mapping(_mapping(_mapping(doc).get("metadata")).get(MERGE_WAIT_METADATA_KEY))
    recorded = wait.get("head")
    if recorded and recorded != head:
        return None
    first = _stored_instant(wait.get("first_parked_at"))
    if first is None:
        return None
    paused = _stored_instant(wait.get("ci_paused_at"))
    waited = ((paused if paused is not None else utcnow()) - first).total_seconds()
    return waited if waited > MERGE_CI_MAX_SECONDS else None


def _stored_instant(value: Any) -> datetime | None:
    """An aware instant from a task document: a datetime as Firestore hands it
    back, or the ISO string the state routes serve. Anything else -- naive,
    unparseable, absent -- is None: not one a park wrote."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime) or value.tzinfo is None:
        return None
    return value


def _close_issues(run: _Run, merger: ForgeMerger, number: int) -> None:
    """Close every still-open issue the pull request closes (archived issue 569).

    GitHub's own `closingIssuesReferences`: the issues its closing keywords
    (and manual links) name. A `part of #N` pull request names none, so it
    closes none. An issue in another repository is left alone -- the token's
    reach there is not this step's to assume -- and recorded as such. The
    rules of `scripts/close-merged-issues.sh`, held equal to it, page rule
    included: past one page the page is closed and `issues_beyond_page`
    recorded.
    """
    summary = run.summary
    closed: list[int] = []
    already: list[int] = []
    elsewhere: list[str] = []
    failed: list[dict[str, Any]] = []
    try:
        references = merger.closing_issues(number)
    except forge_mod.ForgeError as exc:
        summary["issues_unread"] = str(exc)[:300]
        return
    note = f"Closed by #{number}, merged by SwarmCloud task {run.ctx.task_id}"
    for issue in references.issues:
        if issue.repository.lower() != merger.full_name.lower():
            elsewhere.append(f"{issue.repository}#{issue.number}")
            continue
        if issue.state.upper() != "OPEN":
            already.append(issue.number)
            continue
        try:
            if merger.close_issue(issue.number, comment=note):
                closed.append(issue.number)
            else:
                failed.append({"number": issue.number, "reason": "the forge refused"})
        except forge_mod.ForgeError as exc:
            failed.append({"number": issue.number, "reason": str(exc)[:200]})
    summary["issues_closed"] = closed
    if already:
        summary["issues_already_closed"] = already
    if elsewhere:
        summary["issues_in_other_repositories"] = elsewhere
    if failed:
        summary["issues_not_closed"] = failed
    if references.total > len(references.issues):
        summary["issues_beyond_page"] = {"total": references.total,
                                         "listed": len(references.issues)}


def provenance(ctx: ActionContext, merger: ForgeMerger, *, number: int, pinned: str) -> str:
    """The squash commit's body and the pull request comment (§5.4). No attribution."""
    return "\n".join([
        f"Merged by SwarmCloud task {ctx.task_id} (workflow {ctx.workflow_id}, "
        f"attempt {ctx.attempt_id}) into {merger.full_name}#{number},",
        f"squashed at {pinned}, the head the workflow pushed or GitHub's update of it "
        "onto the base, with every required check green there.",
    ])
