# Troubleshooting

Ordered roughly by how often each one happens. Start with `make status` — it
already summarises most of what is below in its **Attention** section.

---

## Nothing is running, but the queue is full

```bash
make status
```

Work sits in `READY` while pools are idle. Four causes, in the order the
scheduler itself checks them:

**1. Dispatch is paused by an admin.** This is the cause the scheduler checks
*first* — `scheduler/loop.py` reads it before anything else and stops with
`stop_reason = "dispatch_paused"` — and it is a different mechanism from paused
pools. It lives in Firestore at `control/dispatch`, written by
`POST /v1/admin/dispatch/pause`, and no pool looks any different because of it.

```bash
make status                      # prints "DISPATCH IS PAUSED" and who did it
./scripts/api.sh POST /admin/dispatch/resume '{}'
```

`status.sh` used to read only `tasks`, `leases`, `pools`, `quota` and `tenants`,
never `control` — so an operator following this runbook checked paused pools,
then the Cloud Scheduler tick, then `blocked_by`, and never found it.

**2. Admission is paused at the pool level.** `status.sh` prints paused pools in
the STATE column and in "Attention". Undo with `./scripts/resume-swarm.sh`, which
re-enables exactly what `pause-swarm.sh` recorded. (This is what
`pause-swarm.sh` uses: `enabled=false` on a pool, which
`evaluate_capacity` honours as `MANUAL_PAUSE`.)

**3. The scheduler is not being woken.** Every submission publishes to
`swarm-scheduler-wake`, and a 1-minute Cloud Scheduler tick is the floor. Check:

```bash
gcloud scheduler jobs list --project "$PROJECT_ID" --location "$REGION"
gcloud pubsub subscriptions describe swarm-scheduler-wake-push --project "$PROJECT_ID"
make logs SERVICE=swarm-scheduler
```

A paused tick plus a broken push means nothing drains. If the tick is doing all
the work, the push path is broken — latency will be up to a minute per agent.

**4. A pool you did not expect is the binding one.** Look at `blocked_by`:

```bash
./scripts/api.sh GET "/tasks/$TASK" | jq .blocked_by
```

It names the pool and the reason. `provider:anthropic:tenant:eng` at its limit
looks identical to "the platform is full" from the outside and is not.

---

## Everything is PARKED

Check `park_reason`:

| Reason | Meaning | Fix |
|---|---|---|
| `CREDENTIAL_MISSING` | the tenant has no key for this profile's provider, and no pool account can run the profile for it | `create-secrets.sh --tenant <t> --provider <p> --stdin`, or, when the `parked` event's `detail.account_pool` is `no_accounts_registered`, lend the tenant an account (`PUT /v1/accounts/<id>/lending`). `profile_takes_no_subscription` (every `browser` agent) means only a key will do |
| `PROVIDER_QUOTA_EXHAUSTED` | quota spent | wait for `next_eligible_at`, or raise the cap |
| `PROVIDER_COOLDOWN` | backing off after 429s | wait; check AIMD state |
| `DEPENDENCY_INCOMPLETE` | an upstream workflow step has not finished | check the workflow |
| `BUDGET_EXHAUSTED` | tenant budget spent | raise it or wait for the period |
| `MANUAL_PAUSE` | an operator parked it | `resume-swarm.sh` |

Parked agents cost nothing, so this is rarely an emergency — but
`CREDENTIAL_MISSING` across a whole tenant usually means registration was never
completed.

---

## An agent is stuck in LEASED or DISPATCHED

It holds capacity and nothing is running. The reconciler is designed for exactly
this and runs on a tick:

```bash
make logs SERVICE=swarm-reconciler
gcloud scheduler jobs run swarm-reconciler-tick --project "$PROJECT_ID" --location "$REGION"
```

The reconciler deliberately does **not** treat "LEASED with a fresh lease and no
execution yet" as a fault — dispatch takes time and image pulls take minutes.
An agent becomes a finding only after `dispatch_timeout_seconds` (480; it was 300
until contract request 37 made room for the worker's 200 s startup read).

If the reconciler is running and the agent stays stuck, there are two causes, and
both are the reconciler **refusing on purpose**: it will not release a slot it
cannot prove is free, because releasing early puts a second agent on the same
workspace. A stuck slot can be recovered. A duplicate agent cannot.

**1. The reconciler cannot read the backend the agent is on.** The reconciler
finds the lease, correctly decides the worker is dead, and then **does not act**,
because it cannot see the backend that would prove nothing is running. Every
pass logs `backend unavailable; skipping its findings` for a whole backend, or
`not repairing: the backend that would hold this execution was unreadable` per
lease. Check the pass report. A healthy pass has `findings_suppressed: 0`:

```bash
make logs SERVICE=swarm-reconciler | grep -E 'not repairing|backend unavailable|findings_suppressed'
```

`suppressed[]` names each lease that is being held back, with its `backend` and
`namespace`. `unreadable_namespaces` gives the reason for each namespace. The
alert `swarm-<env>-reconciler-cannot-see-a-backend` fires after three blind
passes on one backend, or after one lease has been held for thirty minutes.

This is the cause behind incident wf_ebb3ab2d65664707a559 (2026-09-24):

* Five browser agents stayed in DISPATCHED for hours with `cancel_requested=true`.
* Their leases held 10 units on each of seven pools.
* The workflow's derived state stayed RUNNING, because the workflow is RUNNING
  whenever any of its steps holds capacity.

The reconciler listed GKE with a **cluster-scope** call, and its only Kubernetes
grant is the namespaced `swarm-reaper` Role. No ClusterRole exists, and that is
deliberate policy (`kubernetes/rbac/worker-rbac.yaml`). The reconciler now reads
each tenant's namespace separately, and it tracks which namespaces it could read.
A GKE 403 now names one namespace, and it means one of two things:

* the namespace does not exist, or
* its `swarm-reaper` RoleBinding does not name the reconciler by **both** its
  email and its numeric uniqueId.

Kubernetes authorises before it resolves, so these two cases look the same (see
[the dispatch 403 note](gke-dispatch-403.md)). When a namespace cannot be listed,
the reconciler asks for the attempt's Job by name:

* **404** proves the Job is gone, and the lease is released.
* **An active Job** gets the verdict a successful list would have given it.
  If its lease is stale (the worker stopped heartbeating), or the Job runs a
  superseded generation, the reconciler fences the generation, kills the Job,
  and only then releases the lease. If its lease is still heartbeating,
  nothing was wrong: the agent was only reported missing because the list
  failed. The reconciler leaves the Job alone and does not count the lease as
  suppressed. A failed list must never kill a healthy agent. Lists fail for
  reasons a single get does not share: API priority and fairness answers 429
  to a LIST, the API server has a 5xx blip, or a Role grants `get` without
  `list`.
* **Another 403** changes nothing.

Unreadability is judged per backend. An unreadable GKE namespace, or GKE as a
whole, holds only findings that could be on GKE. An agent whose runner profile
resolves to Cloud Run Jobs is judged on Cloud Run alone (`namespace: null` in
`suppressed[]`). If such a lease is held, the cause is on Cloud Run, not in the
GKE `namespace unreadable` lines next to it.

**An ended execution is positive proof.** A lease past its TTL whose execution
Cloud Run lists as over (`completionTime` set, nothing running, not
reconciling) is a lost worker. The reconciler fences it, releases it and
requeues it, or fails it once its attempts are spent, with no GET by name.
Proof of absence is still required for an execution that is **missing**: the
GET must answer 404. On 2026-10-03 task_8fce64316ad14fc981fb was held
for five hours because its failed execution counted only as "not active". The
lease then waited on a GET that never answered.

**A worker lost to its own memory limit fails its agent the first time**.
If an attempt's execution ended `OOMKilled` (GKE's reason, or Cloud Run's
"Memory limit of ... exceeded"), or the attempt was reclaimed as silent or dead
while its last heartbeats sat at its memory limit, the reconciler fails the agent
instead of requeueing it, whatever `max_attempts` says. A retry is the same step
at the same size, and it hits the same limit. On 2026-10-21/22,
task_021ff60c26f5440eb9c8 (claude-code, 8 GiB) spent about two hours on three
such attempts: two OOM kills retried at the same size, then a stall at
8.58-8.59 GB of 8,589,934,592 that was reclaimed as "lease silent for 102s".
None of them mentioned memory. The rule follows the disk-eviction precedent
(`count_disk_eviction`), without the one retry.
The `last_error` starts with `reconciled: ran out of memory: the 8 GiB limit
was reached (OOMKilled, exit 137)`, or `... (stalled at the limit; its lease went
silent)`. The `failed` event's `reason` carries the same words, and the
console's failure card reads "Failed: it ran out of memory at its limit". The
end cause stays the frozen `lost_worker`.
"At the limit" means the newest **6** heartbeat samples (30 s of 5-second
points) **all** read at least **98%** of the heartbeat's `memory_limit_bytes`
(`reconciler/memory.py`, `OOM_STALL_SAMPLES`, `OOM_STALL_SHARE`). A container
held at cgroup `memory.max` reads just under the limit, not on it, because the
kernel reclaims page cache to stay below it. A missing sample is not at the
limit. If a heartbeat has no samples (a worker from before the heartbeat-samples change), it counts
only when its `peak_rss_bytes` reaches the limit.
**A node-pressure eviction, or any other lost worker, is still requeued.** Only
the agent's own limit counts. The fix for the agent is a smaller workload (the
issue's workaround was `pytest -n 2`) or a larger runner size, not a retry.

**A worker that never started is evidence too, after a wait.** If the lease
never heartbeated and the attempt never recorded a start, the reconciler repairs
it once the lease is `NEVER_STARTED_RELEASE_SECONDS` (20 minutes) old. It does
this even when the execution cannot be read or will not cancel. The fence is
written in the same transaction as the release, so a container that starts late
exits without running anything. Until then, the hold's `why` gives the time
left. A fenced generation whose lease is still held is named as such.

Executions under a `swarm-` job that carry no task id and no attempt id (CI's
`gcloud run jobs execute` runs) are not the platform's. They are excluded, and
they never make Cloud Run count as unreadable. Only an unfinished one is logged
(`carries no attempt id`), once per reconciler instance, and only inside its first 15 minutes
(`UNATTRIBUTED_REPORT_HORIZON_SECONDS`); a finished one is not logged at all and
is counted as `unattributed_finished` in the pass summary instead.

**A Cloud Run execution that refuses cancellation while no lease names it is
backed off, not retried every pass**. The reconciler records it in the
`reconciler_wedged_executions` collection (one document per execution, keyed by
a digest of its name) and logs `cloud run will not cancel this execution and no
lease holds it; backing off`. It retries the cancel on a backoff that starts at
5 minutes and doubles, capped at 6 hours. A confirmed stop deletes the record.
Each record carries `expires_at`, its next try plus 7 days, and a Firestore TTL
policy on that field removes it; a record the TTL removes is one whose execution
was never confirmed stopped, so if it is still there the next pass records it
again and starts a fresh backoff.

**A hold is never silent.** A lease left past its TTL for longer than
`HELD_LEASE_ALERT_MINUTES` (15) is logged at ERROR as `lease held past its TTL;
capacity is not being returned`, once per lease per hour, with `why`. Every
pass lists it under `held_past_ttl` in the pass report, and `/readyz` reports
`last_pass_held_past_ttl`.

Fix the namespace or the binding. **Do not add a ClusterRole to make the error
go away.** When the reconciler finishes an agent whose cancel was requested, it
finishes it as CANCELLED in the same pass.

**2. Termination could not be confirmed.** The reconciler could see the
execution, asked the backend to stop it, and the backend did not confirm the stop.
Check the reconciler's logs for the termination error, and check the backend
directly:

```bash
gcloud run jobs executions list --project "$PROJECT_ID" --region "$REGION" \
  --filter="metadata.labels.swarm-task-id=$TASK"
```

---

## Pool `active` looks wrong

`active` is only ever mutated inside the admission and release transactions, so a
wrong value means a lease was leaked (released never ran) rather than a counting
bug.

```bash
./scripts/status.sh --json | jq '.leases[] | select(.released_at == null)'
```

Compare live leases against pool `active`. A lease with `expires_at` in the past
and no `released_at` is the leak; the reconciler reclaims it on the next pass.
**Do not "fix" `active` by writing it directly** — a manual write races with
concurrent admissions and loses the race under exactly the load that made you
look.

---

## Workers exit immediately with `generation_fenced`

Working as designed: another attempt owns that agent. The worker checked its
generation before creating a workspace, reading a secret or starting a runner,
and exited without touching the lease — the live lease belongs to the replacement.

It becomes a problem when it is **frequent**. That means the reconciler keeps
deciding live workers are dead, which almost always means:

* `lease_timeout_seconds` is too short for real start-up latency, or
* heartbeats are not reaching Firestore (check worker logs for write errors), or
* image pulls are slower than `dispatch_timeout_seconds` — usually a large image
  or a registry in the wrong region.

---

## An agent was OOM-killed

This should not happen: `requests == limits`, no bursting, no Spot. When it does:

```bash
./scripts/api.sh GET /stats | jq '.resource_usage'   # peak RSS by profile
```

* `oom_near_miss` on recent attempts -> the class is genuinely too small; raise it
  in `swarm_common/profiles.py` (a frozen-module change — raise it rather than
  editing).
* Peaks well under the limit -> something else killed the container. Check for pod
  restarts in `make status`, and for GKE node events.
* `memory guard killed the agent's largest process` in the worker's log -> the
  sampler (`ResourceSampler._guard_memory` in `agent_worker/metrics.py`)
  saw cgroup `memory.current` reach `MEMORY_GUARD_FRACTION` (95%) of
  `memory.max` and SIGKILLed the agent's biggest descendant (its pytest, tsc or
  dev server), never the worker, the runner or the agent CLI. It exists because
  the kernel's OOM killer took the whole container, worker included, and the
  attempt ended `lost_worker` with nothing recorded. The line carries the pid,
  command name, RSS and both cgroup readings; `memory_guard_kills` on the
  `attempt resource usage` line counts them. Repeated kills on one profile mean
  the agent's workload, not the guard, needs to shrink -- or the class is too
  small.

  The victim may also be a command an ENDED session left running under pid 1
  (issue 492). The agent CLI runs a Bash tool command in its own session and
  process group; when the runner stops that CLI (a context-ceiling restart or
  an account swap) the command is re-parented to pid 1, outside the runner's
  tree and group. In the incident one such orphan held 7.8 GiB while the guard
  could only kill the fresh session's tsc and lint, and the kernel took the
  container. So `memory_guard_victim` also weighs every process of the
  worker's uid under pid 1, and everything under it -- never pid 1 itself,
  another uid, a process whose uid could not be read, the worker's own
  children or the worker's own ancestors. The runner also stops such leftover
  commands itself at a context-ceiling or account-swap stop; a guard kill of
  an orphan means one survived that stop or was started some other way.

For reference, the measured baseline for one Claude Code lane was ~2.5 GiB
(claude 1,532 MB + pytest 769 MB + node 207 MB), and `standard` is 8 GiB.

---

## Provider 429s everywhere

```bash
./scripts/status.sh            # provider quota section
./scripts/api.sh GET /providers | jq
```

Expected behaviour: AIMD halves the adaptive target immediately, work parks
rather than sleeping, and the target climbs back after 20 consecutive successes.

If it is **not** recovering: check `quota/{provider}:{tenant}` for a `reset_at`
in the future or a `state` stuck at `EXHAUSTED`, and confirm the quota-refresh
tick is running.

If one tenant's 429s appear to throttle everyone, compare `provider:X` and
`provider:X:tenant:Y` in `status.sh` — and treat a `quota_derived_limit` on the
shared `provider:X` pool while any enabled tenant is healthy as a **regression**,
not as the expected shape. A tenant-attributed observation may only ever lower
`provider:X:tenant:Y`; the shared pool is capped only when every enabled tenant is
stopped. See [quota-management.md](quota-management.md#3-how-a-429-travels). That
state is also self-sustaining: with the shared pool at zero nothing runs, so no
success can arrive to clear it.

---

## Cannot authenticate

```
401 { "error": "domain gmail.com is not permitted" }
```

The token's `hd` claim must be an allowed domain. There is no shared platform
token to fall back on, by design.

```
403 { "error": "caller has no tenant" }
```

Nothing registered for this caller. They get a personal fallback tenant
`u-<local-part>` automatically, so this usually means the tenant document was
never created — run `register-tenant.sh --user <email>`.

**Cloud Identity 403 `SERVICE_DISABLED`** naming gcloud's shared client project:
the `x-goog-user-project: <project>` header is missing. It reads like a
permissions problem and is a billing-project problem.

**Cloud Identity 403 Error(4013) "Insufficient permissions to retrieve
memberships"**: something is calling `groups/-/memberships:searchTransitiveGroups`.
That call does not work in this project, and the platform must not use it — see
[multi-tenancy.md](multi-tenancy.md#2-group-resolution--the-constraint-that-shapes-the-api).

---

## `kubectl` is pointed at the wrong cluster

The scripts refuse to act through a context that is not the swarm's:

```
kubectl is pointed at 'gke_example-project_us-central1-a_peer-cluster',
which is not the swarm cluster.
```

That is another team's live cluster. Fix:

```bash
./scripts/configure-kubectl.sh     # writes build/kubeconfig-<env>.yaml
```

It writes an **isolated** kubeconfig rather than merging into `~/.kube/config`,
and refuses to fetch credentials for any deny-listed cluster.

Also: three `kubectl` binaries exist on the reference machine and the two that
win `$PATH` are 1.22 (EKS) and 1.25 (Docker Desktop). A 1.22 client against a
modern control plane does not fail loudly — it **silently drops fields it does
not understand** from manifests it applies. `scripts/lib/common.sh` resolves
kubectl explicitly and consults `$PATH` last; set `SWARM_KUBECTL` to override.

---

## `make dev` will not start the emulator

```
the Firestore emulator needs a Java 8+ runtime, and this machine has none
```

Verified on the reference workstation: `/usr/bin/java` is Apple's stub that only
offers to install a JRE, so `command -v java` succeeding proves nothing.

```bash
brew install --cask temurin       # then make dev
# or, if your Docker works:
docker compose up firestore
```

On this particular machine the Docker daemon is also broken, so neither local
path runs without installing a JRE first. That is a workstation gap, not a
platform one — the unit tests (`make test`) need neither.

---

## Images will not build

`make build` submits to **Cloud Build**, never the local daemon, because this Mac
is arm64 and every target is amd64 (and the local daemon is broken). If a build
fails:

```bash
gcloud builds list --project "$PROJECT_ID" --region "$REGION" --limit 5
gcloud builds log <BUILD_ID> --project "$PROJECT_ID" --region "$REGION"
```

The generated config is kept in `build/cloudbuild-<target>.yaml` so a failed
build can be reproduced exactly.

`Artifact Registry repository swarm-images does not exist`: run `make infra`
first, or `scripts/build-images.sh --create-repo`.

---

## `make push` refuses to promote

```
trivy found unfixed-excluded HIGH,CRITICAL vulnerabilities; refusing to promote
```

Working as intended — the scan runs **before** a digest is allowed a channel tag.
Rebuild on updated bases (the Dockerfiles pin digests, so bump them
deliberately), or scope the severity for a genuine false positive. Do not use
`--no-scan` to get a release out; that is how an unscanned digest becomes the
thing running in prod.

---

## `make destroy` aborted

That is the guard doing its job. It prints every offender:

```
OFFENDERS -- resources marked for deletion that are not ours:
  theirs.cluster  google_container_cluster  peer-cluster  (deny-listed)
  unlabelled.topic google_pubsub_topic      swarm-scheduler-wake (no managed-by label)
```

Two distinct cases:

* **deny-listed** — the plan targets another team's resource. Stop. Something is
  wrong with state or with the target, and no flag overrides this.
* **no `managed-by=swarm-terraform` label** — one of ours that Terraform created
  without the label. Fix the label in Terraform and re-plan; do not weaken the
  guard.

Verify the guard itself still works with `./scripts/destroy.sh --self-test`.

---

## Terraform state problems

```
Error: Backend initialization required
```

```bash
make bootstrap        # init against gs://<bucket>/infra/<env>
```

There is **one root** (`terraform/infra`) with a tfvars file per environment, and
the state prefix is derived from `ENVIRONMENT`. If you suspect two environments
share a prefix, check before applying:

```bash
gsutil ls "gs://swarm-tfstate-$PROJECT_ID/"
```

State bucket versioning is on, so a corrupted state file is recoverable:

```bash
gsutil ls -a "gs://swarm-tfstate-$PROJECT_ID/infra/dev/default.tfstate"
gsutil cp "gs://...#<generation>" ./recovered.tfstate
```

See [disaster-recovery.md](disaster-recovery.md).

---

## An issue run is stuck in PLANNING or CHECKING

An issue run ([issue-runs.md](issue-runs.md)) moves only when it is read or
ticked, and each state waits on one thing. Read it first -- the read advances
it, so if this alone moves it, nothing was stuck, only unwatched:

```bash
./scripts/api.sh GET "/runs/$RUN" | jq '.run | {state, error, planner_task_id,
  workflow_id, pull_request, ci_fix_round, fix_rounds, writeback_error}'
```

**PLANNING** waits on the planner agent:

```bash
./scripts/api.sh GET "/tasks/$PLANNER_TASK" | jq '{state, park_reason, blocked_by, last_error}'
```

* `QUEUED` / `PARKED` / `READY`: the planner has not been admitted. That is
  capacity on the `claude-code` pools, not the run -- see
  [Nothing is running](#nothing-is-running-but-the-queue-is-full) and
  [Everything is PARKED](#everything-is-parked).
* `RUNNING`: the planner is still planning. A plan is one agent run; wait for it.
* Ended, but the run is still `PLANNING` when you are not reading it: the tick
  is not running for this tenant. A personal `u-` tenant never has one;
  otherwise check `swarm-issue-run-advance-<tenant>`
  ([operations §12](operations.md#12-issue-runs-the-advance-tick-and-reading-a-stuck-run))
  -- paused, missing (the tenant was registered after the last apply), or
  answering an error. A run the tick cannot advance is named in its response
  and in swarm-api's log as `not advanced by the tick (<code>)`.

A planner that wrote no `plan.json`, or one outside the schema, does not
leave the run stuck: it ends `FAILED`, saying why in `error`.

**CHECKING** waits on CI at the pull request's head:

* `pull_request.read_error` set: CI could not be read, and a read that fails
  is **not** a red reading, so the run waits rather than spending a fix round.
  `checks_forbidden` means the tenant's token lacks `Checks: Read` or
  `Commit statuses: Read`
  ([multi-tenancy.md](multi-tenancy.md#what-the-forge-credential-must-be-allowed));
  store a new version with `scripts/create-secrets.sh --stdin` and the next
  read uses it.
* `pull_request.checks: "pending"` for a long time: a **required** check has
  not reported at that head -- a workflow that does not run on `swarm/`
  branches, one waiting for a maintainer to approve it, or a required check
  renamed in CI but not in the branch rules. The run waits for it, by design
  (pending CI never spends a round). Make the check run, or close the pull
  request, which ends the run `FAILED`; there is no cancel route for a run.
* `pull_request.checks: "none"`: nothing is required and nothing has reported.
  After 10 minutes at one head it is read as a repository with no CI and the
  run ends `DONE`.

`FIXING` is a fix round in progress; read the last of `ci_fix_workflows` like
any workflow.

## An issue run shows `writeback_error`

The run went on; its issue did not hear about it. A write-back failure never
fails or blocks a run, because the run's truth is its Firestore document, not
the comment. `writeback_error` is the last failure, redacted, beginning with
its code:

| code | means | fix |
|---|---|---|
| `writeback_forbidden` | the token cannot write there; the sentence names the permission -- usually `Issues: Read and write` (the comments) or `Pull requests: Read and write` (the keyword block) | grant it on the token, store a new version with `scripts/create-secrets.sh --stdin` |
| `writeback_unauthorized` | the token is revoked or expired | the same: a new version of `swarm-tenant-<tenant>-git` |
| `no_forge_credential` | the tenant has no `swarm-tenant-<tenant>-git` secret | create it with `scripts/create-secrets.sh --stdin` |
| `writeback_not_found` | the issue or pull request is not visible to the token, or was deleted | check the token's repository access |
| `writeback_failed` | GitHub or the network failed | nothing; it is retried |

The same write is not retried for five minutes unless what it would write
changes, so a console polling a run with a broken token does not call GitHub
on every poll. After the fix, the next read or tick past that window posts
what was missed, edits the existing comments rather than adding new ones, and
clears `writeback_error`.

## The merge train says `does not board: \`disable auto-merge on a new head\` failed`

The train boards a `ready` pull request only when no check at its head
finished bad, because a red check at the head is either a real defect or
something a person must look at, and the train cannot tell which. The
`disable auto-merge on a new head` job of `.github/workflows/auto-merge.yml`
runs on every push to a labelled pull request, so its own result is one of
those checks: when it ends red, the train refuses the pull request at that
head on every pass, and nothing re-runs the job by itself.

Before issue 390 that job removed `ready` with `gh pr edit --remove-label`,
which exits 1 when there is no label to remove -- and the label is often
already gone by then, because the job decides to run from the event's copy of
the labels (a draft conversion, another run or a person can remove it first).
The job died with no line saying what failed, and a reviewed pull request sat
off the train for no reason.

Now the job removes the label over REST (`gh api -X DELETE
repos/<owner>/<repo>/issues/<n>/labels/ready`, the call
`scripts/merge-train.sh` also uses, since `gh pr edit` fails on this
repository's classic Projects field). When that fails it reads the labels
back: `ready` not there is success, logged as `#<n> carries no ready label:
nothing to remove.` Only a failure with `ready` still on the pull request, or
a read-back that fails too, ends red, and then the log prints the failed
command, its exit code and GitHub's answer, with an `::error::` line naming the
command and the pull request. Read that answer: a 403 is a permission, a 5xx
is GitHub, and a re-run is the fix only for the second.

A failure recorded before the fix stays at that head: a check's result does
not change when the workflow file does. It clears by re-running the failed
`disable auto-merge on a new head` job on that pull request (Actions, the
run, **Re-run failed jobs**): a green re-run replaces the red result at that
head, and the train boards it on its next pass. A re-run replays the original
event, including the copy of the workflow the default branch held then, so if
the old copy fails the same way again, push a new commit: its run uses the
fixed copy, and the train reads only the current head's checks.

## Where to look next

| Symptom | Doc |
|---|---|
| Capacity accounting, limits, fairness | [concurrency.md](concurrency.md) |
| 429s, parking, AIMD | [quota-management.md](quota-management.md) |
| Resume behaviour, lost work | [checkpointing.md](checkpointing.md) |
| Cloud Run vs GKE, dispatch failures | [execution-backends.md](execution-backends.md) |
| `jobs.batch is forbidden` on a browser agent | [gke-dispatch-403.md](gke-dispatch-403.md) — the 403 does **not** mean a permission problem |
| Applying the dispatcher RBAC and redispatching | [runbooks/gke-dispatch-redispatch.md](runbooks/gke-dispatch-redispatch.md) |
| A GKE dispatch failure that survives the obvious fix | [incidents/2026-09-24-gke-dispatch.md](incidents/2026-09-24-gke-dispatch.md) — seven causes behind one error message, and the commands that tell them apart |
| A Cloud Run worker exits 69 at `validate_generation` with `ipv6:... Network is unreachable` | [incidents/2026-09-25-worker-startup-network.md](incidents/2026-09-25-worker-startup-network.md) — the IPv4 connection is the one that failed; the flow-log query that shows it |
| Tenant isolation, secrets, groups | [multi-tenancy.md](multi-tenancy.md) |
| An issue run: why it waits, the tick, the fix-round cap, `Closes` vs `part of` | [issue-runs.md](issue-runs.md) |
| Spend | [cost-control.md](cost-control.md) |
| Rebuilding after a loss | [disaster-recovery.md](disaster-recovery.md) |
| Tool and provider versions | [versions.md](versions.md) |
