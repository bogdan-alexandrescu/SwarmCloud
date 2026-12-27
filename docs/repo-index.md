# Registered repositories and the repository index

**Status: PROPOSED 2026-10-04, design and mock-ups only (functionality wave 4,
lane RI0).** Nothing described here is built. The owner asked on 2026-10-04
for "a section where we register new repos to work in and we have an agent
index the repo on a set interval or when a new change is detected and
provides that context to any planning job that is given an issue to work on
... Including what tests should be run based on the committed change about to
be turned into a PR". This document is the design that request needs before
any code, so the owner can pick; the screens are drawn, in three variants
each, in [web-ui/mockups/repositories.html](web-ui/mockups/repositories.html).
The frozen-contract half is one request, written out in §6.3 for filing; it
is not filed by this lane.

**Revised 2026-10-04 by the owner, second pass (lane RI0b, drawn
2026-10-05):** symbols from tree-sitter, LSP-resolved call graphs, a graph
explorer, test selection for merge, and git tokens per repository and per
user. The section "Revised 2026-10-04 (owner): AST and LSP" below lists what
changed and where; still nothing is built and the status stays PROPOSED.

**Extended 2026-10-08 (lane GNX):** how agents use this index's graph (planner,
implementers, reviewers, fixers, merge, observer, console, orchestrator), and
GitNexus measured against the indexer, are in
[design/knowledge-graph.md](design/knowledge-graph.md). That design amends
request (A) of §6.3 rather than adding a request.

How agents come to learn a repository, graphify evaluated and a staged plan:
[design/repository-knowledge.md](design/repository-knowledge.md).

**Related 2026-12-06 (design, nothing built):** a layer of Markdown sections, their edges to files, symbols and other sections, and an overview of each repository, all built in the index job without a language model, are designed in [design/document-layer.md](design/document-layer.md).

**Related 2026-10-09 to 2026-10-11:** a step whose commit was already
known cloned it from a one-commit bundle under
`tenants/<tenant>/bundles/<repo_id>/`, keyed by the same `repo_id` as this
index. The bundles were retired on 2026-10-11, once plain forge clones
measured faster, and every clone is the forge's again. The index job never
read or wrote them. See [clone-bundles.md](clone-bundles.md).

What the design settles, in one line each, with the section that carries the
detail:

* **A registered repository is a per-tenant Firestore document** naming one
  GitHub `owner/repo`, its default branch, the runner profiles allowed to
  work in it and its index schedule. The credential is the tenant's existing
  `swarm-tenant-<tenant>-git` secret, never a new one (§1).
* **The index is a JSON document plus a rendered summary**, keyed by the
  commit sha it describes, stored under the tenant's own GCS prefix, with a
  hard size budget so it always fits a planner's prompt (§2).
* **An index run is an ordinary agent**: queued, admitted, leased and counted
  like any other, so a tenant's indexing competes with its own work and with
  nobody else's (§3).
* **The issue-run planner gets the index of the issue's repository**; any
  other step asks for it by name; a `tests:select` query maps a diff's
  changed paths to the tests that cover them (§4).
* **An index older than the head it describes says so**, every time it is
  served, and is never silently treated as current (§5).
* **Phase 1 needs no frozen-contract change.** Staging the index into an
  arbitrary step's workspace (phase 2) needs one runner input on
  `claude-code` and `codex`, which is a request, not an edit (§6.3).
* **(RI0b) Symbols and a call graph, below the file**: tree-sitter symbols and
  LSP-resolved edges with evidence and confidence, stored as graph shards per
  commit under the tenant's prefix (§2.5, §3.5).
* **(RI0b) An impact query and a selected-tests gate**: a diff becomes a test
  plan with a reason per test (§4.3a); three policies for making it the merge
  gate are written out for the owner, not decided (§4.4).

---

## Revised 2026-10-04 (owner): AST and LSP

The owner read RI0's design and mock-ups on 2026-10-04 and took four
decisions. Lane RI0b folds them into the sections they touch; this section
says what changed and where, so a reader of RI0's version can find it.

* **(a) The index goes below the file.** Beside the file-level map, the
  indexer builds an **AST symbol table** with tree-sitter — functions,
  classes, methods and routes, with their line ranges, per language — and
  **LSP-resolved call graphs**: type-resolved definitions and references from
  each language's own server, pyright for Python, tsserver for TypeScript and
  JavaScript, gopls for Go and terraform-ls for HCL. The owner accepted about
  ten times RI0's extractor time and per-language tooling for it. The index
  gains three layers, `symbols`, `call_edges` (every edge carrying its
  evidence — `lsp`, `ast`, `import`, `naming` or `co-change` — and a
  confidence) and `symbol_test_map` (which tests reach which symbols through
  the resolved call graph): §2.1 and §2.5. How they are produced, with the
  budget, the timeouts and the fallback for a language no server covers:
  §3.5. Where they are stored, as graph shards per commit under the tenant's
  own prefix: §2.5.
* **(b) The graph is visible in the console**: a graph explorer in the
  repository section (module dependency graph, a symbol's call graph, a
  test-map view), drawn in three variants in the mock-ups, sections 8-11.
* **(c) The AST chooses the tests a pull request must pass.** The
  commit/PR impact query (§4.3a) turns a diff into changed symbols, their
  transitive callers and the tests that cover them, each with a reason; §4.4
  sets out three policies (P1, P2, P3) for how that selection becomes what a
  pull request must pass before the merge step (lane M1a) may merge it.
  The policy is the owner's to pick, by picking a screen.
* **(d) Git tokens per repository and per user, and what each can do.**
  Written as a sibling document, [git-tokens.md](git-tokens.md), because a
  forge token is used by every agent that clones or publishes, registered
  repository or not. §1 here points to it.

The API sketch (§6) gains the graph, symbol and impact routes and the
selection policy; the frozen-contract section (§6.3) gains requests (C) and
(D); the build plan (§7) makes RI3's extractor tree-sitter and adds the LSP,
graph-storage, impact, selected-tests and graph-explorer lanes.

---


## 0. Why a registry at all

Today a repository is not a thing the platform knows about. It is a string on
an agent: `TaskCreate.repository_url`, checked by one rule,
`check_repository_url` (`apps/swarm-api/swarm_api/validation.py::check_repository_url`), which
accepts any https, ssh or `git@` URL that carries no credential. An issue run
derives its repository from the issue reference (`IssueRef`,
`apps/swarm-api/swarm_api/validation.py::IssueRef`; GitHub only, `ISSUE_FORGE_HOSTS`)
and reads the forge for that one run: the issue for the preview, and the
repository's open issues and pull requests for the planner
(`read_open_work`, `apps/swarm-api/swarm_api/forge.py::read_open_work`). Nothing outlives
the run. Every planner therefore starts from nothing: it clones the
repository and spends the first part of its budget discovering the layout,
the test conventions and the territory rules that the previous planner on the
same repository discovered an hour earlier.

That is the cost the owner's request removes. Anything that runs on a
schedule or reacts to a push needs something to hang the schedule on, and
"the set of repository URLs that happen to appear on recent tasks" is not a
set anyone chose. So the index needs a registry, and the registry is the
smallest thing that can carry a schedule, a credential reference and a
default branch.

---

## 1. A registered repository

A registered repository is a **per-tenant** record: tenant `eng` registering
`example-org/example-api` says nothing about tenant `ops`, which may register
the same repository and gets its own record, its own index and its own index
runs (§2.4 says why indexes are not shared).

| field | meaning | why it is there |
|---|---|---|
| `repo_id` | `repo_` + the first 16 hex of sha256(`tenant_id` + `github.com/` + lower-cased `owner/repo`) | deterministic, so registering twice is idempotent, and a Firestore id cannot contain `/` |
| `tenant_id` | the owner of the record | every read compares it with the caller's tenant and answers a mismatch with the same 404 as a missing record, as `issue_runs` does |
| `forge` | `github` — the only value accepted in phase 1 | the issue fetch, the preview and `read_open_work` all read GitHub's API and nothing else; a second forge is a second client, not a field |
| `owner/repo` | stored as `owner` and `repo`, validated with `IssueRef`'s owner and repository patterns | one spelling with the issue runs, so an issue run finds its registration by equality, not by URL parsing |
| `repository_url` | derived, `https://github.com/<owner>/<repo>`, and passed through `check_repository_url` | a registration must name a URL an agent would have accepted, so nothing the registry hands an agent is refused later |
| `default_branch` | read from the forge at registration, overridable by an admin of the tenant | the change trigger watches it and the index describes its head; a fork that works on `develop` says so here |
| `allowed_profiles` | runner profile **names** that may work in the repository, default `["claude-code"]` | a registration narrows what a tenant runs against a repository; it never widens what a profile is (invariant 10) |
| `index` | the schedule and trigger settings of §3, plus a pointer to the current index (§2.3) | the registry is where a schedule lives |
| `created_by`, `created_at`, `updated_at` | the caller's email and timestamps | the record of who asked |

**The credential is the tenant's existing forge token,
`swarm-tenant-<tenant>-git`, by name.** It is the secret the worker clones and
publishes with, that swarm-api already reads through
`SecretManagerForgeTokens` (`apps/swarm-api/swarm_api/forge.py::SecretManagerForgeTokens`) for the
issue preview and the open-work read, and that `scripts/create-secrets.sh
--stdin` stores. Registration does not accept a token, does not store one,
and does not echo one: the record holds no credential field at all.
Registering a repository the token cannot read is refused at registration,
by a read of `GET /repos/{owner}/{repo}` with the tenant's token, answering
`no_access` with the secret's name and no part of its value. Registration is
also where `default_branch` comes from, so the read is not extra work.

**Revised 2026-10-04 (owner): a repository may have its own token, and a
user may have theirs.** [git-tokens.md](git-tokens.md) designs a token
registry with three scopes — tenant default (today's `-git`), per repository,
per user — the order in which an agent resolves one, the Secret Manager naming
that keeps each under the tenant (invariant 9), and a server-side view of
what each token can do in each repository. The registration record still
holds no credential field: a per-repository token is a separate record that
names the registration's `repo_id`, and the read at registration uses
whichever token resolves for the registering admin under the order the owner
picks (git-tokens.md §3.1). The repository's Settings show that token and its
capability row (mock-ups, section 11).

**Built for the onboarding epic (read 2026-10-09): a person's own slots, and who keeps the
tenant token.** Onboarding ([onboarding.md](onboarding.md)) built the per-user
half of that registry. A person who connects GitHub gets an App slot,
`git-u-<16 hex>`. For an org that will not install the App, they get a second
slot per owner, `git-u-<16 hex of email|owner>`
(`apps/swarm-api/swarm_api/gittokens.py::owner_suffix`), holding their own
fallback token for that owner. Registration's read uses the caller's own
connection when the route resolved one, and the tenant token otherwise
(`apps/swarm-api/swarm_api/repositories.py::register`). Granting a repository
under Access registers it for the tenant if nobody had. The record still holds
no credential field. An agent's credential is decided at submission, not by the
registration:

* **A person** runs with their own slot on a repository they granted, `read`
  or `write`. Once `REPOSITORY_GRANTS_ENFORCED` is on (dev, from
  `var.repository_grants_enforced`), a person's agent on a repository they did
  not grant is refused, 403 `REPOSITORY_NOT_GRANTED`. While it is off, it runs
  with the tenant token.
* **A service submission keeps the tenant token**, `swarm-tenant-<tenant>-git`.
  This includes this document's own index runs (§3.1), which repository
  indexing submits as a service
  (`apps/swarm-api/swarm_api/repoindex.py::RepoIndex._start`), and the
  schedules. The agent shows its credential as tenant token, service
  submission. So the index of a repository keeps working for a tenant whose
  people have not all connected, and indexing never needs a person's grant.

So the tenant token cannot be retired while the tenant indexes repositories:
step 2 of "retire the tenant token" in [git-tokens.md](git-tokens.md) ("Built
for the onboarding epic") checks for exactly this, and the index runs are its commonest
reader.

**How it relates to today.** Nothing that works today changes. An agent with a
`repository_url` that no registration names still runs exactly as it does:
the registry is opt-in context, not a gate. Where a registration exists, three
things use it: an issue run looks up the registration whose `owner/repo`
equals its `IssueRef.repository` and, finding one, gives its planner the index
(§4.1); an agent whose `repository_url` matches a registration may ask for the
index by name (§4.2); and the console's Repositories section lists them. Phase
1 does **not** make `allowed_profiles` a submission check for agents that do
not use the index; turning the registry into a gate is a product decision the
owner may take later, and the field exists so it can be taken without a
migration.

---

## 2. The index

### 2.1 What it contains

The index is what a competent engineer would write on their first day in the
repository, as data. Every field answers a question a planner or an
implementer otherwise spends tokens answering:

| key | content | question it answers |
|---|---|---|
| `commit_sha`, `branch`, `built_at`, `kind` (`full` / `incremental`), `base_sha` | what the index describes | "is this about the code I am looking at?" (§5) |
| `modules` | one entry per package or top-level directory that holds code: `path`, `language`, a one-line `purpose`, `files`, `lines` | "where does X live?" |
| `entry_points` | executables, service mains, CLI commands, workers, `create_app()` factories, with `path` and how they are started | "what runs?" |
| `routes` | public APIs: HTTP routes (`method`, `path`, handler `file`), exported library symbols, MCP tools | "what do callers depend on?" — the impact question |
| `test_layout` | test roots, frameworks, how each suite runs, what needs an emulator or credentials | "how are tests organised here?" |
| `test_map` | source path globs → the tests that cover them, each edge with its `evidence` (`import` / `naming` / `co-change` / `declared`, and `ast` / `lsp` from the graph); the file level, with `confidence` and `also_evidence`, is in the graph (§2.5, "The test map") | "which tests does this change need?" (§4.3) |
| `territory` | ownership hints read from the repository: CLAUDE.md track tables, CODEOWNERS, frozen directories, "do not edit" notes, quoted with their source file | "may I edit this, and who do I tell?" |
| `commands` | build, lint, test and CI commands, read from Makefile, `package.json`, `pyproject.toml` and the CI workflows, each with its source | "how do I prove it works?" |
| `hot_spots` | the files changed most in the last 90 days of the default branch, with change counts and the paths most often changed together | "what is fragile, and what else moves when this moves?" |
| `notes` | at most 20 one-line facts the indexer judged a newcomer must know (an invariant, a frozen contract, a known trap) | "what will bite me?" |
| `symbols` *(revised 2026-10-04)* | per language, every function, class, method and route tree-sitter finds: `id` (`<path>#<qualified name>`), `kind`, `path`, `start_line`, `end_line`, `language`, `exported`; for a route also `method` and `path` | "where exactly is X defined, and how big is it?" |
| `call_edges` *(revised)* | caller → callee and reference edges between symbols, each with `kind` (`call` / `reference` / `inherit` / `route_handler` / `import`), its `evidence` and a `confidence` from 0 to 1 | "what calls this, and how sure are we?" — the impact question at symbol level |
| `symbol_test_map` *(revised)* | for each symbol, the tests (test functions, as symbols) that reach it through `call_edges`, with the `depth` of the shortest path and the path's confidence | "which tests exercise this function?" (§4.3a) |
| `languages` *(revised)* | per language: files, the tree-sitter grammar used, the language server and its status (`ok` / `partial` / `unsupported` / `failing` / `timed_out`), how many files it covered and what the index fell back to | "how far can I trust the graph for this language?" |

`modules`, `test_layout`, `test_map`, `commands` and `hot_spots` are computed
mechanically (§3.4), and so are `symbols`, `call_edges`, `symbol_test_map`
and `languages` (§3.5); the one-line purposes, `territory` and `notes` are the
agent's reading. Every entry that came from a file names the file, so a
consumer can check a claim rather than trust it.

### 2.2 Format and size budget

Two objects per indexed commit:

* **`repo-index.json`**, the structured index, schema `swarm.repo-index/v1`,
  at most **512 KiB**. Validated by the API against a pydantic model
  (`RepoIndexSpec`, phase 1 lane RI2) the way `plan.json` is validated against
  `PlanSpec`: an extra key is refused, naming it, and every list has its own
  bound (`modules` 400, `routes` 1,000, `test_map` 4,000 edges, `hot_spots`
  50, `notes` 20), so one huge field cannot spend the whole file.
* **`repo-index.md`**, the rendered summary, at most **24 KiB**, rendered by
  the API from the JSON (never written by the agent, so it cannot say
  something the JSON does not). 24 KiB is chosen against the planner's prompt:
  `MAX_PLANNER_PROMPT_BYTES` is 64 KiB
  (`apps/swarm-api/swarm_api/issueruns.py::MAX_PLANNER_PROMPT_BYTES`) because the claude-code runner
  passes the prompt as one argv string and Linux refuses one argument over
  128 KiB. The open-work section, the instructions and the summary together
  must fit; 24 KiB leaves the open work more than half the remaining budget.
  When the rendering would exceed it, the renderer drops whole sections from
  the end of a fixed order (notes, hot-spots, routes beyond the first 100) and
  says what it dropped, the way the open-work section says "N more open items
  not shown".

**Revised 2026-10-04: the graph is not in the 512 KiB document.** A
2,000-file repository has tens of thousands of symbols and a few hundred
thousand edges, which no prompt budget holds. `repo-index.json` carries only
the graph's summary — symbol and edge counts per language, the `languages`
table, the 100 most-called symbols and the routes — and points at the graph
shards of §2.5 by their manifest's digest. The planner's 24 KiB rendering
is unchanged; a consumer that needs the graph asks the impact or symbol
routes (§6.1), which read the shards.

A repository too large for the budget is still indexed: the JSON keeps the
module map and the test map at directory granularity and says so in
`truncated: ["modules", ...]`. A truncated index is honest about it; it is
never padded to look complete.

### 2.3 Where it lives, and how it is versioned

**Revised 2026-10-06 (owner decision, lane IX3).** The index has its own home
under the registration's prefix, beside its graph, and the bucket's lifecycle
never touches it:

    tenants/<tenant>/tasks/<task>/attempts/<attempt>/artifacts/repo-index.json   the artifact, as written
    tenants/<tenant>/repos/<repo_id>/index/<commit_sha>/repo-index.json          the kept copy
    tenants/<tenant>/repos/<repo_id>/graph/<commit_sha>/manifest.json            the graph (§2.5)
    tenants/<tenant>/repos/<repo_id>/graph/blobs/<sha256>.jsonl.gz

**Why the artifact alone was not enough.** The first cut kept the index only
as the agent's artifact, on the argument that the artifact lifecycle
(`artifact_retention_days`: 14 in dev, 180 in prod) outlived the longest
schedule a registration may set. Reading the lifecycle again showed two rules
that did not care about schedules: `SetStorageClass NEARLINE` at 14 days on
`matchesPrefix ["tenants/"]`, which put every index and every graph blob in
Nearline -- a retrieval fee on each read, while planners read them on every
run, and a 30-day minimum charge on each deletion -- and the customTime
`Delete`, unprefixed, which the worker's stamp would have pointed at anything
it wrote under `repos/`. A registration whose interval is `off`, or a base an
incremental run builds on, outlives a 14-day artifact anyway.

**Who writes what.** The worker uploads repo-index.json as the agent's
artifact, then copies the uploaded object -- read back, so byte for byte --
to `index/<commit_sha>/` (`agent_worker.lifecycle._index_keep_copy`; the
commit is the signed `repository_ref`, the repo_id is derived from the signed
`repository_url`, never from metadata). swarm-api cannot write it: it holds
`roles/storage.objectViewer` on the bucket and nothing more, by design, and
this change adds no IAM. The path is under `tenants/<tenant>/`, which the
tenant's own worker account may already write (invariant 9).

**Versioned by commit sha.** When an index run succeeds, swarm-api validates
the JSON, renders the markdown, and in one Firestore transaction writes an
`index_versions/{commit_sha}` entry under the registration (agent, attempt,
`json_object` naming the artifact, the JSON's sha256 digest as the masked
reader serves it, `kind`, `built_at`) and moves
`repositories/{repo_id}.index.current_sha` to it — **only if** the new sha is
the branch head or a descendant of the current one, so a slow full run
finishing after a newer incremental one cannot move the pointer backwards.
Since IX3 the entry also records `repo_id`, `index_object` -- the kept copy's
key -- and `object_digest`, the sha256 of its raw bytes, but only when the
copy is the artifact byte for byte; otherwise both are null and the version
is read from the artifact, exactly as before.

**Reading a version.** `RepoIndex.read_version` reads the kept copy first:
its key is rebuilt from the caller's tenant and the entry's repo_id and sha
and must equal the recorded one (a version document cannot point the read
anywhere else), its bytes must match `object_digest`, it is masked as the
artifact reader masks a whole JSON artifact, and the result must match the
promoted digest -- which is what proves the copy served is the document
promotion validated. When there is no copy (a version promoted before IX3),
or it does not match, the artifact is read and digest-checked as before; a
copy that was rewritten while the artifact is gone is refused
(`index_digest_mismatch`), never served. An incremental run's base is staged
the same way: the copy first, then the artifact, each checked against the
promoted digest (§3.4).

**Retention.** Each repository keeps its own number of past versions,
`index.keep_versions` (1-100, default 20, the old constant `KEPT_VERSIONS`),
set on its Settings tab through `PATCH /v1/repositories/{repo_id}` by the
members who may change its trigger (lane INDEX-RETENTION, owner 2026-10-20:
"Retention should be set from repository settings section for each
repository"). The promoted version and the run's own are kept on top.
swarm-api deletes older `index_versions` entries at promotion
(`_prune_versions`, with the repository's value). Their objects under
`repos/` are deleted by the **next index run's sweep**, run as the tenant's
worker account -- the only identity that may delete there -- because
promotion runs in swarm-api, which may not.

**Who names what is kept.** swarm-api does, when it submits the run: the
repository's newest `keep_versions` versions, the promoted `current_sha` and
the run's own commit (`repoindex.kept_commits`), on one line of the SIGNED
prompt (`KEEP_LINE`, beside `BASE_LINE`). The worker reads no database for
it. Until 2026-10-20 the worker read `index_versions` from Firestore itself;
for a tenant not switched to the state routes that read was PermissionDenied
on every run (logged since at least 2026-10-15), so no keep set was ever
passed and nothing was ever retired: measured on peer-app
(repo_d754779d0cf31b44), 163 manifests and about 880 MB were held where 20
versions were kept. Without the line -- a run submitted before this, or one
whose versions swarm-api could not read -- the sweep does not run, and the
run's `index_sweep` phase says why.

**The sweep is its own phase.** The graph write runs `write --no-sweep`; the
worker then runs `swarm-repo-graph sweep --keep-commit ...` as the
`index_sweep` phase, with its own reserve (5% of the run's timeout, at least
60 s, plus what the write left of its 10%). On peer-app the write's own
sweep timed out in 19 of 19 runs, reading 163 manifests one at a time after
a write of 86-97 s. The sweep is best effort: a sweep that fails or runs out
of time is recorded with its reason and never fails the run. It deletes
every other commit's manifest and index copy older than a day, then every
blob no remaining manifest names (`repo_graph_shards.sweep`), reading the
kept manifests four at a time (`SWEEP_READ_PROCESSES`). One sweep deletes at
most 2,000 objects (`MAX_SWEEP_DELETES`), in batched `gcloud storage rm`
calls; a backlog is worked off over the following runs, and a retired
manifest past the bound still protects its blobs until it goes. Every key it
deletes is checked to be under `tenants/<tenant>/repos/<repo_id>/`. Its
report -- copies (manifests) and bytes deleted, copies and bytes still held
-- is kept on the phase record, and swarm-api copies it to the run
(`retention`, on `GET .../index/runs`) and to the registration
(`index.retention`), which the Settings tab reads as "held now". Lowering
`keep_versions` frees objects at the next run; raising it never brings back
what was deleted. Deleted objects become noncurrent versions, which the
bucket's noncurrent rules remove (3 newer versions, or 30 days).

**The lifecycle, per prefix** (`terraform/modules/storage/main.tf`). The two
rules on live objects keep `repos/` off the clock in two different ways,
because GCS `matchesPrefix` can only include, never exclude:

* **Nearline** lists `tenants/<t>/tasks/` and `tenants/<t>/verdicts/` for
  every tenant in the Terraform tenants map (`aged_prefixes`), instead of
  `tenants/`. With no tenant at all the rule is omitted, because an empty
  `matchesPrefix` would match every object.
* **The customTime Delete stays bucket-wide**, unprefixed, as it was before
  IX3. A per-tenant prefix list there would take every tenant outside the
  map off the clock for good -- above all the personal tenants (`u-<slug>`)
  the API creates at runtime, which Terraform never lists. `repos/` is out of
  its reach because nothing there carries a customTime: the worker stamps one
  on every upload except a checkpoint's and anything under
  `tenants/<t>/repos/` (`agent_worker.objectstore.is_repos_key`), and the
  graph writer's `gcloud storage` uploads set none. GCS never matches
  `daysSinceCustomTime` against an object without one.

| prefix | Nearline at `nearline_after_days` | Delete at `artifact_retention_days` after customTime | noncurrent cleanup |
|---|---|---|---|
| `tenants/<t>/tasks/` (artifacts, logs, checkpoints), `<t>` in the map | yes | yes (checkpoints carry no customTime) | yes |
| `tenants/<t>/verdicts/`, `<t>` in the map | yes | yes | yes |
| `tenants/<t>/tasks/`, `tenants/<t>/verdicts/`, `<t>` **not** in the map (runtime personal tenants, a tenant registered by `scripts/register-tenant.sh` alone) | **no** | yes | yes |
| `tenants/<t>/repos/` (index copies, graph), every tenant | **never** | **never** (no customTime) | yes |

So a tenant outside the map loses only the cold-storage step: its task
objects stay in Standard until the Delete removes them -- a storage-class
cost difference, nothing kept forever. Adding it to the map puts it back on
Nearline.

`tests/terraform/artifact_lifecycle.tftest.hcl` evaluates the Nearline
rule's prefixes against keys under `repos/` (must match none) and under
`tasks/` and `verdicts/` (must match), holds every live Delete to customTime
alone (no `age`, no `created_before`), and checks the Delete reaches a
personal tenant's task key; `tests/unit/worker/test_repos_objects_carry_no_custom_time.py`
holds the worker's side: nothing it writes under `repos/` is stamped, and
agent artifacts, logs and verdicts still are.

**After an unregister** nothing deletes `tenants/<t>/repos/<repo_id>/`: no
lifecycle rule reaches it and no index run sweeps a registration that no
longer exists. Those objects stay until deleted by hand.

### 2.4 Why two tenants on one repository do not share an index

It would halve the indexing cost, and it is refused. A shared index is an
object one tenant's agent wrote and another tenant's agent reads: a channel
between tenants, which invariant 9 exists to close. Two tenants can also see
different things in one repository (one token may read a private submodule
the other cannot), so a shared index would leak what one tenant's credential
could reach. The cost of indexing twice is paid instead.

### 2.5 The symbol and call-graph layers (revised 2026-10-04, owner)

**Evidence and confidence.** Every edge says how it is known, and that
decides how far a consumer may lean on it:

| evidence | how it is produced | confidence |
|---|---|---|
| `lsp` | the language server resolved the call site to a definition (`textDocument/definition`, call hierarchy) | 0.95; 0.8 when the server resolved it through an inferred, not declared, type |
| `ast` | tree-sitter saw a call whose name matches exactly one definition in scope or in an imported module, but no server confirmed it | 0.6 for a unique match; 0.3 when several definitions share the name (each gets an edge) |
| `import` | the file imports the module the symbol lives in; no call was resolved | 0.4 |
| `naming` | the convention `src/x/y.py` ↔ `tests/**/test_y.py`, `foo.ts` ↔ `foo.test.ts` | 0.3 |
| `co-change` | the two files changed together in at least 5 of the last 90 days' commits | the pair's Jaccard support, capped at 0.5 |

An edge found by more than one method keeps the strongest evidence and lists
the others. Confidence is a number so the impact query can bound a path by
the product along it, and it is shown, never hidden, so "the graph says no
test reaches this" can always be answered with "through an `ast` edge at
0.3".

**The test map (revised 2026-10-07, QA findings G4-04 to G4-07).** The
file → test map has three more ways to know an edge than the call graph,
because what a test exercises is often reached by a path, not an import:

| evidence | how it is produced | confidence |
|---|---|---|
| `path-ref` | the test file names a repository path in a string literal — `REPO / "scripts" / "lib" / "common.sh"`, `"kubernetes/"`, `spec_from_file_location(…, "images/…/repo_index_extract.py")`, a `.tftest.hcl`'s `source = "../../terraform/infra"` (resolved from the root, then from the test's directory). A directory gives a `<dir>/**` source | 0.35 |
| `path-ref` (module) | a `.tftest.hcl` names `module.<name>` of a root it runs by path, and that root's `module "<name>" { source = "../modules/x" }` names the module directory | 0.3 |
| `declared` | every test under a `test_layout[].root`, for each of its `covers` globs that matches a listed source file — the layout the agent last wrote, read from the staged base index | 0.2 |

and the call graph gains one fallback for tests: a Python `obj.method()` in
a test, with no import or type to resolve it by, resolves to the method of
that name when exactly one class in the repository defines one (`ast`, 0.3).
That is what connects `Scheduler._admit_one` to the tests that call it on a
fixture-built scheduler. A name two classes define gives no edge.

*Test-side files are never a source.* A file is test-side when a directory
on its path is `tests`, `test`, `__tests__` or `testdata`, when it is
`conftest.py`, or when it lies under a `test_layout[].root`. The helpers,
conftest and fixtures a suite imports used to be counted as covered source
(`tests/unit/control_plane/**` had 200 edges); they are now neither a test map
source nor a symbol the symbol test map reports as covered. The extractor's
`test_coverage` says how many modules are source, which are not and why
(`test`: every file test-side; `build`: every file a Dockerfile, a Makefile
or not source), and which source modules have no edge — the honest
denominator: the QA pass of 2026-10-07 counted about 48 source modules among
the 83 this repository's index listed.

*Where the file level lives.* `repo-index.json` holds at most 4,000 edges
(§2.2). The extractor no longer cuts the file-level map to that bound: the
graph carries it whole (up to 200,000 edges, `file_test_map` in the graph's
`truncated` past that), as `tests` on each source file's row in the `files`
layer — `{test, evidence, confidence, also_evidence}` — so a reader pages it
by the file's module shard, as it pages symbols. The index holds the file
level when it fits; over 4,000 edges or over its byte budget it goes to
directory granularity first, which merges a directory's duplicate
(source, test) pairs, and only then cuts entries.

*What a cut keeps.* Entries are kept round by round across sources — every
source's strongest edge, then every source's second — not most-confident
first. Confidence-first cut every `naming` edge before any `import` edge,
and the `naming`, `path-ref` and `declared` edges are exactly what connect a
module no import reaches.

*The vocabulary `repo-index.json` is served in.* `RepoIndexSpec` accepts
`declared`, `lsp`, `ast`, `co-change`, `import` and `naming`; an agent that
copied `path-ref` into the index would have the whole index refused at
promotion. So the index reports a `path-ref` edge as `declared` — the test
names the path it exercises — with `path-ref` in its `also_evidence`; the
graph keeps `path-ref`. Adding `path-ref` to `swarm_api.repoindex.Evidence`
is a change request, not done here.

*History is read, not assumed.* An index run's clone holds the window the
hot spots and co-change read: one commit deep, then `git fetch
--shallow-since=<head − 90 days>` and `--deepen=1` for the parent past it
(`agent_worker/gitops.py` `deepen_history`, asked for by
`indexrun.clone_history_days`). Bounded by date: the cost is the window's
commits' trees and blobs and no older ones — and the checkout, which the
attempt's periodic checkpoints carry, grows by that pack. A shallow history's
boundary commit is never counted: git shows it as adding every file it
holds, which is how a one-commit clone reported every hot spot as
`changes: 1`. A clone the deepen could not reach says `available: false` with
the reason, and `window_covered` says whether the counts span the whole
window.

**Graph shards, per commit, under the tenant's own prefix.**

    tenants/<tenant>/repos/<repo_id>/graph/<commit_sha>/manifest.json
    tenants/<tenant>/repos/<repo_id>/graph/blobs/<sha256>.jsonl.gz

The manifest lists the shards and their digests, the `languages` table and
the counts. Shards are content-addressed blobs: symbols sharded by module,
edges sharded twice (by the caller's module and by the callee's, so "who
calls X" reads only X's module's reverse shard), and `symbol_test_map` by
module. An incremental run writes only the shards whose content changed and
a new manifest naming the unchanged blobs by digest, so twenty incremental
commits cost twenty manifests and a handful of blobs, not twenty graphs.
Sizes, estimated for budgeting and to be measured by lane RI9: a 2,000-file
Python service is about 30,000 symbols and 150,000 edges, 20 MB as JSON
lines and 4-6 MB compressed; a 10,000-file monorepo about 30 MB compressed.
The hard ceiling is **256 MiB per commit**; a graph over it keeps the
module-level edges and drops symbol edges below confidence 0.4, and says so
in the manifest's `truncated`. Graph manifests are kept for the last 20
index versions (§2.3): the index run's sweep deletes the manifest of every
other commit older than a day, then every blob no remaining manifest names,
and nothing else deletes under `repos/` -- the bucket's lifecycle never
matches it (§2.3, revised 2026-10-06, lane IX3). The longer retention first
sketched here, for every commit an open pull request's impact plan names,
for 30 days, is not built: such a manifest goes with its version.

**The Markdown shards are split, never cut (2026-12-08).** The document
layer ([design/document-layer.md](design/document-layer.md)) sits in the same
manifest under its own key, `markdown_shards`, with a `markdown` block beside
it: `sections` keyed by the doc's directory, `doc_edges` by the edge target's
directory, `doc_out` by the source's, and the `overview` by page. One shard
is held to 1 MiB raw (`MAX_MARKDOWN_SHARD_BYTES`). The cap used to keep a
shard's first rows and drop the rest. Measured on this repository, that cut
1,044 sections from `sections/docs` and 402 from `sections/docs/design`, and
9,722 edge rows from `doc_out/docs` and `doc_out/docs/design`. Only the first
20 of the 61 docs directly in `docs/` had any section in the index, and no
reader warned. The cut caused 12 of 15 missed "which doc explains this"
questions in the benchmark under `benchmarks/document-layer`.

Now a key over the cap is stored as consecutive parts: `<key>`, `<key>#2`,
`<key>#3`, and so on (`repo_graph_shards._split_shard`). Every row is kept.
The rules:

* The rows go in by document, in path order. A document is the doc for
  `sections`, the target file for `doc_edges`, and the source file for
  `doc_out`.
* A document's rows go into one part. A part closes when the next document
  would take it over the cap.
* A document over the cap on its own starts a part of its own. Its rows run
  over as many parts as they need, cut between rows in stored order. The next
  document starts a new part.
* The same rows give the same parts and the same blobs on every build.

**Why `#` marks a part.** `module_of` cuts an id at its first `#`, so no
directory key can hold one, and a part can never be taken for a key.

**Older readers.** The first part keeps the bare key. An older reader that
looks up `module_of(path)` still reads that part, which is at least what it
read before the change. An older reader that reads every key reads every
part. An older sweep finds every part's blob, because it walks every entry of
the table.

**Current readers.** Both `repo_graph_shards.read_markdown` and the worker's
`graphmcp/snapshot.py` read a key's parts as one shard (`shard_parts`):

* `keys` lists the key once.
* `entry` sums `records`, `bytes` and `raw_bytes` over the parts, and lists
  each part's own entry under `parts`.
* `shard` returns the parts' rows in part order.

A part that cannot be read, or that links outside the staged snapshot, makes
the whole layer absent, as one bad shard does. A store fault on a part
propagates and drops nothing. A manifest from before parts has no `#` key,
and it reads exactly as before.

**The two remaining drop rules.** The layer's 32 MiB cap and the 256 MiB
commit ceiling still drop whole groups, in the design's order: the sections'
body terms (since 2026-12-08), the names index (since 2026-12-27), heuristic
edges, then all edges, then sections. Each dropped group is named in
`markdown.truncated`, and the ceiling's drops also go in the top-level
`truncated`. A `markdown:shard:<layer>/<key>` entry now appears only in a
manifest written before this change. Such a base makes the next run rebuild
the layer in full, because a base with `truncated` is never built on.

**The sections' body terms (2026-12-08).** Each section's few distinctive
body terms are stored as their own layer, `section_terms`. It holds one
`{id, terms}` row per section, keyed and split into parts as `sections` is,
under a sixth manifest key, `markdown_terms_shards`, with a `markdown_terms`
block beside it. They are single tokens, never text. They come from
`repo_index_markdown._body_terms`, which uses the section's own lines,
lower-cased words and identifiers, and identifiers whole and split. In a fence
only identifiers count, at half weight. Stop words are dropped, and so are
these credential shapes: a token, or a whitespace-delimited word as written
(`+`, `/` and `=` kept, so a base64 value is not cut into short pieces), that
holds 16 or more hex digits, 20 or more base64 characters with a letter and a
digit, `+` or `=`, or one of the shared redaction rules' provider prefixes (mirrored and
held equal by a test); every line of a PEM block, `-----BEGIN` to `-----END`,
fenced or not, worked out once for the whole document, so a heading inside a
block does not end it and a block with no END line runs to the end of the
document; and the rest of a line after a credential keyword directly before its
`:` or `=`, or after `bearer` and a space (the exact forms, and those not
covered, are under "What a credential keyword covers" below). The shared rules' line
check, which drops every token of a line it flags, runs only where
`swarm_redaction` is installed; the indexer image does not install it, so in
production these shape checks are the whole filter. A lead is stored empty
without that check, because a sentence can hold a shape no token check sees;
a term is one token that passed every check above, so terms are still stored.
A secret under those lengths, or a run of only letters, `/`, `_` and `-`,
with no known prefix and after no keyword, is not recognised. They are ranked by TF-IDF over the
build's sections, with ties broken by the term. The cap is 16 terms and 192
bytes per section. The key is not `markdown_shards` because an older image's
checker refuses an unknown layer there. Under its own key, an older reader
ignores it. The worker's reader exposes the layer as `Snapshot.body_terms()`
under the same rules as every markdown layer: a symlinked or unreadable part
makes the layer absent, a store fault propagates, and a missing layer is
`{}`, never an error. The `index` tool does not serve the layer, so no answer
prints a term. On this repository it adds 441,898 stored bytes (2,005,388
raw) to the markdown layer's 2,488,595 (22,124,587 raw), 17.8 percent.

**The names index (2026-12-27).** A name in inline code that no indexed symbol
answers to, such as a module constant or a function a design only proposes,
makes no edge. Its sections are kept as a text index instead: the
`section_names` layer, one `{name, section}` row per name and section. It is
keyed and split into parts by the section's document, as the body terms are,
under a seventh manifest key, `markdown_names_shards`, with a `markdown_names`
block beside it that holds the row count and the caps. It adds no node and no
edge.

* **What is a name.** A bare identifier of six characters or more, a dotted
  name, or the part after `path::`. A trailing `()` is ignored. Inline code
  that resolves to a file or a directory, or that holds anything else (a
  space, `=`), gives none, and neither do fenced blocks, plain prose or
  changelogs. A name that one or several symbols answer to is never stored:
  `docs-for` answers it from the graph.
* **What is never stored.** Only the name is kept, with no line and no prose.
  The inline code must come whole through the filter the body terms use (one
  function, `_checked_lines`), so a PEM block, a base64 value, a long hex
  value and a provider prefix give no name. Neither does what follows a
  credential keyword, in the forms listed next and no others. The limits of
  that filter, stated above, apply here too.
* **What a credential keyword covers** (`_CREDENTIAL_ASSIGN`, for the body terms
  and the names alike). The keywords are token, secret, password, passwd,
  credential, auth, authorization, private key (written as one word or joined by
  an underscore or a hyphen) and api key (the same, or with a space), each also
  in the plural. The rest of the line is dropped in two cases only:
  * the keyword stands on the same line directly before its `:` or `=`. Only
    spaces, and emphasis marks or quotes closing around the keyword, may stand
    between the two;
  * the keyword is bearer, before a space. Emphasis marks may stand around it.

  A line holding a backtick is read as written, backticks removed, so both
  cases hold wherever inline code opens or closes. On such a line the keyword
  itself may be stored; nothing after its separator is.
* **What it does NOT cover.** In every other form a short value with no
  credential shape of its own is still stored, as a body term and, when it is
  inline code shaped like a name, as a name:
  * a table cell, with the keyword in the cell before it;
  * the keyword on the line before the value;
  * the keyword followed by other words or by brackets before the separator;
  * a full-width colon, or any separator other than `:` and `=`;
  * bearer followed by quotes or by a colon instead of a space.
* **The caps**, constants in `repo_index_markdown.py`: 50 sections per name
  (`MAX_NAME_SECTIONS`, the first in path and line order), 80 characters per
  name (`MAX_NAME_CHARS`) and 100,000 rows per repository (`MAX_NAME_ROWS`; a
  name that does not fit goes whole). The rows each cap cut are counted in
  `markdown.dropped`, as `markdown:names:sections`, `markdown:names:chars` and
  `markdown:names:rows`. They are not in `markdown.truncated`, so the next
  run may still build on such a base.
* **How it is read.** `Snapshot.text_names()` gives `{name: [section id]}`
  under the body terms' rules: `{}` for an index from before it, a dropped
  layer or an unreadable part, never an error. The `index` tool does not serve
  it.

On this repository it holds 21,285 rows for about 8,040 names and adds 267,772
stored bytes (4,055,924 raw). The section cap cut 326 rows, and the other two
cut none.

**The write is resumable (revised 2026-10-06, lane IX1).** Blobs go up
first, the manifest last. A blob already at its content-addressed path is
*written* when its bytes are ours -- checked against the listing's MD5, or
by reading it back -- so a write interrupted after any number of blobs
completes when it is run again, and a path holding different bytes is a hard
error: nothing overwrites it and no manifest is written over it. Blobs go up
in batches (one `gcloud storage cp` of many files, which gcloud uploads in
parallel), never one process per blob. Measured on
`task_209ba9e0c9c948e284e9` (2026-10-06): the serial writer took ~3.9 s a
blob, ~24 minutes for a full graph's ~370, more than an index run has; and
its retry failed with `HTTPError 412` on its first blob because the store
listed each object by its url, which on the versioned artifact bucket ends
in `#<generation>`, so no blob ever read as present (and the sweep, on the
same listing, never saw a manifest). The listing now names each object by
its name.

**Invariant 9 holds without a new grant.** The prefix is under
`tenants/<tenant>/`, which the tenant's own worker service account may
already write — everything there except `verdicts/`
(`terraform/modules/tenancy/main.tf` (`!${local.verdicts_prefix[t]}`)) — and which no other tenant's
account can read. The indexer writes the shards directly; swarm-api reads
them as it reads `plan.json`. The digest of the manifest is recorded in the
`index_versions` entry at promotion (§2.3), so a shard rewritten after
promotion is detected, not served. If the owner makes the selection a merge
gate (§4.4, P1 or P3), the graph decides what a pull request must pass, and
"any agent in the tenant can write the prefix" becomes a gate an agent could
shrink: the `graph/` prefix should then be carved out of the worker's write
grant the way `verdicts/` is, and written only by an agent-free indexer step
(§6.3, request B). That is a Terraform change, not a frozen one, and it is
listed in §7.

---

## 3. How the index is built

### 3.1 The indexer step

An index run is **one ordinary agent**, submitted by swarm-api on the tenant's
behalf through the same signed `submit_tasks` path every agent takes:

| setting | phase 1 value | why |
|---|---|---|
| runner profile | `claude-code` | the only enabled agent profile; a purpose-built profile would be a frozen-contract change (§6.3, optional request B) and is not needed to start |
| resource class | the profile's own, `standard` | indexing is reading and one tool run, not a build |
| `repository_url` / `repository_ref` | the registration's URL and the exact sha being indexed | the index describes a commit, not a moving branch |
| `timeout_seconds` | 1,800 for a full run, 900 for an incremental one; since lane INDEX-BUDGETS sized by the promoted index's source files, §3.5 | may only shorten the profile's timeout. A fixed 30 minutes held until the LSP pass existed; with it, pyright on a 3,795-file repository needed more than the 270 s a fixed run could give it (`repoindex.index_timeout_seconds`) |
| `priority` | −50 | below the tenant's default-0 work: an index makes work better, it is not the work |
| `model_class` | `sonnet` (the profile's default, `opus`, before) | [the owner], 2026-10-27: indexing is extraction and summary over the tool's own output, and 845 Opus index runs in one week was the pool's to spend on work. Named only where the deployment pins a sonnet model (`WORKER_CLASS_MODELS`); where nothing is pinned (the local emulator) the run names no class and takes the profile's default instead of being refused (`repoindex.index_model_class`) |
| `metadata` | `{"repo_index": "<repo_id>", "commit_sha": "<sha>", "index_kind": "full"}` | how the promotion path (§2.3) finds a finished index run |
| prompt | fixed, composed by swarm-api; never a caller's text | invariant 10: the caller chooses a repository and a schedule, nothing that runs |

It writes exactly one file, `$SWARM_ARTIFACTS_DIR/repo-index.json`, and
changes nothing in the repository; it does not publish, so it opens no pull
request and pushes no branch.

**At most one index run per registration is in flight.** A trigger that
fires while one is QUEUED or running records the newer head on the
registration (`index.pending_sha`) and does nothing else; when the running one
ends, the newest pending sha is indexed, once. Ten pushes in a minute cost one
run, not ten.

### 3.2 Indexing is ordinary capacity-accounted work (invariants 1-3)

Nothing about indexing bypasses admission, and that is deliberate: the
alternative — a side channel that runs index jobs outside the scheduler — is
exactly how a platform ends up with work nobody counted.

**Invariant 1.** A scheduled or triggered index run is a QUEUED agent, which
creates no infrastructure demand: no Job execution, no pod, nothing pending.
A registration with a schedule and no due run is a Firestore document and
nothing else. The schedule never creates a pending pod as a backlog; it
creates a QUEUED agent, or records a pending sha on an existing one.

**Invariant 2.** The index run's lease is acquired by the same
`acquire_lease_in_transaction` as any agent, reserving every pool its profile
needs (global, tenant, profile, provider) all-or-nothing in one Firestore
transaction. Indexing adds no pool and reserves none of its own.

**Invariant 3.** It counts against the tenant's `max_active` from the moment
it is LEASED, like any agent, so a schedule that fires for twenty repositories
at once cannot oversubscribe a slow-starting tenant. Indexing spends the
tenant's own capacity and only the tenant's own: one tenant's twenty
registrations queue behind that tenant's limits, never another's. A tenant
that wants its capacity for work can pause the schedule (§3.3), and the
console shows index runs among the tenant's agents like any other agent, so the
cost is visible where capacity is read.

The worker rules that bind any agent bind this one: it checkpoints
periodically (invariant 8), carries a fencing generation and exits without
running if it is stale (invariant 5), and parks on a provider wait rather
than sleeping (invariant 4).

### 3.3 Triggers: an interval, and a change on the default branch

Each registration carries:

| setting | default | range | why |
|---|---|---|---|
| `index.interval_hours` | 24 | 1-168, or `off` | the backstop: a repository whose pushes are never detected is still re-indexed |
| `index.on_change` | `poll` | `poll`, `webhook` (phase 3), `off` | the default branch moving is the event the owner named |
| `index.min_change_interval_minutes` | 120 (30 until the min-change-interval default change) | 10-1,440 | a busy repository merging every five minutes is indexed by change at most once every two hours; the interval still applies. [the owner], 2026-10-27: 845 index runs in the week 2026-10-20..27, mostly change-triggered, so the default went to 120 and an index up to two hours behind its head is the accepted price. A value a registration sets wins, even 30. Reads are literal ([the owner], 2026-10-28): a stored 30 reads 30 and is applied as 30 (`repositories.min_change_interval_of`); see *Moving the old default* below |
| `index.full_every_days` | 7 | 1-30 | incremental runs drift; a weekly full run resets them |
| `index.paused` | false | — | an operator stops all indexing of the repository without deleting the record |

**Moving the old default: a one-time migration, not a read-time rule.**
Every registration created before the min-change-interval default change stored the then-default 30 in its
document (`_index_defaults` writes the value, it does not leave a gap), so
changing the constant moved only registrations created afterwards. A
read-time rule that read a stored 30 as 120 was built and removed ([the owner],
2026-10-28: "a ONE-TIME MIGRATION, not a read-time rule. Reads of
min_change_interval_minutes stay literal"). Such a rule makes the document
lie about what the poll applies, cannot tell an old default from a person
who chose 30, and has to be carried in every reader for ever; a migration
changes the data once and leaves every reader trivial.

`scripts/migrate-index-interval.sh` is that migration. With no argument it
is a dry run: it lists every document in the `repositories` collection whose
`index.min_change_interval_minutes` is exactly 30 (tenant, repo_id,
repository) and prints the count; it writes nothing. `--apply` asks for a
typed confirmation (`SWARM_ASSUME_YES` does not answer it) and then patches
each listed document's `index.min_change_interval_minutes` to 120 with an
`updateMask` naming only that field and a `currentDocument.updateTime`
precondition, so a registration edited between the listing and the write is
skipped and reported, not overwritten. A registration whose owner chose 30
is indistinguishable in the data and is moved too; it can be set back by
`PATCH /v1/repositories/{repo_id}`. **The operator run against a deployed
environment waits for [the owner]'s go-ahead**; until it runs, a registration created
before the min-change-interval default change reads, serves and polls at 30.

**Polling the forge (phase 1).** A per-tenant Cloud Scheduler job,
`repo_index_poll`, calls `POST /v1/admin/repositories/poll?tenant_id=<tenant>`
every 5 minutes, the pattern `issue_run_advance` already uses
(`terraform/modules/scheduler/jobs.tf` (`resource "google_cloud_scheduler_job" "issue_run_advance"`)), and like it says
`managed-by=swarm-terraform` in its description because a Cloud Scheduler job
has no labels. The route reads, for each of the tenant's registrations whose
`on_change` is `poll`, `GET /repos/{owner}/{repo}/commits/{default_branch}`
with the tenant's token and the last response's `ETag`; GitHub answers an
unchanged branch `304 Not Modified`, which does not count against the
token's rate limit, so polling forty repositories every five minutes costs
almost nothing. The route stores `head_sha` and `head_read_at` on every
registration it read — the head is what staleness is measured against
(§5) — and queues an index run where the head is not the **built** index
(`current_sha`), the minimum change interval has passed since the newest run
was queued, and no run is in flight. The interval trigger is checked in the
same pass: `last_indexed_at + interval_hours` passed means queue one — of a
head the index has not built. **An unchanged head starts nothing** ([the owner] 2026-10-27): where the head is the built index (`current_sha`), the
interval used to rebuild it in full, the same index again; now `choose_kind`
answers `none`, the claim is released, the tick holds it as `unchanged`, and
the registration records `index.last_skip` (`at`, `head_sha`, `trigger`,
`reason`). The interval counts from that skip too, so a quiet repository's
skip happens once an interval, not on every tick. An "Index now" asking for
`incremental` on the built head answers `skipped: "unchanged"`; asking for
`full` (the default) still rebuilds it, which is how a person refreshes an
index after an extractor upgrade.

The comparison is against the built index, never against the ETag or the
newest run's commit (live QA AUT-7, 2026-10-11). The ETag only decides how
the head is *read*: a 304 stands for the head last read, and that head is
then decided on like any other. A run that was given a head and failed, was
refused at promotion or went missing built nothing, so that head is queued
again once the minimum change interval allows — not a whole `interval_hours`
later, which is how an index sat 20 commits behind for seven hours while
every poll read the head and queued nothing. Each tick stores its decision on
the registration as `index.last_poll` (`at`, `head_sha`, `outcome` —
`queued`, `pending`, `held` or `failed` — and `reason`: the trigger, or
`current`, `unchanged`, `throttled`, `in_flight`, `paused`, `on_change_off`,
`no_head`, or the failure's code), and the poll's answer counts the held ones by reason in
`report.held`, so "why is the index behind?" is answered by the document.

**A webhook (phase 3, optional).** A GitHub `push` webhook would cut the
detection delay from five minutes to seconds. It is not first because it is
the only part of this design that needs an **unauthenticated** route on
swarm-api (GitHub cannot present a Google ID token), verified instead by an
HMAC over the body with a per-registration webhook secret held in Secret
Manager. That is a new kind of ingress, and polling every five minutes is
already fast enough for "the planner has today's index". The webhook, when
built, only records a pending head; the same poll route queues the run, so
the two triggers cannot double-queue.

### 3.4 Incremental and full

A **full** run reads the whole tree. An **incremental** run is given the
previous index's JSON (staged as an `input_from` file from the earlier index
agent) and `git diff --name-status <base_sha>..<head>`, and rewrites only the
entries for changed paths, carrying the rest forward with their original
`commit_sha` on each module so a consumer can tell which entries are fresh.

Incremental is chosen when all of these hold, and full otherwise: a previous
index exists for an ancestor of the head; the diff touches fewer than 300
files; no build or test configuration changed (`Makefile`, `pyproject.toml`,
`package.json`, lockfiles, anything under `.github/workflows/`, a `conftest.py`
or a test runner config), because those change what `commands` and
`test_map` mean everywhere; and the last full run is younger than
`full_every_days`.

**The mechanical half is a tool, not tokens.** The file tree, line counts,
the language of each module, the import graph that grounds `test_map`
`import` edges, the naming-convention edges (`src/x/y.py` ↔
`tests/**/test_y.py`), the co-change pairs and the hot-spot counts from `git
log --numstat --since=90.days` are deterministic and cheap. Lane RI3 ships
them as one script in the `agent-runtime-indexer` image (in `agent-runtime-base` until the indexer-image split; see [worker-images.md](worker-images.md)), which the worker
runs before the agent (§3.6; until 2026-10-06 the prompt told the agent to
run it); the agent then spends its tokens on what
needs reading: purposes, territory, notes, and checking the edges the tool
was unsure of. That is what keeps a full run on a 2,000-file repository under
the 30-minute timeout.

*Revised 2026-10-04:* RI3's tool is now a tree-sitter pass, not a regex and
import scan: the file tree, the symbols and the `ast` and `import` edges all
come from one parse per file (§3.5). The timeouts in §3.1 were RI0's; §3.5's
budget table replaces them for any run that builds the graph.

**Built (revised 2026-10-06, owner, lane IX2).** Until this lane
`check_run_kind` refused `incremental`, because the design above stages the
previous index as an `input_from` file and a standalone index agent cannot
be given one (a plain agent's `metadata.input_from` is refused at submission,
`validation._RESERVED_BECAUSE`). Every trigger was therefore a full rebuild:
on 2026-10-06 the run for `36ac73bd` re-indexed all 1,685 files two commits
after the previous index (`fe9e69c6`). What runs now, and why each piece is
shaped the way it is:

* **The base is staged by reference, not copied.** swarm-api names it in the
  agent's prompt, on a line of its own (`swarm-index-base: <sha>`,
  `repoindex.BASE_LINE`). The prompt is inside the signed `input`;
  `metadata.index_kind` and `base_sha` are swarm-api's own record and are
  outside the spec signature, so the worker never reads them
  (`tests/unit/common/test_specsign_covers.py`), and a signed metadata key
  would need `SIGNED_METADATA_KEYS`, which is frozen. Before the extractor
  the worker runs a fourth phase, `stage_base`
  (`agent_worker/indexrun.py`): it reads the promoted version
  (`repositories/<repo_id>/index_versions/<base_sha>`, under the repo_id the
  signed spec derives), fetches that version's agent's `repo-index.json`
  through the staged-input path a workflow input takes
  (`inputs.fetch_upstream_task`, `inputs.artifact_reference`: the successful
  attempt's manifest, a key inside the tenant's own prefix), checks it
  against the digest promotion recorded, and reads the base graph back from
  its shards with `swarm-repo-graph read`, checked against the recorded
  manifest digest. No new grant: the step's account already reads its
  tenant's artifacts and graph prefix (invariant 9). The base line is still
  a request: whatever names it can only make the run full or pick another
  promoted version of the same registration, whose content the digests
  vouch for.
* **What changed is measured by blob id, not by `git diff`.** The worker's
  checkout is one commit deep, so `<base_sha>` is not in it; the head's
  tree is. The extractor records each file's git blob id in the graph's
  `files` rows and compares the head's (`git ls-files -s`) with the base's.
  A base graph from before this lane has no blob ids, so the first run after
  it is full.
* **A base the extractor would refuse is a full run before it is submitted.**
  The extractor also refuses a base graph of another extractor version, a
  truncated one (`files_not_listed`, or any `truncated` entry but the test
  maps', the shard writer's ceiling cuts included; §3.4a) and one without
  blob ids. swarm-api cannot
  see those in GitHub's compare, so promotion records them on the version
  (`graph_extractor`: the manifest's extractor `version`, its `blob_ids`
  marker, `files_not_listed` and `truncated`), and `choose_kind` refuses the
  same bases with the reason. Without that the run would be submitted
  incremental, with the 900-second timeout, and the extractor would then
  read the whole repository inside it -- about 20 minutes measured on this
  repository, so a pre-IX2 base, or a repository whose graph is always
  truncated, would get a half-timeout full run on every trigger. Such a run
  is submitted full, with the full timeout; the first run after deploy
  against a pre-IX2 base is one of them, and the version it promotes
  carries the record.
* **What is re-resolved.** The tree-sitter pass still parses every file
  (seconds; a changed file's calls resolve against every other file's
  definitions). The LSP pass -- the minutes -- is asked only about the
  affected files: the changed ones, every file whose base edges point into
  a changed or deleted file, and every file whose fresh edges point into a
  changed one (a new definition can capture an old call, which §3.5's rule
  alone would miss). Every other file keeps its base edges verbatim, `lsp`
  evidence included, so its shards come out as the same blobs and
  `swarm-repo-graph write --base-commit` counts them carried
  (`shards_carried`) rather than writing them. Deleted files leave every list.
* **The agent's reading is carried.** The extractor's output carries each
  module's base `purpose` and the commit its entry was read at
  (`commit_sha`: the base's for an untouched module, the head's for a touched
  one), the base's entry points, test layout, always-tests, territory,
  commands and notes minus rows naming a deleted file (`carried`), and the
  diff (`changes`). The agent revises only what the diff touches.
* **Who decides.** swarm-api first (`repoindex.choose_kind`, on the promoted
  version and GitHub's compare): a promoted index with a graph, of an
  ANCESTOR of the head (`ahead`), fewer than 300 changed files (GitHub's
  compare lists at most 300, so 300 is exactly what this side cannot see
  whole), no build, test, lockfile, CI or language-server configuration
  changed, and the last full run younger than `full_every_days`
  (`last_full_at`, written only when a full index is promoted). Then the
  extractor again, on the diff it measures (`incremental_changes`, the same
  lists, held equal by `tests/unit/worker/test_repo_index_incremental.py`).
  Either one falling back makes the run full and records why: the run's
  `kind_reason`, or the extractor's `extractor.incremental.reason` and the
  `stage_base` phase record. A fallback is never a failed run.
* **What is recorded.** The run: `kind`, `base_sha`, `requested_kind`,
  `kind_reason`; the version and the promotion: the document's `kind` and
  `base_sha`. Promotion refuses an index that claims a base its run was not
  given. "Index now" with no kind stays full; the console's button, the
  poll and a pending head ask for `incremental`.

§3.5 asks for a configuration change to force a full run *for that
language*; it forces the whole run full, because one index carries one
`kind`.

### 3.4a A test-map cut is carried, every full run keeps the servers' answers, and a day's versions are kept (2026-11-03)

Measured over the seven days to 2026-11-03, SwarmCloud's own index ran 222
times and every run was a full rebuild, each with the reason "the promoted
graph was truncated (symbol_test_map), so it cannot be carried": about 42
minutes a run (36 of them in the extractor), about 22 pod-hours and $17 of
Sonnet a day, the index 45 to 90 minutes behind main, and the 20 kept
versions covering only about 15 hours. Three rules changed together.

* **A cut in the test maps does not stop a carry.** The extractor caps
  `symbol_test_map` and the file-level test map at 200,000 rows each
  (`MAX_SYMBOL_TEST_MAP`, `MAX_FILE_TEST_MAP`), and SwarmCloud's symbol map
  passes that, so every graph it promoted was truncated. Both maps are
  derived: every run, incremental or full, walks them again from its symbols
  and its call edges (the base's verbatim for untouched files, fresh for
  the affected ones) and reads neither from the base. So a base whose only
  cuts are those two is carried exactly as an uncut one is
  (`repo_index_extract.DERIVED_TRUNCATIONS`, and
  `repoindex.DERIVED_TRUNCATIONS` on swarm-api's side, held equal by
  `tests/unit/worker/test_repo_index_incremental.py`). The served graph
  still says `symbol_test_map` in `truncated` when it is cut, keeping the
  nearest and most certain rows. A cut anywhere else -- `symbols`,
  `call_edges`, `files`, or a shard-writer ceiling such as
  `call_edges:below_0.4` -- is a list a run carries verbatim, and is still
  refused.
* **Every full run on a carriable graph is given it for the servers'
  answers.** Until now only the weekly full run named the promoted index on
  `LSP_BASE_LINE`. Now `choose_kind` gives it to every full run
  after the graph passes `graph_carry_refusal`: no full run recorded, the
  weekly one, GitHub unable to say how the head relates, a head the base is
  not an ancestor of, and 300 or more changed files. The extractor compares
  by blob id, so it keeps an unchanged file's answers whatever the diff's
  size or shape and re-asks the changed files and what points into them.
  Two full runs still start over: one a person asks for, and one after a
  build, test or language-server configuration change, which changes what
  every answer means (the extractor refuses that base anyway).
* **Retention keeps by age as well as by count.** Besides the newest
  `keep_versions`, every version recorded in the last 24 hours is kept
  (`repositories.KEEP_VERSIONS_MIN_AGE_HOURS`), up to the 100 a repository
  may keep at most (`repoindex.retained_versions`, read by both
  `_prune_versions` and `kept_commits`, so the registration and the sweep
  agree). A step whose base is from earlier the same day finds its index
  still there.
* **Retention keeps what a running workflow pins.** Each graph ticket
  (`graph_ticket.py`) records a pin under the repository's `index_pins`
  naming its `index_sha` and its holder -- the step's workflow, or the agent
  outside one. `_prune_versions` and `kept_commits` keep every pinned
  version, however old, until the holder reaches a terminal state; then the
  pin is deleted and the version goes at the next prune and sweep. Without
  it, a workflow running past the day's floor found the graph its steps were
  pinned to swept (owner's pick `record-pins`). Pins that cannot be
  read prune nothing and name no keep set.

Expected effect on SwarmCloud's repository: a change run becomes
incremental, re-asking the language servers only about the affected files
inside the incremental timeout (900 s and up, §3.5) instead of a ~42-minute
full rebuild; the weekly or fallback full run keeps the unchanged files'
answers instead of starting pyright over.

### 3.5 The AST and LSP passes (revised 2026-10-04, owner)

The owner accepted about ten times RI0's extractor time for a graph a
consumer can trust below the file. The indexer runs, in order:

1. **The tree-sitter pass.** One parse per source file with the grammar for
   its language (Python, TypeScript/TSX, JavaScript, Go, HCL in phase 1; any
   other grammar tree-sitter ships can be added as data, without a server).
   Per-language queries extract definitions — functions, classes, methods,
   and routes from the frameworks' own shapes (a FastAPI or Flask decorator,
   an Express `app.get`, a Go `HandleFunc`, a Terraform `resource`, `module`
   or `variable` block) — with their line ranges, and every call site and
   import. That yields `symbols`, `import` edges and candidate `ast` edges.
   It is fast (seconds for thousands of files) and needs nothing installed.
2. **The LSP pass, one server per language, run headless.** pyright
   (`pyright-langserver --stdio`), tsserver (through
   `typescript-language-server --stdio`), gopls (`gopls serve`) and
   terraform-ls (`terraform-ls serve`), each started by the indexer as a
   child process speaking LSP over stdio — no editor, no network listener.
   For each candidate call site from step 1 the indexer asks
   `textDocument/definition`; where the server supports call hierarchy
   (pyright, tsserver, gopls) it asks `callHierarchy/incomingCalls` for each
   exported symbol, and terraform-ls, which has none, answers
   `textDocument/references`. A resolved site becomes an `lsp` edge; one the
   server could not resolve stays `ast`, with its lower confidence.
3. **The test map.** Test functions are symbols too (found by each
   framework's convention: pytest's `test_*`, vitest/jest `it`/`test`
   blocks, Go's `TestXxx`). A breadth-first walk from each test over
   `call_edges`, at most depth 6 and stopping where the path's confidence
   falls below 0.2, gives `symbol_test_map`. RI0's file-level `test_map` is
   kept and derived from it, so its consumers do not change.

**Which server serves which language, and how each is budgeted** *(revised
2026-10-20, lane INDEX-LANGS)*. Every language the extractor
lists has a server (`LANGUAGE_SERVERS` in `repo_index_extract.py`, the specs
in `lsp/servers.py`), all four installed in `agent-runtime-indexer` and
resolved only from `/opt/repo-index/servers/bin`:

| language | files | server | command | edges asked | budget |
|---|---|---|---|---|---|
| `python` | `.py`, `.pyi` | `pyright` | `pyright-langserver --stdio` | definition per site, then `incomingCalls` per exported symbol | its own grant: a share of the pass's total in proportion to pyright's cost in the last full run, capped at the per-server row below |
| `typescript` | `.ts`, `.mts`, `.cts`, `.tsx` | `tsserver` | `typescript-language-server --stdio` | definition per site, then `incomingCalls` | one grant for both languages: ONE process loads the workspace once, so TypeScript and JavaScript share tsserver's share, in proportion to its last cost |
| `javascript` | `.js`, `.jsx`, `.mjs`, `.cjs` | `tsserver` | `typescript-language-server --stdio` | definition per site, then `incomingCalls` | tsserver's share, with TypeScript (above) |
| `go` | `.go` | `gopls` | `gopls serve` (with `go` beside it, `GOPROXY=off`) | definition per site, then `incomingCalls` | its own grant: a share in proportion to gopls's last cost, capped at the per-server row |
| `hcl` | `.tf`, `.tfvars` opened; `.hcl` (Packer, `.tftest.hcl`) tree-sitter only | `terraform-ls` | `terraform-ls serve` | definition per site, then `textDocument/references` for variables, locals, resources, data, modules and outputs (it has no call hierarchy) | its own grant: a share in proportion to terraform-ls's last cost, capped at the per-server row |

In every row the workspace phase (call hierarchy or references) gets at most
half of the server's grant, and time a server does not use passes to the
servers after it (run order: gopls, pyright, terraform-ls, tsserver). A
server with no measured cost needs the equal share of the total, so the
first full run after a server is added splits the pass equally among the
servers the repository's languages call for.

Why terraform-ls is back: it was specified from the start but out of the
image from 2026-10-05, when HashiCorp's zip carried HIGH CVEs and that day's
source build answered no references in the image's self-test, so HCL was
tree-sitter only and `unsupported` in every index. Owner decision
2026-10-20: every listed language gets a working pass. terraform-ls 0.39.0
is now compiled from its module source like gopls (pinned by version and by
the sha256 of its module zip, with the flagged `golang.org/x` modules
raised), and it answered across a module's files on 2026-10-20. Two checks
keep that true: the image build's `--lsp-self-test` requires one `lsp` edge
for EACH of the five languages (JavaScript included, which tsserver serves
through another languageId and project than TypeScript), and
`tests/unit/worker/test_repo_index_lsp_servers.py` runs the driver's pass
against each real server on a two-file fixture repository wherever the
binaries are present. The cost: a repository with Terraform has one more
server sharing the pass, so on its first full run after the release the
others get a smaller equal share; from the second run terraform-ls's share
follows what it cost, seconds on a typical module. The extractor version
went to 5 with it, so that first run is full: a version-4 graph's HCL row
is `unsupported` with no `lsp` edge an incremental run could carry.

**No dependencies are installed.** A language server resolves third-party
symbols only against installed packages (a virtualenv, `node_modules`, the Go
module cache), and installing them runs the repository's own install scripts
and reaches the network. Phase 1 resolves in-repository edges only, which is
what impact needs; a call into a library is recorded as an edge to an
`external:` symbol at `ast` confidence. Installing dependencies in a
sandboxed step is a later option for the owner, not a default.

**Incremental by changed files plus their reverse dependencies.** An
incremental run re-parses the files in `git diff --name-status
<base_sha>..<head>` and, from the previous graph's reverse shards, every file
holding an edge into a symbol those files define or used to define (a
renamed or deleted function's callers must be re-resolved). Only those
files' call sites are re-asked of the servers; the servers still load the
whole workspace, which is most of their cost, so an incremental run is
cheaper in queries, not in start-up. The full-run conditions of §3.4 still
apply, with one more: a change to a language server's configuration
(`pyrightconfig.json`, `tsconfig*.json`, `go.mod`, `.terraform.lock.hcl`)
forces a full run for that language.

**Budget and timeout, by repository size.**

| source files | full run | incremental | per language server | resource class |
|---|---|---|---|---|
| under 2,000 | 20 min | 10 min | 10 min, 10 s per request | the indexer profile's own (§6.3 B) |
| 2,000 - 10,000 | 60 min | 20 min | 30 min, 10 s per request | one size up |
| over 10,000 | 120 min | 30 min | 45 min, 10 s per request | the largest the indexer profile allows |

*Revised 2026-10-20 (lane INDEX-BUDGETS):* the timeouts
swarm-api submits are `repoindex.index_timeout_seconds`, by the promoted
index's source-file count (its `languages` rows with a grammar, recorded at
promotion as `index.source_files`): under 2,000, 1,800 s full and 900 s
incremental (§3.1's values, kept so a small repository's run does not
change); 2,000 - 10,000, 3,600 s and 1,200 s; over 10,000, 7,200 s -- the
indexer profile's maximum -- and 1,800 s. An unknown count keeps the first
row. The worker's phases are shares of that timeout (§3.6), so the LSP pass
gets 540, 1,260 or 2,700 s. Inside the pass each server is granted in
proportion to what it cost in the last promoted FULL run (`lsp.cost_seconds`
on the manifest's language rows, recorded at promotion as `index.lsp_costs`
and named to the worker in the signed prompt's `swarm-index-lsp-cost:` line),
capped at the per-server row above; a server with no measurement needs the
equal share, so with no history this is the equal split. A cut server's cost
is its grant scaled by the sites it had over the requests it managed: on
peer-app pyright's 270 s x 86,805 / 26,562 is ~882 s. Why: a fixed 1,800 s
gave pyright 270 s there, and it timed out in 16 of 16 full runs while it was
healthy. The cost: a full run of a repository over 2,000 source files may
hold its indexer pod up to twice as long (four times over 10,000), only while
it still has work. The extractor version went to 4 with it, so the first run
after the release is full and measures every server.

*Revised 2026-10-20 (lane INDEX-SITES):* the pass asks less.
A site whose name is neither the simple name of a symbol in the repository
nor bound by an import in its file (`rows.append()`, `os.getcwd()`, `len()`)
is not asked: a definition becomes an edge only at a known symbol's name, and
only an import can carry a call to a symbol of another name, so every answer
to such a site was discarded. It stays `ast` and is counted per language as
`lsp.sites_skipped_external`. And files under the platform's LSP exclusions
(`lsp/servers.py` `LSP_EXCLUDED_PATHS`: `**/migrations/**`,
`**/alembic/versions/**`, `docs/**`, gitignore semantics) are parsed by
tree-sitter as before but never opened in a server, counted as
`lsp.files_excluded` and `lsp.sites_excluded`. Why: on peer-app pyright had
at least 86,805 sites for its budget, and every request spent on an answer
that could not be kept, or on a migration impact never selects a test by, was
one not spent on application code. The cost: an excluded file is never
`lsp: true`, so a changed migration under a `partial` language is not trusted
and its impact falls back as any uncovered file does; it does not by itself
turn an incremental run's `ok` language `partial`.

A language server is memory-hungry (pyright on a large repository holds
several GiB), and requests equal limits (invariant 7), so the indexer's
resource class is sized for the server, not for bursting past it. A server
that hangs, crashes or exceeds its memory is stopped; its language is marked
`timed_out` or `failing` in `languages` with the reason, its edges stay
`ast`, and the run still succeeds. A server whose budget runs out while it is
still answering keeps the files it finished (revised 2026-10-20): the
language is `partial` ("pyright reached N of M files (K of S sites) in its
270-second budget"), with `files_covered`, every file row says `lsp: true`
or `false`, and impact trusts a changed file of that language only when its
row is `true`. Before this, a cut threw away every answer -- 7,106 resolved
sites from a healthy pyright on peer-app -- and every Python change there
answered the full suite. A crash or a memory stop still keeps nothing: a
server that was failing may have answered from a half-built program, and
nothing says from which answer on. A timeout is never a failed index: it is
a less certain one, and says so.

An incremental run asks the server only about the affected files and carries
every other file's edges, and its `lsp` flag, from the base. So unless it
re-asked every parsed file of a language, the language's status is the WORSE
of its own and the base's (`ok` < `partial` < `timed_out` < `failing` <
`unsupported`), and the reason says how many files this run asked about and
how many are covered (revised 2026-10-20). Taking the run's own status
made the console's banner flip with every run on peer-app: each full run
timed out, each incremental run between them asked pyright about a handful of
files, got `ok`, and read `partial` -- about an index whose other 1,400 Python
files were exactly as unanswered as before. The files it did answer still
count in `files_covered`, and impact trusts them under any coverable status.

**What happens for an unsupported language.** A language with a tree-sitter
grammar and no server listed (Ruby, Java, Rust in phase 1) gets symbols and
`ast` edges only and is marked `unsupported` with "no language server; edges
are syntactic". A language with neither falls back to RI0's file level
(`import` where a regex can find imports, `naming`, `co-change`) and is
marked `unsupported` with "file level only". The console's Settings show
this per language (mock-ups, section 11), and the impact query treats any
changed file in such a language as a fallback trigger (§4.4, P3).

**Where the tooling lives.** Two shapes, for the owner: **one indexer image**
carrying tree-sitter, its grammars and the four servers (about 1.5 GB;
simplest to run, one image to scan and pin), or **one image per language**,
each indexer step a workflow step per language and a merge step combining
their shards (smaller images, a language upgrade without rebuilding the
rest, more steps per index). The recommendation is the single image for
phase 1. Either way it is a pinned image in the platform's registry, not
something a caller names (invariant 10).

*Revised 2026-10-05:* the single image exists as
`images/agent-runtime-indexer`, built FROM `agent-runtime-base` by digest.
The toolchain had shipped in the base, where it added +188 MB (compressed)
to every agent start and only an index run used it. Contract request 48 (the
image half of request B, §6.3), accepted by the owner the same day, added
the `indexer` profile: claude-code on that image, and what index runs are
submitted as. [worker-images.md](worker-images.md) has the measurement.

### 3.6 The deterministic passes are the worker's steps (revised 2026-10-06, owner)

Until 2026-10-06 the indexer prompt told the agent to run the extractor
first and `swarm-repo-graph write` last, through its shell. Measured on
`task_209ba9e0c9c948e284e9` (`repo_4c5105947752b3f3`, 15:08-15:32): the
extractor wrote `repo-index.json` (1,685 files, 25,541 symbols, 48,717 call
edges), the agent's graph write was killed by Claude Code's 10-minute
command limit after 150 blobs, and its retry met the 412 of §2.5. Neither
pass reads anything a model has to read, so the worker runs them, around the
agent, as its own supervised steps (`apps/agent-worker/agent_worker/
indexrun.py`):

| phase | what | timeout, of a 1,800 s full run |
|---|---|---|
| `stage_base` *(incremental runs only, lane IX2, §3.4)* | the base's `repo-index.json` by the staged-input path, then `swarm-repo-graph read --commit <base_sha> --manifest-digest <recorded> --out $SWARM_WORK_DIR/repo-graph.base.json` | sized from the base graph's size, which its index's `graph.symbols` and `graph.edges` give at 600 bytes each: 20 s + 1.5 s a MB, at most half the extractor's budget (180 s of an incremental run's 360), which is also what an index without counts gets |
| `extract` | `swarm-repo-index --repo <checkout> --out $SWARM_WORK_DIR/repo-index.extract.json --graph-out $SWARM_WORK_DIR/repo-graph.json --lsp-total-budget-seconds <extract - 180>`, and one `--lsp-server-cost <server>=<seconds>` for each cost the signed prompt names (§3.5) | 0.4 of the agent's timeout, 720 s: twice the ~6 minutes measured |
| `agent` | the runner, from the extractor's output | what is left, less the write's reserve |
| `index_check` *(lane INDEX-ROUTES)* | the agent's `repo-index.json` against `RepoIndexSpec`, by the worker's restatement (`agent_worker/indexspec.py`) | none: a pure check, milliseconds |
| `graph_write` | `swarm-repo-graph write --graph ... --index $SWARM_ARTIFACTS_DIR/repo-index.json --repo-id <r> --destination tenants/<t>/repos/<r>/graph` | 0.15 of the agent's timeout, 270 s, reserved before the agent starts |

Why each rule:

* **Supervised like the runner.** A phase beats the lease, polls the
  control plane and checkpoints on the runner's cadences (invariants 5 and
  8): the extractor takes longer than `_heartbeat_meanwhile`'s bound. A
  fence, a cancel or a SIGTERM ends the attempt exactly as it would mid-agent.
* **A phase never fails the run.** An extractor that is missing, fails or
  times out leaves the agent to compute the mechanical fields itself, as the
  prompt has always allowed; `$SWARM_WORK_DIR/repo-index.phases.json` tells
  it why. A graph write that fails leaves the index without
  `graph.manifest_digest`, which promotion reads as "no graph"; the write is
  resumable, so the next run completes it. A timeout is a less certain
  index, never a lost one (§3.5).
* **The one phase that does fail the run is `index_check`**.
  Measured on peer-app, 2026-10-20: 3 of 19 runs were refused at promotion
  (`routes.N.kind` missing, `routes.520.handler` empty, `modules.4.purpose`
  over 300 characters), after the agent had exited, so the whole run was
  spent for nothing. Now the claude-code runner checks the document with
  promotion's own rules while the session can still be continued and gives
  the agent ONE repair turn naming exactly those `field: message` lines
  (`cliagent.INDEX_REPAIR_MAX_TURNS`); a document still refused fails the
  attempt with them, and the graph write never stores it. The worker image
  carries neither swarm_api nor pydantic, so `indexspec` restates the spec;
  `tests/unit/worker/test_index_output_repair.py` holds it to promotion's
  answers, line for line. Repeated errors of one list field are one line
  with a count and the first concrete location (`test_map[*].command: ...
  (300 entries, first test_map.0.command)`), and a list cut at 20 lines ends
  with `and N more`: on 2026-12-18 the first 20 errors were 20 of 300
  `test_map.N.command` lines, they hid a `truncated.0` error, and the run
  failed on it after its one repair turn. The extractor serves its routes in the index's own
  shape (`served_route`: `kind` `http` with method and path, or `export` for
  a Terraform block's address; no null keys), so the agent copies them as
  they are instead of re-mapping 538 rows by hand.
* **Each phase's duration is recorded**, in the step's
  `result_summary.repo_index_phases` and in the phases file, so "where did
  the 30 minutes go" is answered from the run, not from a log search.
* **The target comes from the signed spec** (invariant 9). The tenant and
  the bucket are the worker's own configuration; the `repo_id` is derived
  from the spec's tenant and `repository_url` by the registration's recipe
  (`repositories.repo_id_for`). `metadata.repo_index`, which the spec
  signature does not cover, is never read by the worker, so a rewritten
  metadata cannot point the write at another registration.
* **The prompt starts from the extractor's output** and no longer names
  either command line. It still names the graph prefix, as the one place the
  agent must never write.

Promotion is unchanged: it still checks the index's `graph.manifest_digest`
against the manifest the writer stored (§2.3, `repograph`).

Not in this change: the extractor's own time (~6 minutes, most of it
Pyright reaching its 300 s server budget). `full_every_days` is read since
lane IX2 (§3.4).

---

## 4. How the index is consumed

### 4.1 The issue-run planner

`POST /v1/runs` already reads the forge for the planner and puts the open work
in its prompt between two delimiter lines carrying the run id, as data
(`planner_prompt`, `apps/swarm-api/swarm_api/issueruns.py::planner_prompt`). The index
joins it the same way, **in phase 1, with no frozen-contract change**: when a
registration matches the issue's `owner/repo` and has a current index,
`planner_prompt` adds a section

    === REPO INDEX <run_id> <commit_sha> ===
    (repo-index.md, at most 24 KiB, with the staleness line of §5 first)
    === END REPO INDEX <run_id> ===

before the open work, inside the same 64 KiB budget, and the run stores
`index_sha` and `index_digest` beside `open_work`, so the plan records which
index it was made from and the console can show it as a "context used" chip.
The planner's instructions gain one sentence: use the index's `test_map` to
fill each step's `tests`, and its `territory` to keep steps out of files the
repository says are frozen. The planner still clones the repository: the
index tells it where to look, not what the code says.

A planner never **waits** for an index. If the registration has no current
index, the planner runs without one and the run says `index: none` with the
reason; if an index run is in flight, the planner uses the current (older)
index with its staleness line. Holding a planner for an index would hold an
issue run on work it can do without.

The compiled implement steps get the slice that concerns them: for each plan
step, the `tests:select` answer (§4.3) for the step's planned `files`, as a
short list in the step's prompt, which `compile_plan` composes today anyway.

### 4.2 Any step in the same repository, by name (invariant 10)

An agent or workflow step whose `repository_url` matches a registration asks for
the index **by name**, never by path: phase 2 adds one runner input to
`claude-code` and `codex`,

    "input": {"prompt": "...", "repo_index": true}

and the worker stages it exactly as it stages `input.issue` today
(`apps/agent-worker/agent_worker/issue.py`): it resolves the registration from
the agent's **own** tenant and `repository_url`, reads the current version's
objects with the tenant's own service account, checks the digest, writes
`work/repo-index.md` and `work/repo-index.json` beside the checkout — so they
are in no diff and no pull request — and adds one prompt line naming them.
A caller cannot name an object, a sha, a bucket or another repository's index:
the only value is `true`. That is invariant 10 applied to context: a caller
picks a runner profile by name and, now, a context by name, and the platform
resolves everything behind the name. A step asking for an index its
repository does not have starts without it and its prompt line says so; a
missing index is context missing, not an input failure, so it never ends an
agent `INPUTS_UNAVAILABLE`.

Phase 2 needs the frozen-contract request in §6.3, because `_CLI_AGENT_INPUTS`
(`apps/common/swarm_common/profiles.py::_CLI_AGENT_INPUTS`) declares `issue` as the only
input those profiles take, and swarm-api refuses an undeclared input.

### 4.2a The graph as a shell command: `swarm-lookup` (graph_shape `terse`, 2026-12-06)

**Why it exists.** Measured on this platform: steps that had the code graph
called it in **62 of 903** cases, while text searches were **53 to 71
percent** of build-step tool calls. The graph is precise (language-server
edges, §2.5) but reached the agent as a JSON tool behind a skill, and agents
work in the shell with `grep` and file reads. `swarm-lookup` gives them the
same graph in that shape: one command, plain lines, the same answers.

**What it is.** A command on the agent's `PATH`
(`apps/agent-worker/agent_worker/graphmcp/lookup.py`), installed by the
claude-code runner only when the workflow switch `graph_shape` is `terse`:

    swarm-lookup def NAME
    swarm-lookup callers NAME [--depth N]
    swarm-lookup callees NAME
    swarm-lookup tests NAME|FILE
    swarm-lookup importers FILE|MODULE
    swarm-lookup outline FILE
    swarm-lookup section FILE NAME|START-END
    swarm-lookup affected FILE...

and, over the document layer ([document-layer.md](design/document-layer.md),
"How an agent gets it"), each answer framed as repository text and redacted
line by line:

    swarm-lookup docs-for [PATH|SYMBOL] [--from-code]
    swarm-lookup section DOC.md HEADING|ANCHOR|NUMBER|DOC.md#ID [--subtree] [--from-line N]
    swarm-lookup doc-links DOC.md[#ID] [HEADING]
    swarm-lookup doc-search WORDS...
    swarm-lookup overview [PAGE NAME] [--all]

**The edges a document answer shows, by evidence kind.** The Markdown pass
(`images/agent-runtime-indexer/repo-index/repo_index_markdown.py`, its
`CONFIDENCE` table) emits these evidence kinds, each with one declared
confidence:

| edge | evidence | confidence |
|---|---|---|
| section links to a file or directory | `link` | 1.0 |
| section links to a section | `link-anchor` | 1.0 |
| section names a file (inline code that is a tracked path) | `code-path` | 0.95; 0.8 for a directory |
| section names a file (a path relative to the doc) | `code-relative` | 0.85 |
| section names a file (a bare path with a `/` in prose) | `bare-path` | 0.8 |
| section names a file (a unique path suffix, two segments or more) | `code-path-suffix` | 0.75 |
| section names a file (a unique basename) | `code-basename` | 0.5 |
| section names a symbol (`path::qualname` that is a symbol id) | `code-symbol-id` | 0.95 |
| section names a symbol (a unique qualified name) | `code-qualname` | 0.75 |
| section names a symbol (`path::name` reached through a suffix, a basename or the end of a qualname) | `code-path-symbol` | 0.75 |
| section names a symbol (the unique tail of a qualified name) | `code-qualname-tail` | 0.6 |
| section names a symbol (a bare identifier) | `code-name` | 0.5 |
| source file names a doc | `code-text` | 0.9 |
| source file names a section | `code-text-section` | 0.8 |

**`docs-for`** lists the edges the context pack would show: confidence at
least `DOC_MIN_CONFIDENCE` (0.8, imported from `contextpack.retrieve`, never
restated in the lookup). The weaker ones are counted on one line per answer,
by evidence kind, for example `not shown: 4 weaker mentions under confidence
0.8: 3 code-qualname, 1 code-path-symbol`. Since the extractor added the path
suffix and qualified-name shapes, a hidden edge is not always a guess from a
bare word, so the line names what each one is. A subject that is a file
counts every symbol of the file. A subject that is a class (a `def` kind in
`MEMBER_KINDS`) also counts the edges to its members, `path#Class.member`:
a section that names two methods of a class names the class. Each row
prints the member it links to, and the same confidence gate applies. A
function or method subject counts only itself. `def` is asked for the kind
only when the edge shard holds an edge to such a dotted name, so an answer
with nothing to count costs no extra question. A row prints its section's
place and heading, which live in the `sections` shard of the document's
directory: one shard holds every document of `docs/`, about 2,400 rows here.
docs-for does not page all of it for the few sections its edges name. The
writer stores a shard's rows grouped by document in path order, and `index`'s
cursor is an offset into that order, so a few one-page probes find where the
document's rows start, and only its own pages are read, with just the fields
the row prints (`DOCS_FOR_FIELDS`). If any named section is not found that
way, the whole shard is read as before, so no section is missed. Measured on
a real index of this repository, whole command, median of seven: a class
subject (`apps/agent-worker/agent_worker/graphmcp/snapshot.py#Snapshot`)
takes 1.41 s, against 1.36 s on origin/main, which answered UNKNOWN for a class
and read no section at all (1.04 times). A file subject
(`apps/agent-worker/agent_worker/graphmcp/snapshot.py`) takes 1.43 s, against
2.12 s on origin/main.

**When the name is not an indexed symbol (2026-12-27).** `docs-for` falls back
to the names index ("The names index" above). It lists the sections whose
inline code holds the name, in the usual rows and pages, each labelled:

    docs/a.md:3-9  Doc > Gate  text match: `GATE_SLOTS` appears in a code span; it is not an indexed symbol

Such a row says the text is there, not that the graph links the two. It has no
confidence, and it never stands beside an edge: a name with a symbol or any
edge, a hidden weak one included, answers exactly as it did before. A dotted
name that ends with the one asked for also matches, as
`secretrelease.GATE_SLOTS` does for `GATE_SLOTS`, when the name has six
characters or more. The label prints the name as the section writes it. Whole
matches come first, then path and line order. A name at the 50-section cap adds
`not shown: any section past the 50 the index keeps for one name`. The exit code
is 0, as for any answer with rows. A name with no text match either is UNKNOWN
(exit 4), as before. The index is read from the staged snapshot only, so a
served graph has no fallback.

**`doc-search`** ranks a section by BM25F over what its row already stores,
with no body text: its own heading (weight 1), the headings above it,
including the document's title (1), its 200-character lead (1.5), and its
document's path and title (1). Every field has BM25's usual length
normalisation (`b` 0.75). A score is also scaled by the square root of the
share of the question's idf the row matches, so a row that repeats one common
word ranks under one that matches several. The first ten rows hold at most
three sections of one document (`DOC_FIRST_PER_DOCUMENT`,
`DOC_DIVERSE_ROWS`); the document's other sections follow in score order on
later rows and pages, so every match is still reachable.

**Body terms (2026-12-08).** When the index has the `section_terms` layer,
`doc-search` adds the section's stored body terms as a fifth field, with
weight 0.5 (`DOC_BODY_WEIGHT`) and `b` 0.75. That is below a heading's 1, so
a heading that names the question still wins a tie, and above nothing, so a
section whose body explains the question is found when no heading names it.
The layer is read from the staged snapshot only, and a term is never printed.
Without the layer, from an older index, a served graph, or a ceiling that
dropped it, the four fields rank exactly as before. The unknown answer says
which search ran: "no heading or lead" without terms, and "no heading, lead
or stored body term" with them.

On the development set (now 64 questions, 26 of them added for this change:
sections whose body, not their heading, answers the question), on a real index
of this repository built with the real indexer (the tree without
`benchmarks/document-layer`), first-three hits are:

| ranking | the first 38 | the 26 added | all 64 |
|---|---|---|---|
| origin/main (61bc233) | 15 | 9 | 24 |
| with body terms | 19 | 20 | 39 |

A review found that one of the 26 added rows targeted a benchmark gold
section (docs/design/failure-review.md, heading line 64). It was replaced by a
question on docs/design/graph-answer-cache.md, heading line 483, and the old
target joined `BENCHMARK_TARGETS`, so no development row may use it again. The
replacement was chosen without reading the benchmark, so as with the earlier
ten, the stored list guards only against the targets the reviews named; it does
not show that no other added row is a benchmark target. The numbers above were
measured again after the replacement and after the extractor's credential
checks were tightened (2026-12-08); before, the table read 19, 19 and 38.

The per-document limit and the coverage scaling were judged again on the 64,
one constant at a time, on that index. Three sections per document scores 39,
and so do 2, 4 and 10, so the limit stays at 3. A document's fourth section
follows the first ten rows in score order, on later rows. A coverage exponent
of 0.5 scores 39, 1.0 also scores 39, 0.25 scores 37 and 0 scores 38. It stays
at 0.5, which keeps long questions from favouring rows that match only
filler words. A body weight of 0.5 scores 39, 0.75 and 1.0 also score 39, and
0.3 scores 36. It stays at 0.5, the lowest of the best, below the heading.
Medians of three runs on the index before the replacement, before and after: `doc-search` 2.06 s and 2.49 s
(1.21 times), `docs-for` 1.76 s and 1.70 s, and `section` 1.33 s and 1.32 s.

The constants were judged on a development set of 38 questions over this
repository's docs (`tests/unit/worker/graph_lookup_doc_devset.jsonl`). Its
first version shared nine target sections with the benchmark's questions, and
a later review named a tenth. Those rows were replaced, and the lookup tests
keep the ten targets as a stored list that no development row may use. The
list holds only the targets those reviews named, so it is a guard against
those ten, not a proof that no other benchmark target is in the set. The
result was checked on 22 held-out questions written before the judging and
kept out of the repository. On a real index of this repository (the tree
without `benchmarks/document-layer`), first-three hits are:

| ranking | development set (38), before the tenth row was replaced | held out (22) | development set (38) as it stands |
|---|---|---|---|
| origin/main's BM25 over heading path and lead | 10 | 8 | 14 |
| this ranking's first constants (heading weight 3, `b` 0.3 for the short fields, the full idf share, two sections per document) | 8 | 7 | 17 with the heading weight on the leaf heading, 15 on both heading fields |
| this ranking as it ships | 14 | 8 | 16 |

The first constants were under origin/main on both sets at first, so they
were dropped. A wide range of settings scored 14 and 8; none of the settings
best on the development set scored more than 8 held out, so the held-out
result is "no worse than origin/main", not a gain. After the tenth row was
replaced the constants were judged again on the development set (the held-out
questions were not re-run): no single change of one constant scores above 16
(heading weight 3, every weight 1, a lead weight of 2, `b` 0.3 and four
sections per document score 16; the full share, no share and two sections per
document 15). The first constants together score one question more under one
reading, which does not outweigh their held-out loss, so the constants stay.
A document-level lift, from the headings of the whole document, was tried and
left out: it put a document's every section above the right one. The
remaining misses mostly ask in words that only a section's body holds, and
the index stores no body text.

**`overview --all`** prints a community's name in the command column only
when the redaction rules find nothing in that printed command. Otherwise, and
for namesakes, the row opens the page by its id. An ambiguous page name is
answered through the same page helper as every other list, with the 4 KiB cap
and the `cut` trailer.

Every answer comes from the graph tool server's own handler,
`tools.HANDLERS["lookup"]`, over the same delivery as the MCP tools: the
staged snapshot, or the shared graph service with the step's own ticket
through the pod's shim. There is no new network path. The output is the same
for every subcommand:

- The first line names the snapshot's commit and says whether it is behind
  the checkout.
- Each result is one line, `path:line  kind  name`, plus a short signature or
  source line where it helps. Rows are sorted by path, then line, so one
  snapshot always gives one answer.
- A page holds at most 60 lines or 6,000 characters by default (`--limit`).
  The last line says how many results were cut and gives the exact command
  for the next page.
- When the list was built from edges that are not all language-server edges,
  it ends with `possibly incomplete: N of M edges are heuristic`, and callers
  found through heuristic edges are marked.
- Rows on paths changed since the snapshot are marked `stale`.

Two cases have their own exit codes, never an empty success: zero results
print `unknown: not in the index`, and an ambiguous name prints its
candidates.

**Isolation (invariant 9).** The runner writes the delivery
(`graph-lookup.json`: the snapshot or the pin, ticket file and service URL,
and the checkout) and the launcher beside the CLI's settings, outside the
checkout. The launcher finds that file from its own location. No argument
names a repository, snapshot, URL or workspace, the command reads no
environment variable, and the interpreter runs with `-I`. So the command
reads only what the step's own ticket or staged snapshot allows.

**The switch (invariant 10).** `graph_shape: terse` is one more named value
of the existing per-workflow switch (`swarm_api.validation
.DISPATCH_SWITCH_CHOICES`, `graphstage.SHAPES`). It is **off by default**: an
unset switch is still `skill`, so no deployment's behaviour changes until a
workflow sets it. With it on:

- the code-graph skill is not written and the `swarm-graph` server is not
  registered, so none of the ten tool schemas load;
- the system prompt carries one line (`GRAPH_TERSE_SYSTEM_NOTE`) saying
  when the command pays: before a grep for an identifier, and before opening
  a large file;
- the grep hint hook names the exact command, `swarm-lookup callers NAME`.

The arm is recorded where `graph_shape` already is: `stage.json` and
`result_summary.switches`. Each step's calls are counted by subcommand under
`lookup`, beside `families` in the runner's `tool_calls` metric. The counts
carry across runner processes like the family counts do. Nothing here creates
infrastructure demand: the command runs inside the agent's existing
container, against the snapshot or service the step already has.

#### The answer with the grep or the read: `terse-hooks` (2026-12-06)

**Why.** A command the agent must remember to run is still skipped. Steps
that had the graph called it in 62 of 903 cases, while text searches were 53
to 71 percent of build-step tool calls. On 20 symbols, a text search answered
with about 13,400 tokens and 34 false caller hits; terse index lines answered
with under 8,000 tokens and none. So the answer has to arrive at the moment of
the grep or the read, not wait to be asked for.

**What.** `graph_shape: terse-hooks` is its own value of the switch, so the
experiment has lookups alone (`terse`) and lookups plus hooks as separate
arms. It is off by default, and a misspelled value is refused like any other.
With it on, everything `terse` does stays on, and the claude-code runner adds
two PreToolUse hooks (`runners/graph_lookup_hook.py`, the logic in
`apps/agent-worker/agent_worker/graphmcp/lookup_hooks.py`):

- **The search hook.** It runs on a Grep call, or a Bash `grep` or `rg`,
  whose pattern is one identifier-shaped name, by the same rule the grep hint
  uses. It attaches the definition line, then callers and tests as
  `file:line` lines. The first line says the answer comes from the code index,
  at which commit, and whether the index is behind. Then come the command's
  own `possibly incomplete` and `stale` marks. The last line is the exact
  `swarm-lookup` command for the rest, with its `--offset`. A regular
  expression, a phrase, an unknown name or an ambiguous name gets nothing.
- **The read hook.** It runs on a whole-file read: the Read tool with no
  offset or limit, or `cat` of exactly one file. When the file has over 400
  lines and the index covers it, the hook attaches the outline (symbols with
  line ranges, at most 40 lines) and one line naming `swarm-lookup section
  FILE NAME`.

Both answers are `lookup.answer` over `lookup.Graph`, the command's own
parser, handler and formatting, through the same delivery.

**Limits** (named constants in `lookup_hooks.py`, each with its reason):

| Limit | Value |
|---|---|
| Time for one answer (`HOOK_SECONDS`); past it, nothing is attached | 2 seconds |
| One search attachment (`SEARCH_MAX_LINES`, `SEARCH_MAX_CHARS`) | 12 lines, 1,200 characters |
| Smallest file outlined (`READ_MIN_LINES`) | over 400 lines |
| Outline length (`OUTLINE_MAX_LINES`) | 40 symbol lines |
| Attachments per step (`MAX_ATTACHMENTS`); then the hooks stay silent | 20 |

Each name and each file is answered once per step. The cap also counts the
attachments of the attempt's earlier runner processes, carried in the ceiling
state; the once-per-name memory starts afresh in a restarted runner process.
When the step's own graph
delivery failed, nothing is attached for the rest of the step. The hook's
time is the search's time, so the time limit is strict. A large snapshot that
cannot be opened and asked within 2 seconds attaches nothing, and the
`skipped_time` count shows it.

**Never blocks or alters the call.** The only output is
`hookSpecificOutput.additionalContext`. The hooks never write `updatedInput`
or a permission decision. They exit 0 on every path, and a failure writes
nothing, so the call runs as asked.

**Isolation (invariant 9).** The hook's one argument is its state file,
beside the CLI's settings. The delivery it reads is the `graph-lookup.json`
beside that file, the same one `swarm-lookup` reads. It reads no environment
variable and runs with `-I`. Nothing in the tool call names a repository: a
Grep's `path` is ignored, and a read is answered only for a file inside the
delivery's own checkout.

**Counts.** Each step's counts go under `lookup_hooks`, beside `lookup` in
the `tool_calls` metric: attachments by hook (`search`, `read`), and
`skipped_time`, `skipped_cap`, `skipped_unknown`, `skipped_ambiguous` and
`skipped_unavailable`. A step without the hooks reports `null`. The counts
carry across runner processes like the lookup counts do. A strict mode that
refuses a first search or read is not built.

### 4.3 "What tests should run for this diff"

`POST /v1/repositories/{repo_id}/tests:select` takes changed paths and
answers which tests cover them, from the current index's `test_map`:

    {"paths": ["src/api/routes/users.py", "src/api/models.py"]}
    ->
    {"index_sha": "...", "head_sha": "...", "behind_by": 3, "stale": false,
     "tests": [{"target": "tests/api/test_users.py", "command": "uv run pytest tests/api/test_users.py -q",
                "because": ["src/api/routes/users.py"], "evidence": "import"}],
     "always": [{"target": "tests/unit/test_contract.py", "because": "declared in CLAUDE.md"}],
     "unmapped": ["src/api/models.py"],
     "fallback": "uv run pytest tests/api -q"}

`unmapped` is the honest half of the answer: a changed path the map has no
edge for is listed, and the `fallback` is the narrowest suite whose directory
contains it, never an empty list that reads as "no tests needed". Paths are
data: the route matches them against the index and never touches a
filesystem, so a `../` in one is a path that matches nothing.

Who calls it:

* **implement and fix steps** — in phase 1 through their prompt (§4.1), in
  phase 2 through the staged JSON, which carries the whole map so the agent
  can select for its own diff after it is written. CLAUDE.md asks an agent to
  run the offline unit tests for what it touched; this is how it knows which.
* **the merge step** (docs/merge-step.md, gated on the step-spec-signing gate) — before merging, it
  asks for the pull request's changed paths and records in its checklist
  which selected tests ran in CI and which did not. **Advisory in v1**: the
  merge step's gate stays the required GitHub checks (merge-step.md §5.2); a
  selection derived from an index an agent wrote is context, not a gate.
  *Revised 2026-10-04:* the owner asked for the selection to decide what a
  pull request must pass. §4.4 sets out three ways it can, for the owner to
  pick; until a pick, this paragraph stands.
* **the operator**, through the console's repository page and an MCP tool
  (`swarm_repo_tests`, lane RI5), before turning a local commit into a pull
  request.

---

### 4.3a The commit / pull-request impact query (revised 2026-10-04, owner)

`tests:select` answers from paths. The impact query answers from symbols:
diff → changed symbols → transitive callers, to a bounded depth → covering
tests → a test plan with a reason per test.

    POST /v1/repositories/{repo_id}/impact
    {"pull_request": 57}            or   {"commit": "<sha>"}
                                    or   {"base": "<sha>", "head": "<sha>"}
    {"depth"?: 3}

1. **The diff.** swarm-api reads it from the forge — the pull request's files,
   or `GET /repos/{o}/{r}/compare/{base}...{head}` for a commit (its first
   parent is the base) — with the token that resolves for the repository
   ([git-tokens.md](git-tokens.md) §3). The hunks give changed line ranges
   per file; nothing is checked out.
2. **Changed symbols.** Each hunk is matched against the graph of the nearest
   indexed commit: removed and modified lines against the **base**'s
   symbols (what the change touched), added lines against the head's if it
   is indexed. A symbol the head adds that no index has seen yet is listed as
   `unindexed`, and its file falls back to file level.
3. **Transitive callers, bounded.** A breadth-first walk over the reverse
   `call_edges` from each changed symbol, to `depth` (default 3, at most 6,
   per repository in Settings), stopping a path whose confidence product
   falls below 0.2 and recording where it stopped (`low_confidence_cut`), so
   a short answer is never mistaken for a complete one.
4. **Covering tests.** The union of `symbol_test_map` for every changed and
   affected symbol, every test file the diff itself changes, and the
   `always` set.
5. **The test plan**, each test with its reason:

       {"base_sha": "...", "head_sha": "...", "index_sha": "...", "stale": false,
        "changed_symbols": 4, "affected_callers": 17, "selected": 12, "total_tests": 1480,
        "tests": [{"id": "tests/api/test_orders.py#test_empty_cart_total",
                   "command": "uv run pytest 'tests/api/test_orders.py::test_empty_cart_total' -q",
                   "reason": "reaches OrderService.total (changed) via checkout_total, depth 2",
                   "evidence": ["lsp", "lsp"], "confidence": 0.9}],
        "fallback_triggers": [{"kind": "test_config_changed", "path": "tests/conftest.py"}],
        "unmapped": [...], "low_confidence_cut": [...]}

`fallback_triggers` lists what §4.4's policy P3 would fall back on, under
every policy, so the console can show it whichever policy is picked: a build
or test configuration file, a shared fixture (`conftest.py`, a `fixtures/`
or `testutils/` module), a changed symbol with an edge below 0.4 on its path
to every test that reaches it, a changed file in a language marked
`unsupported` or `failing`, or marked `partial` or `timed_out` when no
language server covered that file (its graph row's `lsp` is not `true`), an
`unindexed` symbol, and an index
that is stale (§5). The query reads only the reverse shards of the modules on
its frontier, so its cost scales with the change, not the repository. The
same answer serves a commit and a pull request; the console draws both
(mock-ups, section 9).

### 4.4 Test selection for merge (revised 2026-10-04, owner)

The owner asked that the selection, based on the AST for a repository or a
commit, "choose what tests need to be ran before a PR is green and can be
merged". Three policies, written out for the owner, not decided here. The
mock-ups draw one screen per policy (section 10), so the owner picks the
policy by picking the screen. Each is set per tenant as a default and may be
overridden per repository (`selection_policy`, §6.2).

**(P1) Selected tests are the merge gate.** A pull request is green when its
selected tests pass. The full suite runs on a schedule (nightly by default)
and on the default branch after each merge; a failure there opens an issue
through the bug form with the failing tests, the merged pull requests since
the last green full run, and the impact plans that left the failing test
out. Fastest feedback and cheapest; a selection miss reaches the default
branch and is caught after the fact.

**(P2) Selected tests run first as a fast gate; the full suite is still
required.** The selected tests report within minutes and a failure stops the
pull request early; green still needs the full suite. No change to what
merging means today, only a faster red. Cheapest to trust, saves no CI time
on a green pull request.

**(P3) Selected tests gate merge, except where the selection cannot be
trusted, which falls back to the full suite.** The fallback triggers are
§4.3a's `fallback_triggers`: build or test configuration touched, a shared
fixture changed, a changed symbol reached only through low-confidence edges,
an unsupported or failing language, an unindexed symbol, a stale index. The
check's summary names the trigger. Most pull requests get P1's speed; the
ones the graph cannot speak for get P2's certainty.

**How "green" reaches the forge.** As one check run on the pull request's
head sha, named `swarmcloud/selected-tests`, whose summary carries the plan:
"12 of 1,480 selected · policy P3 · no fallback", then each test with its
reason, and for P2 or a P3 fallback the full suite's result. Its conclusion is
`success` or `failure`; never `neutral`, which the merge step treats as not
green for a required check (merge-step.md §5.2). A check run can only be
created by a GitHub App, so the poster is either a SwarmCloud checks App or
GitHub Actions itself — the two execution modes below.

**How the merge step reads it.** The merge step (lane M1a; the owner's
decisions are recorded on the merge-step design) already reads the branch's required checks
from GitHub's rules endpoint, each pinned to an `app_id`, and requires every
one to be completed with `success` or `skipped` at the pinned sha
(merge-step.md §5.2); a required check with no `app_id` is refused. So the
selection needs **no special case in the merge step**: the repository's
ruleset lists `swarmcloud/selected-tests` as a required check pinned to the
App that posts it, and the merge step reads it alongside the repository's
other required checks exactly as it reads them. What differs by policy is
the ruleset, and the console's repository Settings say which it should be:
under P1 the full-suite checks leave the required set; under P2 they stay;
under P3 they leave it, and `swarmcloud/selected-tests` itself runs the full
suite when it falls back. Under every policy the repository's lint, type and
build checks stay required: the selection is about tests only.

**Two ways to run the selected tests in a repository whose CI is GitHub
Actions:**

* **(X1) SwarmCloud runs them itself, in a test step.** A workflow step after
  the implement and fix steps runs the plan's commands — taken from the
  repository's own index (`commands`, `test_layout`), never from a caller
  (invariant 10) — in the tenant's worker, admitted and counted like any agent
  (invariants 1-3). A separate agent-free step, the way `post-verdict` is in
  merge-step.md, posts `swarmcloud/selected-tests` with a SwarmCloud checks
  App whose key is `swarm-tenant-<tenant>-git-checks`, read only by that
  step. Works for any CI and keeps the repository's CI minutes untouched;
  it does not reproduce the repository's CI environment (service
  containers, CI secrets), so a test that needs one is a fallback trigger.
  Needs request (C).
* **(X2) SwarmCloud passes the list to the repository's CI.** SwarmCloud
  calls `workflow_dispatch` on a workflow the repository adds
  (`swarm-selected-tests.yml`), with inputs carrying the head sha and the
  test ids. The dispatch is made on the **default branch's** copy of the
  workflow, which checks out the head sha — so a pull request cannot rewrite
  the workflow that judges it. A `workflow_dispatch` run's own check suite
  and job check runs attach to the commit the dispatched ref points at (the
  default branch's HEAD, `GITHUB_SHA`), **not** to the sha the job checks
  out, so the job's own check run is never on the pull request and is not
  the gate. The workflow therefore **posts the gate itself**: its last step
  creates a check run with the Checks API (`POST
  /repos/{owner}/{repo}/check-runs`, `head_sha` = the input sha, `name` =
  `swarmcloud/selected-tests`, the plan in its summary) using the job's
  `GITHUB_TOKEN` with `permissions: checks: write`. That check run is
  attributed to GitHub Actions' `app_id`, so the ruleset still pins it to
  GitHub Actions' `app_id` as every rule in docs/ci.md does, and the merge
  step reads it at the pinned head sha like any required check. A commit
  status cannot stand in for it: a status has no `app_id`, and merge-step.md
  M5 refuses a required check without one. Needs the
  `workflow_dispatch` capability on the resolved token
  ([git-tokens.md](git-tokens.md) §5.1) and a workflow file in the
  repository. Inputs are strings with a size limit, so a plan too long for
  them falls back to the full suite and says so.

The choice of X1 or X2 is per repository and is also for the owner;
the mock-ups show both on the PR card.

**Integrity, stated because a gate is now at stake.** Under P1 and P3 the
graph decides what must pass, so whoever can write the graph can shrink the
gate. §2.5 says how that is closed (an agent-free indexer step, request B,
and the `graph/` prefix carved out of the worker's write grant), and P3's
fallback and P1's scheduled full suite are what catch a selection that was
wrong without being forged.

---

## 5. Staleness

### 5.1 An index older than the head it describes says so

Every place an index is served carries three values: `index_sha` (what it
describes), `head_sha` with `head_read_at` (the default branch's head when last
polled) and `behind_by` (commits between them, from GitHub's compare API,
read when the head is polled). The rules:

* **current** — `index_sha == head_sha`.

`behind_by` and the stored compare (`head_relation`) are readings of ONE pair,
`(current_sha, head_sha)`, so they are settled from those two shas whenever
either moves and again on every read (`settle_relation` in
`swarm_api/repositories.py`): 0 with no compare when the index is the head, the
compare's own count only when it is of exactly this pair, and unknown
otherwise. Before that, the registration kept whatever the last poll's compare
said: on 2026-10-11 an index at its head was served as "2 behind" with 20
changed files from a compare a day older than the index (live QA RSA-3), and a
planner reading `behind_by` would have distrusted 20 files that had not
changed.
* **behind** — the index describes an ancestor of the head. Served, with the
  line "This index describes `<index_sha>`, N commits behind `<head_sha>`
  (read <time>); files changed since: …" first in every rendering, and up to
  50 of the changed paths, so a consumer knows which parts to distrust.
* **stale** — behind the head for longer than the registration's
  `interval_hours` and a 12-hour grace (36 hours at the default), built more
  than 7 days ago and behind, or the index's sha is not an ancestor of the
  head (a force-push): served with `stale: true`, the console draws it in the
  warning colour, and an index run is queued if none is in flight. How long
  is `behind_since`, stored where the head and the index move
  (`repoindex.settle_behind`): the head read that first finds the head past
  the index sets it, later reads keep it, a promotion short of the head sets
  it to that run's queued time (the head moved on no earlier), and a
  promotion at the head clears it. The console's meta line says "behind
  since <time>". This replaced "behind by more than 200 commits" (revised
  2026-10-20): GitHub's compare counts a merged branch commit by
  commit, so peer-app's "77 commits behind" was one merge (a single merged pull request) --
  a count says how much merged, not how long the index has been out of date.
* **unknown** — the head has never been read (polling off, or the token lost
  access): the freshness is a dash with that reason, never "current".

A consumer is never handed an index without these, so "the index said there
were no tests for that file" can always be answered with "the index was 40
commits old and the file was added since".

### 5.2 Security notes (minors; functionality first)

Tenant isolation is the one property that is not a minor, and §2.3 and §2.4
are how it holds: the index is written and read only under the tenant's own
prefix, with the tenant's own credentials, and never shared. The rest are
minors, listed so they are decided rather than discovered:

* **The index is agent-written text.** A repository's own content can steer
  the indexer, and an agent in the same tenant can overwrite an artifact
  after it is written. The digest recorded at promotion catches the second;
  the first is bounded by the schema (data fields only, no instructions
  field), by the planner's delimiters, and by the prompt line calling it
  data. A minor because it is the same tenant's own repository and agents.
* **Paths and purposes are masked like open work.** Every string goes through
  the same `neutral_line` masking `read_open_work` applies before it is
  stored or rendered, with the tenant's token as a literal to redact.
* **The webhook secret** (phase 3) is a Secret Manager secret per
  registration, never a field on the record, never in a log line.
* **`tests:select` reveals file paths** to anyone in the tenant, which the
  repository's clone already does; the impact query and the graph explorer
  (revised 2026-10-04) reveal symbol names the same way.
* **A merge gate built on the graph** (§4.4 P1 or P3) is not a minor: it is
  why §2.5 asks for an agent-free indexer and a carved `graph/` prefix
  before either policy is enabled.
* **Git tokens** have their own rules in [git-tokens.md](git-tokens.md) §5.4:
  served as labels, never as values, and never in an `aria-label` or a copy
  button.

---

## 6. API sketch

### 6.1 Routes

All tenant-scoped exactly as issue runs are: the caller's tenant is resolved
from their identity, and another tenant's `repo_id` is a 404
indistinguishable from a missing one.

| route | does |
|---|---|
| `POST /v1/repositories` | register: `{"repository": "owner/repo", "default_branch"?: "...", "allowed_profiles"?: [...], "index"?: {...}}`; reads the forge once (§1); idempotent on `repo_id` |
| `GET /v1/repositories` | the tenant's registrations with freshness (§5), last index run, schedule and `test_map` coverage (counts of modules, §6.2) |
| `GET /v1/repositories/{repo_id}` | one registration, with its last 20 index runs and the runs and workflows that used its index |
| `PATCH /v1/repositories/{repo_id}` | schedule, trigger, `allowed_profiles`, `default_branch`, `paused` |
| `DELETE /v1/repositories/{repo_id}` | unregister; typed confirmation in the console. Before the registration goes, every enabled grant on its repository secrets is disabled and re-signed off, each secret's in one transaction with its audit row (`detail.authority`: `repository_delete`), because the registration document is writable back and a re-registration has the same `repo_id`: without this, the release-time check stops only an honest removal and re-registering revives the grants (secrets-scopes.md §2.1). It fails closed: if the disable raises, the registration stays and the error is the answer, never a 204. The log line counts the grants disabled, no names or values. Only the caller's workspace's secrets are read, so another workspace's `repo_id` disables nothing and is still a 404; a repository with no secrets costs one extra read. The role gate is unchanged (`member`). The agent artifacts are left to the artifact lifecycle; since IX3 nothing deletes the registration's `repos/<repo_id>/` objects (index copies, graph), because the lifecycle never matches `repos/` and no index run sweeps an unregistered repository -- they stay until deleted by hand (§2.3) |
| `POST /v1/repositories/{repo_id}/index:run` | queue an index run now (`{"kind": "full" \| "incremental"}`); the in-flight rule of §3.1 applies |
| `GET /v1/repositories/{repo_id}/index` | the current index's summary and freshness; `?sha=` for a kept version; `?format=json` for the structured document |
| `POST /v1/repositories/{repo_id}/tests:select` | §4.3 |
| `POST /v1/admin/repositories/poll?tenant_id=` | the Cloud Scheduler job's route (§3.3); admits only the scheduler's OIDC identity |
| `GET /v1/repositories/{repo_id}/graph` *(revised 2026-10-04)* | the module dependency graph of the current (or `?sha=`) version, aggregated for drawing: modules, weighted edges, per-module hot-spot and test-reach figures; `?cluster=package` |
| `GET /v1/repositories/{repo_id}/symbols` *(revised)* | `?q=` symbol search; `?id=<symbol>&depth=2&direction=callers\|callees\|both` the call graph centred on one symbol, each edge with evidence and confidence; `?id=<symbol>&tests=1` its test map |
| `POST /v1/repositories/{repo_id}/impact` *(revised)* | §4.3a: a pull request, a commit or a base..head range → the test plan |
| `GET /v1/repositories/{repo_id}/languages` *(revised)* | the `languages` table: per language, grammar, server, status and fallback |

The graph routes read the shards of §2.5 with swarm-api's existing read of
the tenant's prefix, and answer from the manifest named by the version's
recorded digest. Every answer carries the staleness values of §5. Token
routes are in [git-tokens.md](git-tokens.md) §7.

### 6.2 Firestore documents

Kept by their own module, read and written there only, not through
`store.py` or `codec.py`, for the reason `issue_runs` gives
(`apps/swarm-api/swarm_api/issueruns.py` (`THIS MODULE KEEPS ITS OWN DOCUMENT`)): the shape is not the frozen
contract's and must not leak into it.

    repositories/{repo_id}
      tenant_id, forge, owner, repo, repository_url, default_branch,
      allowed_profiles, created_by, created_at, updated_at,
      index: {interval_hours, on_change, min_change_interval_minutes,
              full_every_days, paused,
              current_sha, current_digest, last_indexed_at, last_kind,
              head_sha, head_read_at, behind_by, etag,
              pending_sha, in_flight_task_id, coverage},
      graph: {depth (default 3, 1-6), min_confidence (default 0.2),
              languages_enabled}                   (revised 2026-10-04)
      selection_policy: {policy (P1|P2|P3|off), mode (X1|X2),
                         inherited_from_tenant}   (revised 2026-10-04)

    repositories/{repo_id}/index_versions/{commit_sha}
      task_id, attempt_id, json_object, md_object, digest, kind, base_sha,
      built_at, bytes, truncated,
      graph_manifest, graph_digest, languages      (revised 2026-10-04)
      repo_id, index_object, object_digest         (revised 2026-10-06, IX3: the
                                                    kept copy under repos/, §2.3)

    repo_index_runs/{task_id}
      tenant_id, repo_id, commit_sha, kind, trigger (interval|change|manual),
      state (mirrors the agent), queued_at, ended_at, end_cause

    issue_runs/{run_id}                     (existing; two new optional fields)
      index_sha, index_digest

    impact_plans/{plan_id}                  (revised 2026-10-04)
      tenant_id, repo_id, pull_request, base_sha, head_sha, index_sha,
      policy, plan_object, selected, total_tests, fallback_triggers,
      check_run_id, conclusion, created_at

    tenant_settings/{tenant_id}.selection_policy   (revised; the tenant default)

`repo_index_runs` duplicates a little of the agent for one reason: the
repository page lists a repository's index runs, and a query over all agents by
a metadata key is a composite index on a collection every other lane writes.
Indexes: `repositories (tenant_id, owner, repo)` and
`repo_index_runs (tenant_id, repo_id, queued_at desc)`.

`index.coverage` is **counts, not a ratio** (decided 2026-10-07, QA G4-03):
`{modules, modules_with_tests, test_map_edges, always_tests}`, written by
`coverage()` in `swarm_api/repoindex.py` when a version is promoted. The
console draws it as "20 of 83 modules", the bar filled to that share, with
"1,339 edges · 7 always-run" under it. The unit is the index's *modules*
because that is what the index can count: a `test_map` edge's source is a
glob (`apps/common/swarm_common/**`), so the share of *source files* with a
test edge, which the first mock-up drew as a percentage, is not something
the index knows. The console and its mock-up had expected a 0-1 ratio the API
never served, so every card drew "Tests mapped —" with a tooltip saying the
index had not reported it; a percentage of modules relabelled as source
files would be the same mistake in a quieter form. The module count also
differs from the graph's: the index lists every module its indexer named,
docs and config included, while a graph node is a directory holding at
least one parsed code symbol (`module_graph` in `impact.py`), and the Graph
tab says so beside both numbers.

A count that is a cut says so. The indexer cuts `test_map` (and other lists)
to fit its byte budget and names them in the document's `truncated`; the
coverage block carries that list and `test_map_edges_capped`, because a card
that read "1,000 edges" next to another repository's "3,150" presented the
budget as the repository's whole map (live QA RSA-4). A block promoted
before these keys existed is completed from the promoted version on read, and
is `null` -- unknown, never "not capped" -- when that version is gone. The
block also lists `degraded_languages`: each language whose server timed out
or failed in this run, so its edges are tree-sitter's only and an impact or a
selection touching it falls back to the full suite (RSA-6). That was visible
only in Settings; the list and the Overview need it without a second read.

### 6.3 The frozen contract

**Phase 1 needs no change.** Registrations, index runs and promotion are
swarm-api documents; the indexer is `claude-code`; the planner gets the index
through its prompt, which is composed in swarm-api; no state, event type,
model or admission rule changes. An index run's agent is a `Task` like any
other, its events are the agent's events.

**Phase 2 needs one request (A)**, to be filed in
[contract-change-requests.md](contract-change-requests.md) when the owner
picks this design (next free number at the time of writing: 47). It is
written here, not filed, because this lane's territory is this document and
the mock-up:

* *What is true today:* `_CLI_AGENT_INPUTS` in `profiles.py` declares one
  input, `issue`, for `claude-code`, `codex` and `claude-code-review`, and
  swarm-api refuses any other input key on those profiles.
* *The requested change:* add `"repo_index": RunnerInput("boolean", means=
  "stage the tenant's current index of the task's own repository as
  work/repo-index.md and work/repo-index.json, named in the prompt")`.
* *What it would break if accepted:* nothing existing; the input is optional
  and false by default. The worker gains a staging step beside
  `stage_issue`, and `tests/unit/mcp/test_runner_inputs.py` gains the key.
* *If it is declined:* only steps whose prompt swarm-api composes (the
  planner and the compiled issue-run steps) get the index; a hand-written
  workflow step does not, and the owner's "accessed by other workflows or
  tasks working in the same repo" is met only for issue runs.

**Optional request (B), only if the owner wants it:** a `repo-indexer`
runner profile in `RUNNER_PROFILES` — the same image, a smaller resource
class, a 30-minute timeout, no `publish` — so index runs are visible as their
own profile in capacity and cost views and can be given their own profile
pool ceiling. Not needed to build anything above.

*Revised 2026-10-04:* with the AST and LSP passes, (B) changes shape and
becomes **required if the owner picks P1 or P3**. The profile is the indexer
image of §3.5, a resource class sized for the language servers (requests
equal limits, invariant 7), the budget table's timeouts, and **no agent**:
the tool pass runs as a worker-run step, as `merge` and `post-verdict` do, so
no agent in the tenant writes the graph a merge gate reads. The agent's
reading (purposes, territory, notes) stays a `claude-code` step after it.

*Revised 2026-10-05:* the image half of (B) is contract request 48,
accepted by the owner: the `indexer` profile is `claude-code` on
`agent-runtime-indexer` (same resource class, timeouts and inputs), and index
runs are submitted as it. The agent-free, worker-run shape above is still
the later change.

**Request (C), revised 2026-10-04, needed only for execution mode X1 (§4.4):**

* *What is true today:* no runner profile runs a list of test commands
  without an agent; `claude-code` and `codex` run an agent, `merge` and
  `post-verdict` run fixed forge calls.
* *The requested change:* a `test-runner` profile: an agent-free step that
  checks out the head sha and runs the commands of an impact plan that
  swarm-api composed from the repository's own index (never from a caller,
  invariant 10), writing a result artifact; and a checks-posting step, or a
  mode of `post-verdict`, that reads that result and posts
  `swarmcloud/selected-tests` with the tenant's checks App
  (`swarm-tenant-<tenant>-git-checks`, sole accessor, as `-git-merge` is).
* *What it would break if accepted:* nothing existing; two new profiles.
* *If it is declined:* only X2 (the repository's own CI via
  `workflow_dispatch`) is available, so a repository without GitHub Actions
  cannot have a selected-tests gate.

**Request (D), revised 2026-10-04, extending request (A):** a
`"test_plan": RunnerInput("boolean", ...)` on `claude-code` and `codex` that
stages the impact plan for the step's own diff as `work/test-plan.json`
beside `work/repo-index.json`, so an implement or fix step runs exactly the
tests the gate will, before it finishes. If declined, the step reads the plan
through the `swarm_repo_tests` MCP tool (lane RI5) instead, which works but
costs a tool call.

The git-token registry's own request is (E), in
[git-tokens.md](git-tokens.md) §8. None of (B)-(E) is filed by this lane;
each goes to [contract-change-requests.md](contract-change-requests.md) when
the owner picks.

---

## 7. Build plan

Each lane is one territory, so no two lanes edit the same file (CLAUDE.md:
territory, not subject, splits work). Lanes in one phase run side by side;
a phase starts when the one before it has merged. The per-language LSP
adapters RI10a-RI10d need RI10's driver, so they sit in phase 4 rather than
beside it in phase 3. One ordering inside a phase is kept from RI0's plan:
RI2 follows RI1 within phase 1, because index runs are scoped to a
registration.

| lane | phase | builds | territory | needs |
|---|---|---|---|---|
| RI1 | 1 | registrations: the `repositories` module, `POST/GET/PATCH/DELETE /v1/repositories`, the registration forge read, tenant scoping, unit tests | new `repositories.py` and `routes/repositories.py` in `apps/swarm-api/swarm_api/`, the router line in `main.py`, tests | — |
| RI2 | 1 | index runs and promotion: `RepoIndexSpec`, the indexer prompt, `index:run`, promotion with the sha-order rule and digest, `repo_index_runs`, the markdown renderer, `GET .../index`, `tests:select` | new `repoindex.py` in `apps/swarm-api/swarm_api/`, the index routes in `routes/repositories.py`, tests | RI1 |
| RI3 | 1 | *(revised 2026-10-04)* the mechanical extractor, now a **tree-sitter** pass: one parse per file for Python, TypeScript/TSX, JavaScript, Go and HCL; `symbols` with line ranges, routes, `import` and candidate `ast` edges, naming edges, co-change, hot-spots, the `languages` table; and its tests | `images/agent-runtime-indexer/` (moved out of `images/agent-runtime-base/` by the indexer-image split), `tests/unit/worker/` | — |
| RI4 | 2 | triggers: `POST /v1/admin/repositories/poll`, ETag polling, interval check, in-flight coalescing; the per-tenant `repo_index_poll` Cloud Scheduler job (description says `managed-by=swarm-terraform`) and its OIDC grant | the poll in `repoindex.py`, `terraform/modules/scheduler/` | RI2 |
| RI5 | 2 | consumption: the planner's REPO INDEX section and `index_sha` on the run, `tests:select` slices in compiled step prompts, the `swarm_repo_tests` MCP tool | `apps/swarm-api/swarm_api/issueruns.py`, `plugin/` | RI2 |
| RI6 | 2 | the console section from the owner's pick in the mock-ups: Repositories list, Register form, repository detail, the "context used" chip on a run and in an agent's Details | `apps/swarm-ui/` | RI1, RI2 |
| RI7 | 3 | `input.repo_index` staging in the worker, after request A is accepted and applied | `apps/agent-worker/agent_worker/`, the frozen-contract edit by the owner | request A |
| RI8 | 3 | optional: the GitHub push webhook with per-registration HMAC secret | `apps/swarm-api/`, `terraform/modules/secret_manager/` | RI4, owner's go-ahead |
| RI9 | 2 | *(revised)* **graph storage**: the shard writer (content-addressed blobs, manifest, caller and callee shards), promotion recording `graph_manifest` and `graph_digest`, the blob sweep, measured sizes against §2.5's estimates | the shard writer beside RI3's tool, new `repograph.py` in `apps/swarm-api/swarm_api/` | RI2, RI3 |
| RI10 | 3 | *(revised)* the headless LSP driver: start a server over stdio, budget and per-request timeouts, memory stop, `definition` / call hierarchy / `references`, the `failing` / `timed_out` / `unsupported` fallback; the four servers installed in the indexer image (one lane, because they share its Dockerfile) | the indexer image, a new `lsp/` package beside RI3's tool | RI9 |
| RI10a | 4 | *(revised)* Python through **pyright**: its adapter, decorator routes resolved, pytest test discovery, tests on a fixture repository | `lsp/python.py` and its tests | RI10 |
| RI10b | 4 | *(revised)* TypeScript and JavaScript through **tsserver** (`typescript-language-server`): adapter, Express/Next routes, vitest/jest discovery | `lsp/typescript.py` and its tests | RI10 |
| RI10c | 4 | *(revised)* Go through **gopls**: adapter, `HandleFunc` routes, `TestXxx` discovery, no module download | `lsp/go.py` and its tests | RI10 |
| RI10d | 4 | *(revised)* HCL through **terraform-ls**: adapter, `references` in place of call hierarchy, `terraform test` discovery | `lsp/terraform.py` and its tests | RI10 |
| RI11 | 3 | *(revised)* the **impact** query: diff from the forge, changed symbols, bounded transitive callers, covering tests, `fallback_triggers`, `impact_plans`, `POST .../impact`, the graph, symbols and languages routes | new `impact.py` and the routes in `routes/repositories.py` | RI9 |
| RI12 | 4 | *(revised)* the **`swarmcloud/selected-tests`** check and merge-step integration: the X2 dispatch and its example workflow (whose last step posts `swarmcloud/selected-tests` on the input head sha through the Checks API with `checks: write`, because the dispatched run's own check runs land on the default branch commit), the check summary, the P1 scheduled full suite and its issue, the P3 fallback; a merge-step test that a required `swarmcloud/selected-tests` pinned to an App is read like any required check | `impact.py`'s check composer, `apps/agent-worker/agent_worker/merge.py` tests (after M1a merges) | RI11, the owner's policy pick |
| RI12b | 4 | *(revised)* X1: the `test-runner` and checks-posting steps | `apps/agent-worker/`, the frozen-contract edit by the owner | request C |
| RI13 | 4 | *(revised)* the **graph explorer** UI from the owner's pick (module graph, symbol call graph, test map), the impact view and the PR card's gate row | `apps/swarm-ui/` | RI11, RI6 |
| RI14 | 4 | *(revised)* the carved `graph/` prefix (worker write grant excludes it, the indexer profile's account writes it) and the per-tenant `-git-checks` secret with its sole accessor | `terraform/modules/tenancy/`, `terraform/modules/secret_manager/` | request B, before P1 or P3 is enabled |

*Revised 2026-10-04:* the **git token** registry, its permission probe and its
pages are lanes GT1-GT5 in [git-tokens.md](git-tokens.md) §9. GT1 and RI1
both add swarm-api modules but no shared file, so they may run side by side;
GT3 and RI13 both edit `apps/swarm-ui/` and are therefore one lane or
sequential, never parallel.

Every lane ships with the mutation rule CLAUDE.md states: tests pushed first
and red in CI, then the change. RI2 and RI8 are where a review belongs
(credentials, tenant isolation): RI2 because promotion decides what every
later consumer trusts, RI8 because it is the only unauthenticated route.

**Not decided here, for the owner:** which mock-up variants to build (the
page's recommendation is a recommendation); whether `allowed_profiles`
should ever gate submission (§1); whether request B is wanted; and whether
the webhook is wanted at all once polling is live. *Revised 2026-10-04,
added:* the merge policy, P1, P2 or P3 (§4.4), picked by picking a gate
screen; X1 or X2 per repository (§4.4); one indexer image or one per
language (§3.5); whether dependencies are ever installed for the language
servers (§3.5); and every git-token choice listed in
[git-tokens.md](git-tokens.md) §9.
