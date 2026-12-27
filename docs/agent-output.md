# What an agent took in and produced: the read path behind the Artifacts tab

The agent drawer has three panes: Details, Attempts and Artifacts. The
Artifacts pane shows an agent's inputs, its outputs and its logs, and updates
every 5 seconds while the agent runs (owner decisions of 2026-09-25).
This document covers the backend half: what the worker writes, what the API
serves, and the reasons for both, including where an agent is told to put its
deliverables and what an agent with no repository uploads from its working
folder (owner decisions of 2026-09-26). Each section records a constraint that
a later change could silently break.

## Every byte goes through the API, never through a signed URL

The owner decided this. A signed GCS URL would skip the two checks that every
served byte must pass:

* **The tenant boundary (invariant 9).** Each route resolves the agent through
  `tenant_scope` and then `Store.get_task`. Another tenant's agent gets the same
  404 as an agent that does not exist. Object keys are rebuilt from the task
  document's own tenant and id. They are never taken from the request or from
  the stored `uri`, which is compared and not followed.
* **Read-time redaction.** The worker scrubs only the registered literal
  values of credentials the platform resolved itself. It matches no patterns,
  and it does nothing at all when no secret was registered (every `mock`
  run). So text is redacted again on the way out, whatever happened when it
  was written (`swarm_api.redaction`).

`GET /v1/tasks/{id}/artifacts/raw` is the one route that serves bytes rather
than JSON. Its output depends on what the bytes are:

| what the bytes are | served as | redacted |
|---|---|---|
| an image, where the name is `.png/.jpg/.jpeg/.gif/.webp` AND the magic bytes agree | the image type, byte for byte | no (the owner's decision); `X-Swarm-Redaction: not-applied` says so |
| text (no NUL in the first 4096 bytes) | `text/plain; charset=utf-8`, **whatever the name says** | yes, window by window; `X-Swarm-Redaction: applied` |
| anything else | `application/octet-stream`, always as an attachment | no, and the response says so |

Text is always served as text/plain. An `.html` or `.svg` file written by an
agent is shown as source and never rendered in the API's origin. SVG is
therefore on the text list and not the image list, because it is XML that can
carry script. The `nosniff`, `CSP: default-src 'none'; sandbox` and
`no-store` headers are a second line of defence in case anything does render.

**Errors come before the first byte**, as the usual JSON envelope:

* 404: the manifest does not list the name.
* 410 `artifact_gone`: the manifest lists the name but the object is gone.
  Bucket retention (`artifact_retention_days`: dev 14, default 90, prod 180)
  reclaimed it, or the upload never completed.
* 503: the store could not be read.
* 422: `disposition` is something other than `inline` or `attachment`.

After the first byte the status cannot change. A later failure ends the
chunked body without its final chunk, and `X-Artifact-Bytes` lets a client
see that the body came up short. There is no `Content-Length`, for the reason
in `CheckpointContent.download`: Cloud Run refuses an unchunked HTTP/1
response over 32 MiB.

Text is redacted in windows. Each window is cut at its last newline, and the
remainder is carried into the next window, so every line is redacted whole.
The concatenated windows equal the redaction of the whole object. A line is
carried whole up to 4 MiB; only a longer one is cut at whitespace, and a run
with no whitespace longer than 4 MiB is cut at that length, where a credential
could be split. The paged routes withhold such a run instead, but a download
cannot withhold part of a file without corrupting it.

**A window boundary never falls inside a secret that holds whitespace**
(security pass SEC-REDACT-A). The download used to cut at the last
whitespace, as the paged routes still must when a line is longer than the page
asked for, and whitespace is not a boundary everywhere: a learned literal
holding a newline, cut at that newline, served both halves, neither of which
was the literal; and a line longer than one window, cut after the `=` and
space that follow a `password` name, served the value at the head of the next
window with no name before it (a quoted value holding a space, under an
`api_key` member, the same). Every cut, on
the download and on the paged routes (`/logs`, `/artifacts/content`, a
checkpoint's files), now asks one rule, `redaction.straddled`, whether it
crosses such a span, and is moved back before one; a page whose `offset` a
caller chose inside one starts after it, found through the look-back the page
already reads. A span that may run past the bytes read counts as crossing:
text is held for the next window rather than served in halves. A paged window
that holds nothing but such a span is withheld with a `detail`, as a token
longer than the window is.

**A JSON line the masker does not decode still has its credentials masked
whole**. A line over `JSON_LINE_MAX_CHARS`, one with a duplicate key,
one a window cut, or one with text before its JSON, is masked by the text
rules, whose key/value rule takes a value up to its first space. Such text
now has every credential-named member's string, list or object masked whole,
at the escape depth its key is written at, as the structural walk masks it.
And a learned literal is looked for as JSON writes it inside a string, once and
twice escaped (`\"`, `\\`, `\u00e9` and raw UTF-8), not only as written: in
text nothing decoded, a literal holding a quote, a backslash or a non-ASCII
character was never found.

**Text that is not UTF-8 downloads as itself** (the HEARTBEAT CPU-reporting change review). A window is
decoded with `surrogateescape` and encoded back the same way, so a byte that
is not UTF-8 passes through exactly as stored and only a credential-shaped run
changes. It used to be decoded with `errors="replace"`, so a Latin-1 CSV came
down with every such byte turned into U+FFFD, and nothing said so. A JSON
string cannot carry such a byte, so the paged routes (`/artifacts/content`,
`/logs`, and the checkpoint member read
`/v1/tasks/{id}/checkpoints/{n}/files/{path}`) still show it as U+FFFD, but
they now count it: `invalid_utf8_bytes` on every window read, with a sentence
in `detail` when it is not 0, and null when nothing was read. The checkpoint
member read decoded with `errors="replace"` and counted nothing until the checkpoint-member-UTF-8-count fix;
it now cuts, looks back and decodes each window with the same `inspect`
helpers as the other two, imported rather than copied, because a second copy
of the window logic is how this route fell behind them in the first place.

## Private keys are masked as blocks, not lines

The house filter's private-key rule masks the rest of the BEGIN marker's line,
because `sed` works one line at a time. On a raw NDJSON line that is the whole
key: JSON writes the key's newlines as the two characters `\n`, so the key is
one line. Once the line is **decoded**, the newlines are real, and the same
rule masked the BEGIN line and served the base64 body in clear. `/transcript`
and `/answer`, which redact after `json.loads`, were therefore weaker than
`/logs` over the same bytes (the HEARTBEAT CPU-reporting change review). A key printed as plain text
(`cat id_rsa`) had the same hole on every route.

`swarm_api.redaction.mask_private_keys` masks a key as a block. It runs before
every other rule, so no other rule masks pieces of a key's body first:

* **BEGIN … END**, within 64 KiB: from the marker through the END line.
* **BEGIN with no END.** In a string decoded out of JSON (`redact(decoded=True)`),
  the key is masked to the end of the string, which is what the line rule masked
  of the raw line that held it. In text, the rest of the BEGIN line is masked,
  then every following line shaped like a key body, stopping at the first line
  that is not.
* **END with no BEGIN**, for text that starts inside a key: the key material
  above the marker is masked.
* **A page that begins inside a key.** A page in the middle of a long key holds
  neither marker. The paged routes therefore read up to 64 KiB before a page's
  start. When that look-back finds a BEGIN with no END after it
  (`open_key_start`), the page starts on a whole line and its leading body
  lines are masked (`redact(inside_key=True)`). The download route carries an
  open key whole into its next window instead, so the key is masked in one
  piece.
* **A key split over JSON strings, in any container**. A document can
  hold a key as an object's values, a list of objects, nested lists, or an
  object's *keys* (a PEM pasted into a `.properties` file stores each body
  line as a key with an empty value). With the END within 64 KiB, the strings
  from BEGIN through END are masked, whatever containers they sit in. With
  **no END in reach** -- the key was truncated, or its END lies beyond the page
  the reader chose -- there is no marker to mask *to*, so the key is followed
  in document order instead: every string value and object key shaped like
  key body (base64 or an RFC 1421 header, at least `KEY_BODY_MIN_CHARS`
  characters or ending in `=` padding) is masked; blank strings are kept and
  do not end it; it stops at an END string, at the first string *value* that
  is not body-shaped, or after 64 KiB. That is the text path's no-END rule
  (stop at the first line that is not key body) restated for JSON. Before
  the JSON-masker container-coverage fix only a flat list of strings was followed, so the object, nested-list,
  list-of-objects and object-key layouts served every body line in clear.

  **Why a length floor.** After a truncated key the next string is as likely
  an ordinary word as a body line, and short words (`"kept"`, `"done"`, `"ok"`)
  are all valid base64. Without the floor the run would swallow them, and a
  reader would lose text that was never a secret. A key's full body lines are
  64 characters (76 in some tools), so a floor of 16 keeps every short word in
  clear and masks every full line. `"after the key"` holds spaces, is not
  base64 at all, and ends the run in clear.

  **The residual, stated plainly:** a key's *last* body line can be any length
  from 1 to 63, and a final unpadded body line shorter than the floor is
  served. That is at most 11 bytes of the key's trailing DER (its last
  integer, not its modulus). A short line ending in `=` is masked.

  Paged reads start the run from the 64 KiB look-back, or from `inside_key`
  when the look-back found an open key, so a page wholly inside a key -- the
  middle page of a three-page key, holding neither marker -- masks its body
  lines and reports the lines it withheld as its redaction count, once for
  the key, never a count over text it served in clear. The page holding the
  END stays masked the same way. Both `/artifacts/content` and the raw
  download follow this rule.

**A key split over a JSON document's containers** is masked from the string
holding its BEGIN through the one holding its END, within 64 KiB of string
content, whatever containers either sits in, on every route. The
artifact path has done this since the artifact-path cross-container masking change. `JsonMasker`, which `/logs` and
`/input` mask a decoded document with, followed a key only through a flat
list, so `{"secret": [BEGIN], "x": <body>, "z": END}`, with the BEGIN inside a
value masked whole under a credential's name, served the body. It now applies
the artifact path's rule to the decoded document (`_split_key_lines`). It works
by value, not position: a string between a BEGIN and its END is masked
wherever else it appears in that document too. That over-masks, and it was
chosen over a positional walk, because a route that draws one block of a
document (the prompt on `/input`) cannot share a position with the rest.

Lines that a tool numbered (`cat -n`, or an agent's file-read tool) still count
as key lines. Every scan is linear, not one backtracking pattern: a lazy
BEGIN-to-END regex is quadratic on text with many BEGIN markers and no END,
and agent output can take that shape.

## Where an agent's deliverables go, and an agent with no repository

The post-deploy QA of the deliverables-location change found a hole the Artifacts tab could not show
around. `task_0e5b1f8b7bc1448fafdf`, a claude-code agent with no repository,
wrote `answer.md` and `primes.txt` in its working folder. Only
`$SWARM_ARTIFACTS_DIR` was ever uploaded, so the agent SUCCEEDED and its
Outputs held the runner's logs and nothing the agent made. No prompt had told
it where a deliverable goes unless a later workflow step expected one.

The owner decided three things on 2026-09-26 (recorded on the deliverables-location change):

1. **Every claude-code and codex prompt ends with one line** naming the
   directory:

   ```
   Files written to /workspace/<attempt>/artifacts ($SWARM_ARTIFACTS_DIR) are uploaded and shown in Artifacts.
   ```

   **It is information, in the owner's words, not an order.** The first build
   said "Write deliverables to ...", from a paraphrase of the decision. That
   order reached every repository agent too, and decision 3 says a repository
   agent's deliverable is its diff or pull request: an agent asked to write
   `docs/design.md`, and told last thing to write deliverables to the
   artifacts folder, can put the document there and leave the pull request
   empty (the working-folder-outputs PR review). A test holds a repository agent's prompt to this one
   line and no order.

   It is built once, by `expected_outputs.deliverables_line`, and appended by
   `with_instructions`, which `cliagent.run_cli_agent` calls for both runners.
   When later steps expect files, their list follows the line and says "write
   each one there" -- the one order the text gives, because a dependant cannot
   run without those files -- so the directory is named once. The path
   is absolute beside the variable's name, because an agent has already
   reported the variable as unset and written nothing. A prompt is no longer
   passed through byte for byte when nothing is expected; that was the old
   rule, and the tests that held it now hold the line instead. The line must
   never carry a word the rate-limit or credential heuristics look for: a CLI
   that echoes its prompt would turn it into evidence.
2. **An agent with no repository also uploads what its agent CREATED in its
   working folder**, when the attempt ends (`agent_worker.standalone_outputs`).
3. **A repository agent is unchanged.** Its diff or pull request is the
   deliverable, plus the artifacts folder. `result_summary.workdir_outputs` is
   absent on such an agent, and nothing is named `workdir/`.

What decision 2 does, and the reason for each rule:

* **Which agents.** No repository URL (read from the same two places the clone
  reads it), and a runner whose child is a provider's coding-agent CLI:
  claude-code and codex, the runners the line reaches
  (`runners.streams.cli_agent_spec`). Not `mock`, which writes `progress/`
  and `mock_state.json` into its working folder on every smoke test. Not
  `generic`, which its own module calls "the platform's escape valve for work
  that is not an agent". Not `browser`, which writes its outputs into the
  artifacts folder itself.
* **Created, not existing.** The worker lists `work/` once per attempt, just
  before the first runner starts, and uploads what is there at the end and
  was not there then. An in-place restart does not take a second list, so a
  first run's files are not "existing" to the second. A staged input
  (`input_from`) and the control files (`input.json`, `result.json`,
  `quota.json`, `credential.json`) were there first, and a file the agent only
  edited was not created by it.
* **A resumed attempt.** A checkpoint restores `work/`, so an earlier
  attempt's files are on disk before this runner starts. They still count as
  created, unless they are a staged input: the platform puts nothing else in a
  standalone agent's `work/`. The manifest a reader sees is the final
  attempt's, and without this an agent that parked once would show only what
  its last attempt wrote.
* **Named `workdir/<path>`**, in the same manifest as every artifact
  (`result_summary.artifacts`). The Artifacts tab lists and serves them
  through the routes above, with the same tenant check and read-time
  redaction, and no route changed. The prefix keeps a file of the same name in
  `$SWARM_ARTIFACTS_DIR` in its place (if the artifacts folder holds
  `workdir/<path>` itself, that file wins and the working-folder copy is
  listed with the reason). It also keeps the workdir-outputs design's rejected option (c) rejected:
  a dependant's `input_from` and the expected-outputs check both match by
  exact name, so `scan-01.md` left in the working folder is
  `workdir/scan-01.md` and does not satisfy a later step that stages
  `scan-01.md`.
* **Caps: 50 files and 25 MiB per attempt** (the owner's numbers;
  `WorkerConfig.max_workdir_output_files` and `max_workdir_output_bytes`), and
  never past what `max_artifact_bytes` leaves. Files are taken shallowest
  first, then by path, so a top-level answer is not pushed out by a generated
  tree. A file that does not fit is **listed, never dropped silently**: in
  `result_summary.workdir_outputs.not_uploaded` as
  `{"name", "bytes", "reason": "over cap"}`, drawn in Artifacts > Outputs
  under "not uploaded from the working folder" with each file's reason, and
  in the worker's WARNING lines.
* **Every name is somewhere.** `not_uploaded` holds the first 50 entries and
  `not_uploaded_count` the whole number, because the summary is a Firestore
  document with a 1 MiB limit. The worker's log names every file it did not
  upload, 100 to a WARNING line (a line stays well under Cloud Logging's
  256 KiB entry), and the tab says how many only the log names. The first
  build logged the first 50 too, so past 50 a name was nowhere.
* **Not in `artifacts_skipped`.** Every reader of that list reads a name in it
  as a file of the artifacts folder: the tab's note on that folder's file list
  ("dropped at the size cap" until the artifacts-cap change, "skipped" since), a dependant's
  "exceeded its artifact size cap". A working-folder file
  is dropped by another cap, or for a reason that is no cap at all, so the
  first build's copy there mislabelled a file the 50-file cap dropped.
* **Listed and not uploaded, with the reason** (the working-folder-outputs PR review):
  * *A name that is not UTF-8* (`name is not valid UTF-8`). `os.walk` decodes
    such a name into a str holding lone surrogates. GCS names objects in
    UTF-8, a protobuf string field -- so a Firestore write -- cannot carry a
    lone surrogate, and the worker logs UTF-8 to stdout. One such name in the
    summary made `finish` raise, and the next attempt restored the same file
    from the checkpoint and failed the same way, until the agent had spent
    every attempt. The name is listed as the bytes it was, `caf\xe9.txt`,
    spelled the way `ls -b` and the API's checkpoint listing spell it. That
    is a display and never a key. The artifacts folder had the same hole: a
    file there with such a name is not uploaded, and is named the same way in
    `artifacts_skipped` and the log.
  * *A name too long to be an object's* (GCS allows 1,024 bytes of UTF-8 for
    the whole key, the attempt's prefix included). Listed with its name cut to
    256 characters, so 50 of them cannot take the summary near 1 MiB --
    scrubbed of any registered secret BEFORE the cut, not after, so a key
    that happens to cross that character cannot survive in the fragment kept
    (the declared-name-cap PR review).
  * *A core dump*: `core` or `core.<pid>`, at any depth. A program the agent
    built and ran crashes with the working folder as its cwd, and its core
    holds its memory, environment block included, which inherited the CLI's
    credential. Listed, so a reader learns that something crashed.
  * *A file holding a registered secret the worker could not redact*, or one
    it could not scan. See the last rule below.
* **Skipped without a listing:** every name that starts with a dot, folder or
  file. The owner named dot folders; dot files are skipped too, because the
  CLI runners set HOME to the working folder, and the CLIs write their own
  state there (`.claude.json`, `.claude/`, `.codex/`), some of it describing
  the account the agent ran as. Also `node_modules`, `__pycache__`, a folder
  whose name ends in "cache" or "caches" or that holds `CACHEDIR.TAG` (the
  Cache Directory Tagging convention), and a virtual environment: `.venv`, or
  any folder holding `pyvenv.cfg`.
* **Symlinks are never followed.** The scan does not descend into a linked
  folder or read a linked file, and it counts them
  (`workdir_outputs.symlinks_skipped`). The read then opens each path
  component with `O_NOFOLLOW`, relative to the folder above it, and the file
  itself with `O_NONBLOCK`. A path swapped for a link after the scan (an
  orphaned agent process can still be running), or a FIFO swapped in for a
  file, is refused rather than followed or waited on. A working folder that
  was itself replaced by a link is not walked at all.
* **Redacted before upload as well as at read time.** Each file is copied into
  the worker's own scratch folder (`private/`, which is in no child's
  environment), scrubbed of registered secrets exactly as an artifact is, and
  uploaded from there. The agent's file is left as it was.
* **A file the rewrite cannot clean stays in the pod.** For
  `$SWARM_ARTIFACTS_DIR` the trade is to upload a binary file as-is, even when
  its raw bytes hold a registered value, and report it in
  `redaction_skipped`: the agent chose to deliver that file, and corrupting it
  to take a key out is worse. The working-folder upload is a net under files
  nobody chose to deliver, so that trade does not carry over. A file whose raw
  bytes hold a registered value after the rewrite declined it (`holds a
  registered secret that could not be redacted`), or that could not be
  scanned at all, is not uploaded, and is listed with the reason. A binary
  file with no registered value in it -- a PNG the agent drew -- is uploaded
  as before. Binary files are served raw with `X-Swarm-Redaction:
  not-applied`, so read-time redaction would not have covered this one.

What this does not do: it does not tell the agent about the net. The line says
what happens to a file written to `$SWARM_ARTIFACTS_DIR`. A file caught in the
working folder is a net under the agent that wrote somewhere else, not a
second place to write.

## An agent with a repository: the worker publishes, the agent titles it

The observer's report of 2026-10-08 read 32 pull requests and their agents'
answers. 31 answers said no pull request existed because the agent had no
GitHub credentials, which was true of the agent and false of the step: the
worker pushes the committed branch and opens the pull request after the agent
exits. And 17 of the 32 pull requests were titled with their issue's title,
because the worker never asked an issue step for `pr-title.txt` and titled the
pull request from the issue without saying so. The owner decided two things.

**Proposal A: one fixed paragraph ends every prompt with a repository.** A
claude-code or codex agent whose agent starts in a checkout gets, after the
deliverables line, the questions sentence and the time-limit line (below):

```
You do not push or open a pull request; the worker publishes your committed branch. Commit your work. Write the pull request's title (one line) to $SWARM_ARTIFACTS_DIR/pr-title.txt and its body to $SWARM_ARTIFACTS_DIR/pr-body.md. Do not say in your answer that no pull request exists because you lack GitHub credentials: the worker opens it after you finish. If the work is already done and nothing needs changing, commit nothing and write $SWARM_ARTIFACTS_DIR/verification.md saying what you checked and what showed it is done; that ends the step as no change instead of a failure. Keep your commits on the branch you were cloned onto: to build on another branch, fetch it and merge it in (git merge FETCH_HEAD); never git checkout -B, git switch or git reset onto another line, because commits that do not descend from the commit you started on are discarded.
```

It is `cliagent.PUBLISH_PARAGRAPH`, appended once in `run_cli_agent` for both
CLIs, and fixed text, so a test holds it and it carries none of the rate-limit
or credential markers a CLI that echoes its prompt would trip. An agent with no
repository does not get it, and neither does a resumed session, which already
holds it. In a claude-code prompt the context-ceiling note (below) sits
between the questions sentence and the time-limit line. It goes to every step with a repository, a review included: the
worker's strategy, not the agent, decides whether anything is pushed.
A step that publishes onto an existing pull request's branch
(`SWARM_PUBLISH_ONTO_PR=1`, set by the worker from the signed
`publish_to_pr`) is told right after it, in `cliagent.ONTO_PR_WORKFLOW_PARAGRAPH`,
to leave .github/workflows and .github/actions exactly as they are at the
commit it started on (issue 472; see the pre-publish gate's
`onto-pr-workflow-files` check below).

**The no-change sentence** names the file the worker reads as
"nothing to change, and here is why": an agent that finds its work already
done and writes only `pr-body.md` fails `published_nothing` and cancels its
dependants, as build-170 did. See "Or the agent says why: `verification.md`
(Proposal J)" under
[An empty diff can succeed](workflows.md#an-empty-diff-can-succeed-allow_empty_diff).
A CI-fix round (`scripts/ci-fix.sh`) is told the same file for "no change on
this branch can fix it"; that ends the fix step `no_change`, and the pull
request it was fixing stays red, so nothing merges it.

**The last sentence is the descent rule.** The worker discards a moved
HEAD that does not descend from the commit the step was cloned at
(`Worker._head_moved`), and the paragraph used to say only that the worker
publishes the committed branch: an agent ran `git checkout -B fix-516
FETCH_HEAD`, committed there for 85 turns, and every commit was dropped (and
task_7e644638 ran `git reset --hard` on 2026-10-26). The discard is right -- a
branch that does not descend from the step's start is not this step's work --
so the prompt states the rule instead: merge another branch in, never move
onto it.

**The step's wall clock comes just before the paragraph.** On
2026-10-23 three claude-code agents started their tenant's whole pytest suite
in the background, polled it with ~600 s `sleep` calls, and were killed
mid-sleep at their 7200 s limit (exit 137); one had given its suite a
`timeout 7000`, longer than its own step. Nothing had told them the limit:
`run_cli_agent` resolved it only after building the prompt, at the deadline
the runner terminates the CLI without a word, and the finish pass only follows
a CLI that ended by itself. So every fresh claude-code and codex prompt
carries one line from `cliagent.time_limit_line`, naming the limit in whole
minutes and the UTC time it ends, and saying to commit and write the pull
request's title and body well before then and not to run the whole suite in
the background polled with sleep. It sits just before the paragraph above,
which still ends the prompt, and is the last paragraph of a prompt with no
repository.

A run on a pool account, whose stream the runner reads as it is written, is
also stopped at its first turn boundary once less than `wrap_up_margin` is
left (ten minutes, or a quarter of a short limit), and resumed once with
`WRAP_UP_PROMPT` followed by a limit line naming what is left. That pass is
never armed again, and a run that reaches no turn boundary, or is not watched,
is killed at the hard deadline exactly as before. A resumed session (an
account move, a credential reload) and the finish pass are not given a limit
line yet: the session still holds the end time it was first told.

**Proposal B: an issue step is asked for its title, and a missing one is
visible.** `pr-title.txt` is now an expected output of every step that opens a
pull request (`_title_requested`: `direct-pr`, the `integrate` integrator, a
`single-pr` author, with a repository), with or without an `issue` input. So
the runner names it in the prompt and, when the agent ends without it, resumes
the session for **one** follow-up turn that asks for that file alone
(`cliagent.TITLE_REPAIR_MAX_TURNS`; a turn that also has other repairs to ask
for is the ordinary repair turn). Then:

| still no usable `pr-title.txt` | the step names an issue | it does not |
|---|---|---|
| what happens | the pull request is titled `[title missing] <issue title> (part of #N)` | the attempt fails retryably, as before (`_title_owed`) |

The prefix is the point: a fallback title is the worker's, and a reviewer has
to be able to tell it from one the agent chose. A title a later step declared
it will stage is never excused, issue or not: that step needs the file.

**A publishing step that committed nothing is told how to end.** The
worker reads "no change plus a non-blank `verification.md`" as SUCCEEDED
`no_change` (Proposal J), but a step that committed nothing and wrote no
verification failed `published_nothing` with no warning. Measured on
wf_3bfea5e9: the render step's brief asked for frames only; it wrote 8 frames,
`pr-title.txt` and a handoff saying "no commits (none asked)", took 0 repair
turns and failed. The publish paragraph's no-change sentence now also covers
a brief that asks for no change to the repository, and `run_cli_agent`
records the checkout's HEAD before the agent starts: when the turn ends with
HEAD unchanged, a clean tree and no non-blank verification, the session is
resumed once (`cliagent.NO_CHANGE_REPAIR_MAX_TURNS`), saying the step opens a
pull request, to commit the work or write `verification.md` saying what it
delivered and checked. One turn, because the agent either has work to commit
or a sentence to write and a second ask would not change which; it shares the
ordinary repair turn when other checks fail too. It is skipped for a step the
worker marks `SWARM_STEP_PUBLISHES=0`, for an agent with no checkout or no HEAD,
and for a step that committed or left uncommitted changes (the harvest commits
those). `SWARM_STEP_PUBLISHES` is still `1` for a contributor, amender or
carrier step, for which no change is not a failure: there the turn is one
cheap turn whose `verification.md` also makes the worker record `no_change`.

## A merge from a partial clone publishes (issue 367)

**Why it failed.** On 2026-11-24 the fix step of an `integrate` workflow
finished its agent and then failed at publish: "could not fetch the agent's
work into the worker's clean repository ... could not fetch <sha> from
promisor remote ... git-pack-objects died". The agent had fetched the other
contributors' branches with `--filter=blob:none` and merged them. That made
its clone a **partial clone** (`remote.origin.promisor=true`) whose history
reaches blobs it never downloaded. The worker publishes from a clean
repository it builds itself, fetching the agent's commits in with every
object checked, and the upload side of that fetch runs in the agent's clone
with **lazy fetching off**: a lazy fetch would run the transport, ssh command
or credential helper the agent's config names, as the worker. So
`pack-objects` died on the first missing blob, and nothing was published.

**What the worker does now** (`gitops._complete_publish_fetch`). Only when
that first fetch has already failed -- a publish that works today is
unchanged, and makes neither of the extra fetches below:

1. it reads the clone's commit graph, commits only (`--filter=tree:0`: no
   blob is read), through the same hardened upload-pack, into a scratch
   repository of its own, and lists the heads the agent merged (every
   parent of every merge, on either side; with no merge, every parent in
   walk order, for a branch the agent rebased onto). That scratch fetch's own lazy fetch is shut off too:
   git 2.39.5 was measured starting a plain `git-upload-pack` in the clone
   mid-fetch without it;
2. it fetches each merged head **from origin** into the clean repository at
   depth 1, with its own credential and time bound (the same fetch it already
   makes for shallow cut-offs, archived issue 2901);
3. a head that landed as itself is origin's commit, so the walk may stop
   there: it joins the upload side's boundary and is sent as a `have`;
4. the fetch is retried once with no thin pack (`pack.window=0`), because a
   thin pack reads the `have`s' objects as delta bases, which the clone may
   lack too.

The boundary only grows by commits origin served to the worker's own fetch,
so everything under it is already on the forge, and every commit the agent
wrote above it is still fetched, checked and scanned. A head origin does not
serve adds nothing and the retry is not made.

**What the failure says when that is not enough.** If the retried fetch
still fails, or no merged head could be completed, and git named the object
it could not read ("could not fetch <sha> from promisor remote"), the
publish raises `gitops.PublishFetchIncomplete`. Its message keeps the fixed
text first, verbatim, then names the object and one of **origin has it**,
**origin does not have it** or **origin was not asked**: the worker asks
the forge once, with its own credential, in a fresh probe repository
(`gitops.forge_holds_object`). A failure that names no object is the plain
error, as before.

**The step is retried, not failed** (`publish_retry.PublishRetryMixin`).
Such a failure ended the step `publish_failed`, the workflow FAILED, and the
work lived only in `swarm-work.patch`. Now the attempt ends retryably
(cause `publish_fetch_incomplete`, end cause `outputs_missing` once
attempts are spent), the task goes back to READY so its dependants keep
waiting, and the patch and final checkpoint are kept. The retry publishes the
kept work without running the agent when origin has, or was not asked about,
the object and the restored clone is still at the head and base that failed
-- the same check a push outage's retry makes. When origin does not have the
object, the same publish would fail again, so the agent runs. The owner's
open question -- park for a person instead -- was answered with the
recommended option: retry with the work kept.

## Sessions and resumes: the context ceiling

Nothing used to end a session as its context grew. In the week [the owner] measured
(2026-10-20 to 10-27) the longest lanes ran 300-640 turns at a 250-390k mean
context, the spend in the 60-150 and 150+ turn buckets was most of the week's
total, and one account-swap resume (task_98d001a3) started at 452,706 tokens
and wrote 1.33M tokens to cache in 8 turns. Every turn re-reads the whole
context, so a long session costs roughly the square of its length, and
`--resume` carries all of it over. [the owner] decided on 2026-10-27:
**200k tokens of context or 150 tool calls, whichever comes first.**

* **The watch.** The claude-code runner reads its CLI's stream as it is
  written (`runners/ceiling.py`, `CeilingWatcher`). A turn's context is its
  top-level assistant message's `input_tokens + cache_read_input_tokens`; the
  session's tool calls are its top-level `tool_use` blocks. A subagent's
  messages are its own context and are not counted. When a turn passes
  200,000 tokens, or the session passes 150 tool calls, the CLI is stopped at
  the next turn boundary, when that turn's tool results are in, and never
  mid-tool-call. `CONTEXT_CEILING_TOKENS` and `TOOL_CALL_CEILING` are the
  values. A profile (`PROFILE_LIMITS`) or a step
  (`input.context_ceiling = {"type": "limits", "tokens", "tool_calls"}`,
  declared on the claude-code runner's profiles by contract request 158,
  accepted 2026-11-24) may lower them, and nothing raises them past the hard
  caps the module states. swarm-api stamps a per-role default on the planner,
  review, re-review, fix, CI-fix and conflict-fix steps it compiles
  (`swarm_api/stepceiling.py`, `ROLE_CEILINGS`, each value's reason beside
  it); a build step keeps the owner's ceilings, and a caller's own value wins.
* **A fresh session, never `--resume`.** On a stop the runner commits the
  tree as work in progress (`git add --all`, the same as the publish), then
  starts a new CLI session whose prompt begins with a handoff: why the last
  session stopped, the branch's `git diff --stat` against the step's base,
  the recent commits, the agent's own note if it wrote one
  (`$SWARM_ARTIFACTS_DIR/handoff.md`, which every claude-code prompt says it
  may keep), and then the prompt the first session got, less its
  time-limit line: a handoff with nothing else to ask ends with a
  limit line naming what is left of the step instead. The step
  continues inside its own timeout. An attempt starts at most
  `MAX_FRESH_SESSIONS` (4) fresh sessions. After that the ceiling stops
  nothing, and the last session runs to its end, so a lane stuck in a loop
  cannot restart forever. A stop with less than a minute of the step left
  starts nothing, and the result stands.
* **The notes files are inlined, not only named (archived issue 2897).** The handoff names
  the notes files the agent kept in `$SWARM_ARTIFACTS_DIR` (text files, one
  directory deep, `handoff.md` aside) and, after the note, inlines their
  contents under "Its notes and findings, as it last wrote them". A session
  that is only told a file exists may not open it and rebuild its findings
  instead, which is what archived issue 2897 reported. The newest-modified files go first.
  Each file is cut at `NOTES_INLINE_FILE_MAX_BYTES` (8 KiB) and all of them at
  `NOTES_INLINE_TOTAL_MAX_BYTES` (32 KiB), so the fresh session starts far
  below the ceiling it was started to escape. A cut file ends in a visible
  marker. A file past the budget is still named, as not inlined. Only the
  attempt's own files are read: no symlinked file or directory is followed.
  The run's secrets are scrubbed before the cut, so a secret at the cut is
  replaced whole. The ceiling record's `notes_inlined` lists, per handoff,
  each file inlined by name, bytes and whether it was cut, never its content,
  so a deployed handoff can be checked from the result summary. Inlining is
  on by default; `SWARM_CEILING_NOTES_INLINE=0` (or `false`, `no`, `off`)
  turns it off, which is the rollback. The minimal handoff after a refused
  first call never carries them.
* **No session tail by default ([the owner], 2026-11-06).** The handoff also lists
  the notes files and the last todo list. It does **not** carry the previous
  session's own last messages unless `SWARM_CEILING_SESSION_TAIL=1`. That
  text is the previous session's own assistant output fed back in as user
  input, and the provider's safeguards refused the fresh session's first call
  on it (`model_refusal_no_fallback`, "safeguards flagged this message ...
  [reasoning_extraction]"; `task_a27c0b2241d1492492ee`). Every long agent
  failed at the handoff.
* **A refused first call is retried once.** If a fresh session started from
  a handoff ends on its first call with that refusal, the runner starts it
  once more from a minimal handoff: the first prompt, the note file and the
  todos only. It logs the retry and records it under `refusal_restarts` in the
  ceiling record. A second refusal fails the step with a reason that names
  the refusal.
* **Resumes follow the same rule.** The runner keeps the last session's
  context and tool calls in `context-ceiling.json` next to the worker's
  session channel (in `private/`). A restart that asks it to `--resume` a
  session that ended over the ceiling (an account swap, a credential reload)
  starts a fresh session from a handoff instead. So do the runner's own
  finish pass, wrap-up pass, repair turns and pre-publish gate
  turns, whose handoff ends with what that pass was going to ask.
* **An account swap hands off sooner.** A swap's `--resume` writes the
  session's whole prompt to the new account's cache at the cache-write
  price, while a handoff writes only the note. So a swap is judged against
  half the ceiling (`SWAP_HANDOFF_CONTEXT_TOKENS`, 100,000, and never more
  than a lowered ceiling) rather than the ceiling itself. Past half, the cold
  write costs more than the headroom a resume keeps, and the session would
  reach the ceiling and be handed off within that headroom anyway. A
  credential reload stays on the same account with a warm cache, so it is
  still judged against the ceiling. A swap's fresh session counts toward
  `MAX_FRESH_SESSIONS`, and once those are spent the swap resumes as before.
  The runner never resumes a session that a handoff already ended: the
  state file lists those sessions (`handed_off_sessions`), which covers a
  swap that arrives before the fresh session has reported its own id. Which
  way the swap went (`resumed` or `handed_off`) is written to `swap` in the
  ceiling record and to `swap_path` on the account channel. The worker copies
  `swap_path` to the run the swap started (`result_summary.runs[].swap_path`,
  next to `after_swap` and `reread`), so the scorecard can count each path.
* **The CLI is told the account switch is intended.** Every claude-code
  start carries `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1` (`claude_code.ACCOUNT_SWITCH_ENV`),
  because from 2.1.341 `claude -p` stops before a `--resume` under another
  account or key, and the swap and every other resume here may run on a pool
  account other than the session's first -- the platform's own rotation within
  the accounts the tenant may use; it is the variable and not
  `--allow-account-switch` because an older CLI ignores an unknown variable but
  refuses an unknown flag.
* **The record.** `result_summary.runner.output.context_ceiling` holds the
  limits, the fresh sessions started, and one entry per stop: where it
  happened (`turn_boundary` or `resume`), why (`context_tokens` or
  `tool_calls`), the turn, the context and peak context in tokens, the tool
  calls, and the work-in-progress commit. The token extract counts the stops
  from it.

A stopped session never prints the CLI's `result` event, which is where its
totals would be. So its spend is read from its stream instead
(`CeilingWatcher.start_spend`): the tokens of each message and the turns, but
no dollar figure. The fresh session's figures are added to that, never taken
as a running total that already includes it. Checkpointing is unchanged,
because the ceiling is a cost control and not a recovery path.

## Before the worker publishes: a rebase and the repository's own checks (SPEED-D1)

Measured over the last 150 merged pull requests (owner, 2026-10-14): 0.52 red
CI runs per pull request -- checkov, shellcheck, the guards, the build mirror
-- and 128 of 150 needed an update from main, because a lane's branch was cut
from the commit it started on and nothing held the agent to the checks it was
told to run. So the claude-code runner now runs a **pre-publish gate** after
the repair turns, while the session can still be continued
(`agent_worker.prepublish`, `CliAgentSpec.prepublish`):

1. **Rebase onto the current base.** When the worker names a branch in
   `SWARM_PREPUBLISH_BASE`, the runner asks the git tools for
   `git_rebase_onto` through their spool -- the container holds no forge
   token. The worker names one only for an author of its own pull request
   (`direct-pr`, or a `single-pr` author) cloned from the repository's branch:
   never under `collect` (a downstream patch applies to a pinned base), for an
   amender or a continued, built-on or carried branch (the pushed tip must
   only fast-forward), or with `carrier: branches`. A **conflict** gets the
   session back for **one** turn naming the files; a rebase still in progress
   after it is aborted and the branch publishes on its original base. Never a
   conflicted branch.
2. **The publish diffs from where the rebase landed.** The publish replays
   every commit in `<base>..HEAD` as the worker's, so with the clone base as
   `<base>` main's newer commits would be republished as the lane's and its
   lines scanned as the lane's additions. The relay records the sha it
   fetched (`GitTools.rebased_onto`), and the harvest adopts it as the publish
   base when the worker's own clean repository shows HEAD still descends from
   it (`Worker._adopt_rebase_base`).
3. **The checks, limited to what the diff touches** -- committed, uncommitted
   and untracked, since the worker commits all three:

   | the diff touches | check |
   |---|---|
   | anything, on a step that publishes onto an existing pull request (`SWARM_PUBLISH_ONTO_PR=1`), first | `onto-pr-workflow-files`: does the one commit the publish folds the step into differ from every parent under .github/workflows or .github/actions? (below) |
   | anything | `scripts/changed-guards.sh --base <base>` |
   | `terraform/**/*.tf` | `checkov --framework terraform -f <files>`; `tflint` as CI runs it, failing only on an issue in a changed file |
   | `kubernetes/` | the manifests rendered as `make security` renders them, then `checkov --framework kubernetes` |
   | `*.sh` | `shellcheck -x <files>` |
   | `*.py`, where the repository configures ruff | `ruff format --check` and `ruff check` on the files |
   | an image's `Dockerfile` or `tool-mirror.sha256` | the build mirror's manifest-vs-Dockerfile tests |
   | a file the graph's `tests` layer, a changed test or a sibling `X.test.tsx` covers (CTXQ-G) | `graph-pytest`: those Python test files `changed-guards.sh --list` did not already select, with `pytest -n auto`. When the staged graph's manifest lists `symbol_test_map` or `file_test_map` as `truncated`, the graph names only part of a module's tests, so `scripts/related-tests.sh`'s import pick is added (up to 60 files) and the check says how many it added (owner's pick); `vitest`: the JavaScript ones, with the package's own `node_modules/.bin/vitest run`, from the package |
   | a `.ts`/`.tsx` file of a package with a `tsconfig.json` | `tsc` with the package's own `typecheck` arguments |
   | any file of a package whose `package.json` declares a `test:node` script (apps/swarm-ui) | `node-tests`: `npm run test:node`, from the package. Its node:test `.mjs` files run nowhere else before publish -- the `vitest` selection drops `.mjs`/`.cjs` -- and four lanes went red in CI's ui-build on `no-company-name.test.mjs` |
   | `*.tf` anywhere | `terraform fmt -check -diff <files>` |

   A check that cannot run is `skipped` with its reason and never sent to the
   agent. Two are skipped by design today. `tflint`: agent-runtime-base
   installs it only with `INSTALL_TFLINT=1`, and no tflint release passes the
   image promote gate. `scripts/refresh-build-mirror.sh --check`: it needs
   gcloud and the mirror bucket, and the container has no cloud credential,
   so the gate runs the tests that hold the manifest equal to the Dockerfiles
   instead. `vitest` and `tsc` are skipped when the package has no
   `node_modules` (the gate does not run `npm install`), `node-tests` when
   it has none or npm is not on PATH, and `terraform-fmt` when terraform is
   not on PATH. ruff is configured here (lint only, [docs/ci.md](ci.md#ruff-lint-is-the-house-python-linter-and-formatting-is-not-adopted)),
   and formatting excludes every file, so `ruff format --check` passes
   whatever a lane touched and `ruff check` is the one that can fail.

   **A service the tests need**. A `graph-pytest` run in which
   every selected test errored at setup on a refused connection to a local
   address, and none passed or failed on its own, is `skipped`: "a service
   the tests need is unreachable (127.0.0.1:5432); every selected test errored
   at setup connecting to it; CI runs it"
   (`apps/agent-worker/agent_worker/prepublish.py::unreachable_services`). A
   repository that checks in `.swarm/test-services.toml` gets those tests run
   for real ([test-services.md](test-services.md); design and what each lane
   built: [design/test-services.md](design/test-services.md) §11). The worker
   starts the declared PostgreSQL 16 after the clone and keeps it for the
   whole attempt; each round, when `graph-pytest` or the guards script will
   run, the gate finds it answering on `127.0.0.1:5432` or starts one for
   that round, and the checks' environment, never the agent's, gains
   `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`, `DATABASE_URL` and
   `SWARM_TEST_SERVICES` (`apps/agent-worker/agent_worker/prepublish.py::service_env`).
   Then a failing database test is `failed` and gets the fix turn; every
   test refused at the declared address while the server answered is
   `failed` too (the tests connect wrongly); refused at an address no
   declared service owns stays `skipped`, adding "and not declared in
   .swarm/test-services.toml"; and a server that stopped during the run makes
   the check `error`, with no fix turn. A `test-services` check reports the
   declaration itself: `failed`, with a fix turn, when this change made the
   file invalid; `error`, advisory only and never sent to the agent, when the
   base branch's file is invalid or a declared service did not start, and
   the tests then run as if nothing were declared.
   **The workflow paths of an onto-PR step** (issue 472, task_3162ecbd,
   2026-11-25). A step that publishes onto an existing pull request's branch
   is refused at publish, WHOLE, when its change touches `.github/workflows`
   or .github/actions (`publish_to_pr_workflow_files`): the tenant token
   has no `workflow` scope, and that refusal stays. Measured: task_3162ecbd
   worked 40 minutes on pull request 356, deleted one line of
   `.github/workflows/terraform.yml`, and lost the whole branch after its turn
   was over, because nothing had told it. The prompt now says so
   (above), and `onto-pr-workflow-files` asks the publish's own question while
   a fix turn can still put the paths back: the worker folds such a step's
   commits into one when any touches a workflow path, so the check builds that
   one commit with `git commit-tree` -- the tree the publish would commit
   (HEAD plus uncommitted and untracked files), parented on the clone base
   and, after a merge of the default branch, on that merge's base -- and lists
   the workflow paths it changes with `git log --diff-merges=combined`; HEAD,
   the index and the branch never move. It reads that folded result, NOT the
   round's changed files: after a merge of main the gate diffs from the merge
   base, where the pull request's OWN earlier workflow change (pull request
   356 added a line to terraform.yml) shows as changed and would fail every
   such step falsely. A path listed fails the check, and the fix turn is
   given, per path (up to 20), `git checkout <clone base> -- <path>` or, for
   a path the clone base lacks, `git rm -f --ignore-unmatch <path>`; a touch
   the agent restored in a later commit passes, as the fold makes it no
   change. git unable to answer is `error`, never `passed`.
4. **One fix turn**, with each failing check's output, then the set runs
   again.
5. **What still fails is published anyway.** No work is dropped. The runner
   writes `prepublish-checks.md` into the artifacts directory, and the worker
   puts it at the top of its block of the pull request body under
   **Pre-publish checks failed** (`Worker._prepublish_section`), so the
   operator reads it before merging.
6. **An advisory section no merge path reads** (CTXQ-G,
   [design/context-quality.md](design/context-quality.md) §4.6). The runner
   writes `prepublish-advisory.md`, and the worker appends it to its block
   under **Advisory signals (not a gate)** (`Worker._prepublish_advisory`):
   what the graph selected, **test reach** (M11: the changed symbols with no
   covering test edge, nor a test this change adds or edits that names them),
   and the agent's `self-check.md` from the artifacts directory, or a line
   saying it wrote none. Auto-merge, the review verdict and the requirements
   never read it, and it never sets `prepublish_checks_failed`.

   **Why a sibling rule as well as the graph.** The graph is read from the
   snapshot staged beside the checkout (`.swarm-context/snapshot`, or
   `SWARM_CONTEXT_DIR`). A step with none staged still runs a changed test and
   the `.tsx`'s own `.test.tsx`, and says test reach is *unknown*: it never
   reports every symbol covered because it could not look.

The result records the rebase and every check's name, status and duration per
round (`result_summary.runner.output.prepublish`), never a check's output. The
checks run in the agent's environment **without** its provider credential.
Every byte of output that reaches the fix prompt or the pull request is first
scrubbed of the runner's secrets and then of every credential pattern
(`swarm_redaction.redact`).

**Not covered yet.** An attempt resumed from a checkpoint is not offered the
rebase: the decision is made at the fresh clone. The checks still run.

## At most 500 files from `$SWARM_ARTIFACTS_DIR`

Found by reading on 2026-09-26, not measured: every file in the
artifacts folder that fitted `max_artifact_bytes` became one entry in
`result_summary.artifacts`, with no count cap. `result_summary` is a field of
the agent's Firestore document, which Firestore limits to 1 MiB. An entry is
about 160 bytes at ordinary name lengths, so an agent that left about 6,000
small files there would have taken the document past the limit: `finish`
refused, `_safe_finish` refused again, and the agent lost a result that may
have succeeded. The fake Firestore the unit tests use does not enforce the
limit, which is why nothing caught it. Since the working-folder-outputs PR every CLI prompt names the
folder, so more agents write there.

The owner decided on 2026-09-26, recorded on the artifacts-cap change:

* **At most 500 files are uploaded per attempt** (`artifact_manifest.MAX_FILES`,
  `WorkerConfig.max_artifact_files`). The rest are not uploaded. The summary
  **counts** them, `artifacts_over_cap`, beside `artifacts_cap_files`, the cap
  they were over, and lists none of them. Both keys are absent when every file
  fitted, so a reader never draws a zero as something dropped.
* **Every name is in the worker log**, 100 to a WARNING line headed "files in
  $SWARM_ARTIFACTS_DIR were not uploaded", each as `<name>: not uploaded: over
  cap`. It is the same helper the working-folder-outputs PR's working-folder cap logs through
  (`Worker._log_not_uploaded`), so the two caps cannot drift apart.
* **Artifacts > Outputs** shows "not uploaded from $SWARM_ARTIFACTS_DIR" with
  the count, and the working-folder-outputs PR's count line: "N over the 500-file cap, named in the
  worker log". The cap is read from the summary, not restated in the UI.

The rules this needed, and why:

* **Which 500.** The names a later step's `expected_outputs` declares come
  first, so a declared output is never the one dropped. There are at most 49
  of them for one agent: each dependant's `input_from` maps one upstream step
  to one filename, and a workflow has at most 50 steps including this one.
  Then the files the platform writes into the folder: the agent CLI's stream
  captures and transcript, which `agent_streams` and the tab's answer and
  transcript read, and the harvest's patch. Then everything else, shallowest
  first and then by path, the rule the working-folder-outputs PR chose for the working folder, so a
  top-level report is not pushed out by a generated tree beside it. The byte
  cap is applied in the same order.
* **The manifest is still listed by path.** The order decides which files
  are taken. It does not change the order a reader sees them in, or which of
  them the listing route's first page holds.
* **A name longer than 256 bytes is not uploaded**
  (`artifact_manifest.MAX_NAME_BYTES`) -- UNLESS a later step declared it
  (the declared-name-cap PR review, `artifact_manifest.MAX_DECLARED_NAMES`). A declared name is
  only put first, not excused from upload: holding it to this bound too made
  a declared output over 256 bytes fail every attempt as "written but not
  uploaded" -- worse than before the artifacts-cap change, because `_publish_withheld` had by then
  already published, so the retry's push was refused as a non-fast-forward. A
  declared name is held only to GCS's own object-name limit, 1,024 bytes,
  same as the code before the artifacts-cap change and same as any other upload that is too long for
  GCS: it fails at upload time and is counted in `artifacts_skipped` like any
  other upload error, not turned away here.
* **The 256-byte bound exists because the count cap alone does not bound the
  document.** Every entry carries its name twice, as `name` and at the end of
  its `uri`, and GCS allows 1,024 bytes of object name, so 500 entries at that
  length are about 1 MB on their own. At 256 bytes, an entry is at most
  702 bytes; 500 of them would be 343 KiB, but up to 49 are exempt (above) and
  held only to the GCS length instead, so the manifest's worst case is 49
  entries at about 2,238 bytes (107 KiB) plus 451 at 702 bytes (309 KiB):
  about 416 KiB. The worst case of everything else the document can hold is
  the input (256 KiB -- see the caveat below), the working-folder-outputs PR's working-folder block
  (about 155 KiB), the two skipped lists (about 67 KiB) and the runner
  envelope (about 12 KiB). That is about 906 KiB in all, leaving about
  118 KiB. At 512 bytes the manifest alone would pass that, and the sum would
  pass 1 MiB. 256 bytes is a nested path: Linux allows 255 bytes for one file
  name. A name over the bound (not declared) is logged with the reason `name
  is longer than the manifest's 256 bytes`, and listed in `artifacts_skipped`,
  both cut to 256 characters as the working-folder-outputs PR cuts a name it lists -- scrubbed of any
  registered secret BEFORE the cut, not after, so a key that happens to cross
  that character cannot survive in the fragment that is kept (the declared-name-cap PR review). A
  path can be 4,096 bytes, and 100 of those would pass Cloud Logging's 256 KiB
  entry.
  * **The caveat this budget does not cover (the declared-name-cap PR review, tracked on the wave
    epic, not fixed here):** "the input costs at most 256 KiB" assumes the
    submitted bytes are roughly what Firestore ends up storing. Firestore
    counts a number as a flat 8 bytes whatever its digit count, so an input
    dense with small integers can cost more once decoded than the same count
    of submitted bytes as text. This is the API's input-size check to
    tighten, not this cap.
* **Only what leaves the pod is redacted.** The pass that scrubs registered
  secrets now runs over the files that will be uploaded, not the whole
  folder. A file past the cap is not rewritten, and it is not reported in
  `redaction_skipped` as "uploaded as-is", because it was not uploaded. The
  agent CLI's captures are scrubbed either way, because a copy of each always
  goes to `logs/`.

`tests/unit/worker/test_artifacts_manifest_cap.py` holds each rule. The size
bound is measured with Firestore's own size rules, against a store that
renders the longest URI a deployment makes.

## A step's environment: where the agent starts, HOME, and the model

The owner compared a dispatched workflow with the same workflow run in a local
Claude Code lane and decided, on 2026-09-26, that a step behaves like
the local lane wherever the difference is a choice rather than a constraint.
Two differences were choices.

| | no repository | repository attached |
|---|---|---|
| the agent CLI's working directory | `work/` | `work/repo`, the checkout |
| `HOME` | `work/` | `work/`, never the checkout |
| `$SWARM_ARTIFACTS_DIR` | `/workspace/<attempt>/artifacts`, named in the prompt line | the same |
| staged `input_from` files | in `work/`, so a relative name finds them | in `work/`, named in the prompt by absolute path |
| `./artifacts` | `work/artifacts`, a link to `$SWARM_ARTIFACTS_DIR` | `work/repo/artifacts`, the same link, hidden from git; `work/artifacts` stays too |
| `--model` (claude-code) | the execution's `MODEL`: the pin of the step's model class, `claude-opus-5-6` unless the step names another | the same |

**The agent starts in the checkout.** Locally, Claude Code starts in the
repository and loads its `CLAUDE.md` by itself. Here it started in `work/` with
the checkout at `./repo`, and read `CLAUDE.md` only when a prompt said "read
repo/CLAUDE.md first". Now the worker sets `SWARM_REPO_DIR` after the clone and
`cliagent.agent_working_directory` starts the CLI there, for claude-code and
codex alike (codex reads `AGENTS.md` the same way). The runner process itself
still runs in `work/`; only the agent moves. The rules, and why:

* **`SWARM_REPO_DIR` comes from the worker, never from `input`.** `input.repository`
  is written with `setdefault`, so a caller's own would shadow the worker's.
* **A checkout the worker named that is missing, or outside `work/`, fails the
  runner.** Starting the agent in `work/` instead would run it without the code
  and without its instructions, and it would still report success.
* **HOME stays `work/`.** The CLI writes its own state under HOME
  (`.claude.json`, `.claude/`, `.codex/`), some of it describing the account it
  ran as. In the checkout that would be in the harvest's patch and on the pushed
  branch. `work/` is still checkpointed whole, the checkout included, so moving
  the agent changes nothing about what a resume restores.
* **Staged inputs stay in `work/`, and the prompt names them.** They cannot move
  into the checkout without becoming part of the agent's diff. The prompt line
  the worker adds (`expected_outputs.agent_instructions`, the one place the deliverables-location change put
  it) gains, only for a repository agent with staged inputs, "Earlier steps of
  this workflow gave you these files, which are outside the repository:" and
  one absolute path per file. An agent with no repository keeps its prompt
  exactly: it starts in `work/`, where "read scan-01.md" already works. A
  caller's own `input.staged_inputs` is dropped with a WARNING, like
  `input.expected_outputs`, because the line speaks for the platform.
* **`./artifacts` works from the checkout.** the workdir-outputs design's net catches the agent that
  reads `$SWARM_ARTIFACTS_DIR` and writes `./artifacts/<name>` anyway, and from
  the checkout that path is `work/repo/artifacts`. So the worker makes the same
  link there, and hides it with the clone's own `.git/info/exclude` (local to
  the clone, never committed or pushed), so it is in no patch, auto-commit or
  pushed branch. It then asks git (`check-ignore`); a repository whose own
  `.gitignore` un-ignores `artifacts` outranks the exclude file, and there the
  link is taken away again with a WARNING, because a symlink to this attempt's
  directory in the tenant's repository is worse than a missed guess. A
  repository that already has an `artifacts` entry keeps it, also with a
  WARNING. The link is never checkpointed, like `work/artifacts`.

**The code profile runs a pinned model, and a step picks which by class.** No
Job set `MODEL`, so the CLI's default ran: the QA agent of 2026-09-26 ran
`claude-sonnet-5`, not the `claude-opus-5-5` the operator's local lanes run.
The input-model-drop change pinned one model per profile. Since the model-per-step design (design B, owner decisions of
2026-10-17, [design/model-per-step.md](design/model-per-step.md)) a step may
also name a **model class**, one of four classes from the frozen
`MODEL_CLASSES`, and the class, never the caller, decides the model ID:

| class | pinned ID | meant for |
|---|---|---|
| `opus` | `claude-opus-5-6` (from `claude-opus-5-5`, owner 2026-12-23, made 2026-12-26) | the default: coding and implementation |
| `fable` | `claude-fable-5-2` (from `claude-fable-5-1`, owner 2026-11-23) | planning |
| `sonnet` | `claude-sonnet-5-6` (from `claude-sonnet-5-5`, owner 2026-12-25, made 2026-12-26) | summarising, reformatting |
| `haiku` | `claude-haiku-5-5` | classifying, extracting |

How a step gets its model, and what refuses it:

* **The IDs are stated once**, in `local.runner_models` in
  `terraform/infra/locals.tf`, keyed by class. That map reaches the scheduler
  and swarm-api as `WORKER_CLASS_MODELS`
  (`terraform/infra/locals.tf` (`WORKER_CLASS_MODELS = jsonencode(local.runner_models)`)),
  and each refuses at start a map whose keys are not exactly the four classes
  or whose ID is not of its class (`ModelClass.admits`, so
  `haiku = "claude-opus-5-5"` stops the service instead of billing Opus). The
  classed profiles' Cloud Run Jobs carry their default class's pin as their
  own `MODEL`, and the scheduler still receives the profile-keyed
  `WORKER_MODELS`, derived from the same map for one release so a scheduler
  rolled back alone still finds it.
* **The dispatcher sets `MODEL` per execution.** One resolution serves both
  backends: `apps/scheduler/scheduler/dispatch.py::step_model` resolves the
  step's class by the frozen `step_model_class` (the rule swarm-api applies at
  submission and the worker at start) and looks its pin up in the scheduler's
  own class map. It goes into `worker_env`, which is the GKE pod's environment
  and, on the Cloud Run fallback, the per-execution override that replaces the
  Job's default-class `MODEL` for that execution only. It never reads
  `Task.model`, `input` or `metadata`. A class with no pin returns the lease
  and the agent as `model_not_pinned`; it never falls back to the default
  class or to the CLI's own.
* **The worker checks the model before the CLI starts.**
  `apps/agent-worker/agent_worker/specverify.py::check_model` resolves the
  class from the **signed** spec (a class is covered by spec format 5, so a
  class rewritten onto an agent fails verification) and holds `MODEL` to that
  class with `ModelClass.admits`. A classed profile whose execution carries no
  `MODEL` ends `model_not_pinned`; a `MODEL` of another class ends
  `model_class_mismatch`. Neither runs the agent. `MODEL` is held to the
  class, not to `Task.model`, so a re-pin in Terraform while a step is queued
  runs the class's pin at dispatch (owner decision R6). The worker hands
  `MODEL` to the runner, which passes `--model`. Not codex: it is an OpenAI CLI
  that accepts no class, and an Anthropic model name there would fail every
  run.
* **A caller never chooses the model ID (invariant 10).** Until 2026-09-26 the
  runner read `input.model` first, ahead of the Job's value, and the API and
  the console's Submit form both let a caller send it, so a caller did choose
  the model. Two changes closed that. The input-key-refusal change (contract request 25) made the API
  refuse every key a profile's `RunnerProfile.inputs` does not declare, and
  claude-code declares none, so `input.model` gets 422 `invalid_input` on an
  agent, a batch and a workflow step, and nothing is created
  (`tests/unit/control_plane/test_input_model_is_refused.py` pins it for this
  key). The input-model-drop change made the runner never read `input.model` at all, and the worker
  drops a stored one with a WARNING: an agent queued before the refusal
  shipped, or a profile whose inputs are not declared yet (`browser`,
  `generic`), which the API bounds by size alone. What a caller may
  send is `model_class`, a name from a four-word vocabulary; an ID sent as a
  class is `unknown_model_class`. The top-level `model` is filled by swarm-api
  from the step's class pin; the refusals are in
  [workflows.md](workflows.md#choosing-a-steps-model-model_class).
* **What records the model that ran.** `Attempt.model` (contract request 103)
  is the `MODEL` the worker was started with, written in the attempt's first
  write, with `started_at`, after the fencing check
  (`apps/agent-worker/agent_worker/control.py::ControlPlane.record_attempt_start`);
  a stale generation writes none, and a profile with no model writes none.
  The runner's result also carries the model it asked for
  (`result_summary.runner.output.model`), and the CLI's own `modelUsage` keys
  land in `result_summary.runner.usage.models`, the model or models it says it
  actually used. When those name none of the pinned model, the worker logs
  `model_mismatch` with both values
  (`apps/agent-worker/agent_worker/spend.py::SpendMixin._note_model_mismatch`),
  and the console's attempt view shows both. The outcome ledger groups cost
  by `model` and by `model_class` from these fields.
* Changing a class's model is an edit to `local.runner_models` and a release;
  nothing a caller sends changes it.

### The agent is told its memory budget

Five claude-code attempts (f-013, f-014, f-039, f-040, f-041) ran `pytest -n
8`, `tsc` with `NODE_OPTIONS=--max-old-space-size=5000` and resident dev
servers (`next dev`, `uvicorn`, `postgres`) inside 5 and 8 GiB containers. The
kernel OOM-killed the whole container, the worker with it, and every one ended
`lost_worker`. Nothing had told the agent what it had: `nproc` said 6, and
neither its env nor its prompt named the memory.

So `cliagent.run_cli_agent` reads the container's cgroup `memory.max` and
`cpu.max` (through `metrics.cgroup_memory_max` and
`metrics.cgroup_cpu_limit_cores`; the runner and the agent share the
container) and the agent CLI's env carries:

| variable | value |
|---|---|
| `SWARM_MEMORY_LIMIT_BYTES` | `memory.max`, in bytes |
| `PYTEST_XDIST_AUTO_NUM_WORKERS` | max(1, min(floor(CPU limit), (limit − 2 GiB) // 2 GiB)): 3 at 8 GiB/6 CPU, 1 at 5 GiB/6 CPU, 1 at 5 GiB/2 CPU, 6 at 16 GiB/6 CPU |

The 2 GiB is what the worker, the CLI and the node toolchain keep charged
before any test runs (f-039's baseline was 1.47 GB; issue 422 measured
1.75 GB `memory.current` and a 0.70 GB working set on 2026-11-25). The 2 GiB a
worker is what one xdist worker of `tests/unit/worker` costs the container,
not its process. The old 1 GiB was one api-suite worker's resident size, and
it gave 6 workers at 8 GiB: on `tests/unit/worker` that OOM-killed two
attempts of one build at 8.35-8.44 GB (issue 422). That suite's tests start
git and write repositories; a worker's Python heap stays under 1 GiB, but the
subprocesses and the files are charged to the container, and on a
memory-backed filesystem the files cannot be reclaimed. Measured at `-n 2` on
the suite's 176 files that import `lifecycle` or `gitops`, with the tests'
TMPDIR on tmpfs: `memory.peak` rose from 1.75 to 4.90 GB and the working set
(`memory.current` less `inactive_file`) from 0.70 to 4.08 GB, 1.58-1.69 GB a
worker, and a lower bound, because the 2 GiB tmpfs filled. That is over the
1.5 GiB that would have allowed 4 workers at 8 GiB, so a worker is budgeted
2 GiB and 8 GiB gets 3. With no CPU limit the cap is `os.cpu_count()`. Both are set after the runner's `extra_env` and are not
passthroughs, so nothing a caller or the environment sends replaces them.

`PYTEST_XDIST_AUTO_NUM_WORKERS` caps `-n auto` only, so a first start's prompt
also carries one line (`cliagent.budget_line`), after the caller's prompt and
before the platform's instructions, for an agent with a repository or without:
the budget in GiB, stop the dev servers before tsc or the tests, and never pass
`pytest -n` above the worker count.

That line also carries the OOM-avoidance-rules change's four rules, because the OOM kills came from the
shape of the work as much as from its size:

1. run one heavy command (a test run, tsc, a build) at a time;
2. never background a test run with `&` or `nohup`, where it is forgotten and
   keeps its memory;
3. when a command times out, kill its process group (`kill -- -PGID`) before
   starting another, since its children outlive it;
4. never set `--max-old-space-size` above the limit less 1.5 GiB
   (`OLD_SPACE_HEADROOM_BYTES`), stated in MiB: 6656 of 8 GiB, 3584 of 5 GiB,
   never below 256. The whole limit, which the budget-line change's line allowed, leaves nothing
   for the worker and the CLI that share the container.

A resumed session is not told again; the session already holds the line. An
unknown `memory.max` sets neither variable and adds no line.

## Two kinds of stdout, and the label that was wrong

There are two processes, and each has its own streams:

* The **runner** is the process the worker starts. The worker captures it to
  `logs/stdout.log` and `logs/stderr.log`. Its stdout is usually empty, and
  its stderr holds the runner's own JSON log lines, such as "child started"
  with the argv and the cwd.
* The **agent** is the CLI that the runner starts as *its* child. The runner
  captures it into `artifacts/`: `claude-code.stdout.log` and
  `claude-code.stderr.log` for claude-code, `codex.*` for codex, and
  `command.*` for the generic runner. For claude-code, the agent's stdout is
  the transcript.

The old panel labelled "Output, as the agent wrote it" showed the runner's
streams. The log route now names both kinds. `stdout` and `stderr` still mean
the runner's streams, and naming no stream still returns those two, so
RunFiles and `swarm tail` are unchanged. `agent_stdout` and `agent_stderr`
are the agent's streams. The `stream` parameter can be given more than once.

The file names are defined once, in `agent_worker.runners.streams`. The API
cannot import the worker, so it restates the names in
`swarm_api.agent_streams`. The two copies are compared for every catalogue
profile by `tests/unit/control_plane/test_agent_stream_parity.py`.

For each agent stream, the worker now writes three objects:

1. **Live:** `logs/live/agent_*.tail.log`, republished every 5 s while the
   agent runs.
2. **Final:** `logs/agent_*.log`, a copy beside the runner's logs, uploaded
   when the attempt ends. The copy is not subject to `max_artifact_bytes`.
3. **Artifact:** the original capture file stays in `artifacts/`, because a
   downstream `input_from` stages it from there.

`result_summary.agent_streams` records which manifest entry holds which
stream. It is **`null`** for a runner with no agent child (mock, browser).
The key is present and null, and that is what lets a reader answer "not
applicable" instead of "absent".

An attempt made before this change has no live or final agent objects. For
that attempt only, the log route falls back to the manifest entry named by
the runner's convention and serves it as `source: "artifact"`. The reference
agent, `task_73b5f4d9ca3641fbb914`, is such an attempt. The fallback is used
only for the attempt the manifest describes. The manifest belongs to the
final attempt, and an earlier attempt must not be shown the final attempt's
output as its own.

## Nothing was live: `read1`, not `read`

`procman.StreamCapture.pump` read each pipe with `read(65536)`. The pipe is a
`BufferedReader`, and `BufferedReader.read(n)` blocks until *n* bytes arrive
or the pipe closes.

In a test, a child wrote and flushed a 392-byte line at t=0. The line reached
the capture file only when the child exited, 3.1 s later. Both captures use
this class: the worker's capture of the runner, and the runner's capture of
the agent. So no stream under 64 KiB existed on disk while an attempt ran,
and the live-tail publisher had nothing to publish. Two staging tenants had
118 attempts with final logs between them and **zero** `logs/live/` objects.

The fix is `read1(65536)`, which returns whatever one read of the pipe yields
as soon as there is any data. It is pinned by
`tests/unit/worker/test_live_capture.py`.

## claude-code prints stream-json

With `--output-format json`, the CLI prints ONE object when it finishes and
nothing before that. The reference agent ran for 89.6 s and seven turns, and
none of those turns were recorded: its stdout and `claude-transcript.json`
hold the same final object, one of them re-indented.

The default is now `--print --output-format stream-json --verbose`.
`CLAUDE_CODE_ARGS` still overrides it; that value is set by the platform,
never by a caller. The CLI requires `--verbose` alongside stream-json in
print mode. With stream-json, stdout is NDJSON with one event per line:

* the init record
* every assistant block and tool call
* every tool result
* the `rate_limit_event` readings that the account pool wants
* the same `result` event, last

The switch has a consequence for rate-limit detection. Under stream-json, the
agent's stdout holds the whole conversation, and an agent that reads a file
about HTTP 429s prints every marker that `cliagent.detect_rate_limit` looks
for. A failed run would then have been parked as rate-limited instead of
failing. For a streamed run, the heuristic therefore reads everything except
two kinds of event:

* the agent's own `assistant` and `user` events, unless the CLI flags one as
  an API error;
* `rate_limit_event` readings whose status is `allowed`.

The result event, system events, non-JSON lines and stderr are still read.

**The transcript artifact is written whole, or not at all.** It used to be
cut at 4,000,000 characters, mid-token, into JSON that nothing could parse.
Past that size it is now omitted, and `agent_streams.transcript_skipped:
"too_large"` records why. The agent's stdout is the canonical transcript in
every case.

## A capped stream keeps its end

Under stream-json, claude-code's stdout is the whole conversation, including
every tool result. It is still captured under `max_stdout_bytes` (32 MiB). The
capture used to write the first 32 MiB and discard the rest. The `result`
event is always the last line, so a long session lost it (the HEARTBEAT CPU-reporting change review). With
it went four things:

* the answer, so `/answer` fell back to the runner's 2,000-character summary;
* the spend, so the attempt read "not reported";
* the evidence that the rate-limit decision after a successful exit reads;
* the fact of the cut itself, which nothing reported.

Now the runners capture their agent's streams with `keep_tail`
(`procman.StreamCapture`):

* **The start and the end are kept.** The first `limit - tail` bytes are
  written as they arrive, and those are what the live tail shows. The last
  `tail` bytes (1 MiB, and never more than half the cap) are held in memory.
  When the stream closes, they are written after a notice that starts
  `[swarm] output truncated` and counts the bytes dropped. The kept end
  starts on a whole line, so an NDJSON reader loses only the line the cut
  went through. The file stays within the cap plus the notice.
* **The live file says so while the stream runs.** When the head fills, a
  pending notice is written, so a live view that stops growing does not read
  as an agent that stopped printing. If the stream then closes within the
  cap, the pending notice is replaced by the rest of the stream, and nothing
  was dropped.
* **The cut is reported on every outcome.** The runner puts its capture report
  in `RunnerContext.report`, which every `write_result` carries, including a
  failed or parked run. The worker writes `stdout_truncated` and
  `stderr_truncated` into `result_summary.agent_streams`, with null meaning
  "not reported", never "not cut". The transcript artifact of a cut stream is
  omitted with `transcript_skipped: "capture_truncated"`. A document built
  from a stream with its middle gone would be valid JSON that says nothing
  about the gap.
* **The notice is never rate-limit evidence.** It counts bytes, and `429` is
  a marker that matches anywhere in the text. The line the cut went through
  is not evidence either.

git's captures keep the old behaviour, the head and a notice. The patch
harvest judges a patch by the size of its file, so a patch with its middle
removed must never look like one that fitted. There is one fix to the old
behaviour: a cap reached exactly at the end of one read used to drop the rest
of the stream without writing the notice.

## The live tail

The live tail has four properties:

* **It is a window, not the file.** GCS has no append operation, so
  republishing the whole stream would make the cost of watching a run grow
  with the run's length. Each tail is the last `live_log_tail_bytes`
  (256 KiB), scrubbed of registered secrets, and republished every
  `live_log_interval_seconds` (5 s) even when nothing has changed. The
  object's GCS `updated` time therefore shows that the publisher is alive,
  and "no new output" shows up as an unchanged `size` across two polls.
* **It starts on a whole line.** When the stream is longer than the window,
  the window moves forward past the first newline, so every NDJSON line in it
  parses. The exception is a window that lies entirely inside one long final
  line: that window keeps the partial line, because an empty tail would hide
  the newest output.
* **Its header carries the publish time:** `#swarm-tail offset=<raw byte>
  size=<raw size> at=<RFC 3339 UTC>`. Readers must accept a header without
  `at=`, because every tail published before this change lacks it.
* **It is read with one retry.** A read that straddles a republish is
  ordinary, not a fault. The GCS reader pins each download to the generation
  it looked up. The API retries a replaced live object once, and if it is
  replaced again the API reports the read as unreadable. It never serves a
  window spliced from two objects.

**Cost.** Each running agent does one object write per non-empty stream per
interval. At 5 s and 40 agents, that is up to 32 writes a second (about
2.8M class-A operations a day) when all four streams have output. Raise the
interval before raising concurrency.

**Extent.** The tail is bounded, so the live view of a long run shows only
its recent steps and says "earlier steps are not in this window". The
complete transcript appears when the attempt ends. Serving the complete
transcript live would require compose-appending to a GCS object. That is an
open question for the owner.

## The transcript and the answer

`GET /v1/tasks/{id}/transcript` parses the same object that
`/logs?stream=agent_stdout` would serve.

* **Redaction runs after decoding.** A credential written with a JSON escape
  (`ghp_…`) becomes a credential once decoded, and a regex over the raw
  line never sees it. The server therefore decodes first and then redacts
  every string field. Each field is capped at 16 KiB, and a capped field is
  named in `truncated_fields`.
* **Some content is never sent.** Image bytes inside a tool result are
  counted, not served, because base64 in a JSON string would bypass the raw
  route's image handling. The raw record is served only on request.
* **The format is detected, not trusted.** It is one of `claude-stream-json`,
  `claude-json` (a single result object from an attempt made before the
  switch), other `ndjson`, or `text`, which has no steps.
* **Windows are cut on newlines only.** A line longer than the window becomes
  one step with no text, and paging moves past it. An unparseable line is
  counted in `skipped_lines`; it is never dropped silently.
* **Decoded strings are masked at least as far as their raw line.** Every
  string is redacted with `decoded=True` (see the section on private keys).
* **A tool's input and an event's record are masked by their structure**
  (owner decision 2026-09-26). Both used to be `json.dumps` of a decoded
  object, redacted as one string: JSON text, where a quote inside a string is
  `\"`. An agent's `export DB_PASSWORD="<v>"` was served with its backslash
  masked and `<v>` in clear, under a count of 1, and a curl body's
  `{"api_key": "<v>"}` was not matched at all. Both now go through
  `redaction.JsonMasker`, as the agent's input does: every string and key
  masked decoded, a value under a credential's name masked whole. The served
  text is the same `json.dumps` as before (indented for the input, one line
  for `raw`), so a clean record reads as it did. The masker errs toward
  masking a key's value: claude-code's init event has
  `"apiKeySource": "none"`, and `none` under a key naming an API key is masked
  and counted in the opt-in record.
* **A cut capture is never complete.** The capture's notice is a `system` step
  with `meta.subtype: "capture_truncated"`, not a skipped line.
  `capture_truncated` is `true` when the window holds the notice or the worker
  reported the cut. It is `false` when the worker reported no cut, or when the
  read covered the whole final object and found no notice. Otherwise it is
  `null`. When it is `true`, `complete` is false and `stream.detail` says why.
  `/answer` carries the same flag. The capture keeps the end of the stream, so
  a cut capture still answers with the whole result, and `detail` says the
  rest of the run was not all kept.

`GET /v1/tasks/{id}/answer` serves the LAST `result` event's `result`, found
in the final agent log, then the pre-change artifact, then the live tail.
It does not use `result_summary.runner.summary`, which `cliagent._summarise`
cuts at 2,000 characters. The reference agent's answer is 7,124 characters.
The summary is used only when no result event exists, and it is then marked
`complete: false` when it is at the cap.

The answer route gives one of four answers:

* `ok`: the answer is here. An agent that reported an error is still `ok`,
  with `is_error` set.
* `not_yet`: the attempt is still running and has no result yet.
* `absent`: the attempt ended and left nothing.
* `unreadable`: a read failed, and nothing further down the chain is tried.

## The agent's input is masked too, with a count

The owner decided on 2026-09-25 that the Artifacts pane's Inputs and
the drawer's Details show "a read-time-redacted copy of the task's input,
with 'masked N', like every other output". Both used to draw `task.input`
straight off `GET /v1/tasks/{id}`. The Artifacts pane said so
(`as submitted · not masked`) and Details said nothing. A token pasted into a
prompt was drawn in clear on the two screens that mask every other byte they
show.

`GET /v1/tasks/{id}/input` (`swarm_api.task_input`) serves three texts, each
with its own `redaction_count`:

* `prompt`: `input.prompt` when it is a string. It is masked as one decoded
  string, the way `/answer` and `/transcript` mask the strings they decode
  out of JSON, so a private key with no END is masked to the end of the
  string.
* `rest`: the input without that prompt, as its JSON text.
* `full`: the whole input, as its JSON text.

The redactor is `redaction.redact`, the one every other route uses, with its
one set of rules. It is not a second one. It is applied by
`redaction.JsonMasker`, which reads the input's **structure**:

1. Every string, the prompt included, and every key, is masked as one decoded
   string, the way `/answer` and `/transcript` mask the strings they decode.
2. A value under a key that **names a credential** is masked whole, as one
   leaf, counted once. The keyword may sit anywhere in the key, in any case,
   with `-` or `_` inside the two-word names: `api_token`,
   `AWS_SECRET_ACCESS_KEY`, `private_key`, `password_hash`, `secrets`,
   `x-api-key`. That covers a string, a list or an object holding one (a token
   split into lines, `{"value": "..."}`), and a number when the keyword ends the
   key (a PIN under `password`). It never covers `null`, `""`, `[]`, `{}` or a
   boolean, which cannot be credentials and are drawn as sent and not counted.
   A number under `input_tokens`, `max_tokens` or `credential_revoked_times`
   (the mock runner takes that one) is a count, not a credential.
3. A private key stored as a **list of lines** is masked from the element with
   its BEGIN marker through the one with its END, one count, because no body
   line holds a marker. A key with **no END in reach**, split over an
   object's values, a list of objects, nested lists or an object's keys, is
   followed in document order by the same run the artifact token path uses
   (see [Private keys are masked as blocks](#private-keys-are-masked-as-blocks-not-lines)), on `/input` and on `/logs` alike: one shared rule, so the three
   routes cannot disagree about which string ends a truncated key.
4. A literal that any of those masked (a value under a credential's name, or a
   value the key/value rule found beside `NAME=` in a string or a key) is
   masked **wherever else the input holds it**, the prompt included. At most
   256 literals are carried, so an input built to hold thousands cannot buy
   that many passes over itself.

The served text is `json.dumps(indent=2)` of the masked value, so it is always
the input's JSON.

**Why not a rule over the JSON text.** The route first served one `redact()`
over the JSON text, and the input-masking-screens PR's review found the hole. JSON text writes a
quote inside a string as `\"`, and the key/value rule reads a quote as a
quote. A prompt holding `{"api_key": "<bare>"}` or `PASSWORD="<bare>"` came out
masked in `prompt` and in clear in `full`, under a count of 0. The fix-up
masked every string and then ran the rules over the JSON text with the strings
stood in. The re-review found that the rule's value class, the first run of
characters after the key, was a list's `[` or an object's `{` under
`password`: the strings inside were served under `masked 1`, the text stopped
being JSON, and `null`, `true`, `[]` and `{}` were each counted as a
credential. A key holding `=` pushed the mask onto the `:` after it. Each of
those is a question about the document's structure, so the structure answers
it now.

**The blocks agree.** One masker is built over the whole input and shared by
`prompt`, `rest` and `full`. Before, a password named in the rest was
`"********"` in the rest block and in clear in the prompt block directly above
it. Each string is masked once, so `full`'s count is always `prompt`'s plus
`rest`'s.

**The key/value rule is anchored.** Its name prefix was re-scanned from every
position of a long run of name characters, so 40,000 characters took about a
minute, and this route feeds it up to 256 KiB of a caller's input, holding the
GIL of an instance all tenants share. The rule now starts a match only where a
run of name characters starts, which masks exactly what it masked before. A
256 KiB run takes about 25 ms. The same change lets the rule take `x-api-key:`,
which the module's docstring had claimed and the rule did not catch; the
shell filter in `scripts/lib/common.sh` still does not take the hyphen.

**The key/value rule reads an escaped quote as a quote** (owner decision
2026-09-26). `/logs` serves raw stream-json lines, where there is no decoded
document to walk: an agent's `export DB_PASSWORD="<v>"` sits in the line as
`DB_PASSWORD=\"<v>\"`, and a curl body's pair as `\"api_key\": \"<v>\"`. The
rule had its backslash masked and `<v>` served in the first case, and matched
nothing in the second. It now takes `\"` where it took `"`, around the key and
before the value, and a value opened by `\"` stops at the next backslash, which
in JSON text always begins an escape. A value not opened by one keeps its old
reach, backslashes included, so a plain `password=ab\cd` is still masked
whole; an escaped empty value (`\"password\": \"\"`) is left alone rather
than half-masked. The shell filter changed in the same PR, as the owner
decided, so the two stay one rule: sed has no conditional group, so it is two
expressions there (the escaped form, then the plain one, which refuses a value
that starts with `\"`). `tests/unit/control_plane/test_log_redaction.py` runs
both over the same lines and holds their output **equal**, not merely both
masked. The superset relation (everything the shell filter masks, the API
masks) still holds, and is now equality on every key/value line the tests name.

**At any depth of escaping** (the structural-JSON-masking PR's review). A command that quotes its
own quotes -- `bash -c "export DB_PASSWORD=\"<v>\""`, `curl -d "{\"api_key\":
...}"` -- sits in a stream-json line one level deeper, as `\\\"`: three
backslashes, then the quote. The first version took exactly one backslash, so
it masked the three and served `<v>` under a count of 1, and both filters
agreed, so the parity test was green over the leak. Both now take a run of
backslashes wherever they took one, and the tests hold both filters equal on
the two-level `bash -c` and `curl -d` lines. The run before the key is bounded
at 15 in Python, because that group is tried at every position of the text; a
longer run still matches, from a later start, with the same output.

**`/logs` masks a JSON line by its structure** (the structural-JSON-masking PR's review). The rule
over the text can only guess where a value ends inside JSON text: a list under
a credential's name served every element after the first, an object served its
strings, and a value holding a space or a backslash served the rest. So a log
line that parses as a JSON document -- every line of claude-code's stream-json
stdout -- is now decoded and masked by `JsonMasker`
(`redaction.redact_lines`): every string decoded, as `/transcript` masks the
same event, and a list or an object under a credential's name masked whole. A
line nothing was masked in is served byte for byte; a masked line is written
back as compact JSON. Lines that are not whole documents -- plain text, a line a
window cut -- keep the rule over their text. `/artifacts/content` and the
checkpoint file view mask a window the same way. The shell filter cannot
decode, so in a terminal the text rule is all there is: a value opened by an
escaped quote stops at its first backslash (the owner's rule), and a list's
later elements are served.

**A list's first element.** The same change lets the value start after a `[`,
so `{"password": ["<v>"]}` masks `<v>` rather than the bracket (the reach
limit the input-masking-screens PR reported). In free text that is still the first element only:
`["a", "b"]` serves `b`, and an object under a credential's name serves its
strings. A line or document the API can decode goes through `JsonMasker`,
which masks either whole -- on `/logs` too, since the structural-JSON-masking PR's review.

`prompt_key` (`string`, `missing`, `other`) says what shape the input has, so
a screen never goes back to the raw document to find out. Under a string
prompt, both panes draw `rest` below it. They draw `full` only when there is no
prompt string, so the prompt is never on screen twice.

The UI reads the copy once per agent, because an input never changes. A copy
that could not be read, or an API that does not serve one, is drawn as that.
The raw input is never drawn in its place. A failed copy is asked for again
with the next poll of the pane that draws it, and the read is Details' own:
it is not part of the drawer's `loadAgentRun`, so a slow copy blanks only the
input blocks.

### Masked everywhere: every route that serves an agent (2026-09-26)

The input-masking-screens PR masked what the screens drew and left `GET /v1/tasks/{id}` serving
the input as submitted, to the tenant that submitted it. The owner closed
that on the deliverables-location change: "The API never serves a credential-shaped string back, even to
the submitter." So `codec.task_to_api`, the one serializer every task route
goes through, serves the input `task_input.TaskMasking` masks, with
`input_redaction_count` beside it. That covers the agent, the agent list, the
create and batch responses, the cancel response, and a workflow read's agents.
A workflow's steps serve their input masked by **their agent's own masker**,
each with its own count (`codec._step_to_api`): the frozen `Workflow` has no
metadata, but every step agent carries the workflow's, so a literal the
workflow's metadata names is masked in `steps[i].input` exactly as in
`tasks[i].input` of the same response. The list route, which reads the step
agents' states anyway, uses the agents it read; a step whose agent the read budget
left unread borrows a sibling's copy of the workflow metadata, and a workflow
none of whose step agents were read serves its step inputs as `null` with
`input_masked_by: "not_read"`. The task document is unchanged: masking is at
read time, and the runner reads what was submitted.

**What else carries the input, and how each is masked** (the structural-JSON-masking PR's review,
which found "nothing serves the raw input" false as first written):

| where | what it held | now |
|---|---|---|
| `last_error`, each attempt's `error`, each event's `detail` | the agent's stderr tail, which echoes whatever the prompt made it run | every string masked by the agent's masker -- the rules and every literal the input and metadata named -- with `last_error_redaction_count`, `error_redaction_count`, `detail_redaction_count`. String by string, never by key: the keys are the platform's (`credential` in a park's detail is which kind of credential, not one). |
| `result_summary` | the agent's own summary text (up to 4,000 characters), its output tails | the same, with `result_summary_redaction_count`. An artifact's `name` and `uri`, a staged input's `filename` and `path`, and ids (`task_input.LOOKUP_KEYS`, in `result_summary` and in an event's `detail`) are masked by `TaskMasking.name`, the function that masks `metadata.input_from` and `metadata.expected_outputs`, and counted. A client matches these exactly, and the text rules would take `eye-tracking-summary.md` for a JWT, so `name` leaves a clean name byte for byte. They were once served as stored, which served a credential-shaped filename, or one carrying a literal the agent named, in clear beside its masked declared copy; the API never serves a credential-shaped string back (owner decision 2026-09-26). Because `name` is deterministic and masks both copies, a masked staged or produced name still equals the masked declared one: mask, then match. The artifact listing (`GET /v1/tasks/{id}/artifacts`) still serves names as stored, because `/artifacts/content` is fetched by that exact name. |
| `repository_url` | a caller-supplied URL, often with the forge token in it | refused at submission when it carries userinfo that can hold a credential (`validation.check_repository_url`, a 422 naming the tenant's git secret as the way to clone a private repository); one stored before is served with the userinfo masked, `repository_url_redaction_count` beside it |
| `input.json` in a checkpoint | the whole input, as the worker wrote it | excluded from every archive, under any label (owner decision 2026-09-27): the worker rewrites it at every attempt's prepare, after the restore, so nothing needs it restored; one in an older archive is served by the checkpoint file view whole, through the agent's masker. The prompt is still in the archive, in the CLI's session transcript: see the paragraph below |
| the runner's `child started` line | the prompt, inside argv | the prompt's length; `/logs` also masks the agent's literals in every window |

**One path still serves it as stored, and the owner has ruled** (2026-09-27): the whole checkpoint archive (`GET /v1/tasks/{id}/checkpoints/
{n}/content`) is served byte for byte and unredacted, to the tenant that owns
the agent (owner decision 2026-09-24). Excluding `input.json` does not close
that. `HOME` is `work/`, so a CLI runner writes its OWN session transcript
there too -- `work/.claude/projects/<cwd>/<session>.jsonl` for Claude Code,
`work/.codex/sessions/.../*.jsonl` for Codex -- and it holds the prompt word
for word, as the transcript's first user message, in every archive. The
owner's choice: keep the transcript in the archive and keep the download byte
for byte, because the tenant downloading it is the same tenant whose prompt
it is. The per-file checkpoint view masks it, one window at a time, the same
as any other text member; only the whole-archive download does not.

An agent's masker is kept per agent (`task_input.masking_for`): the list route
masks every row, the UI reads 200 rows, and `JsonMasker` over a 256 KiB input
measured 57 ms, so a page of large prompts cost about 11 s of CPU on every
refresh. The cache is keyed on the agent and a digest of its input and metadata,
so a changed document is a miss, never a stale answer, and it is bounded by
size (32 MiB) and entries.

The input stays an **object**: `JsonMasker.value()` is the masking `json()`
does, as a JSON value rather than its text, with the same count. A client that
reads `input.prompt` gets the masked prompt. Where two keys of one object mask
to the same text, the second is served as `<masked key> (2)`, because an
object cannot hold a key twice.

A literal the agent named is masked when it comes back as a JSON **number**,
on every route, by one rule: `JsonMasker.number`. An agent that submits
eight or more digits as a string under a credential's name, and whose agent
echoes `{"n": <the same digits>}`, gets the number served as the JSON string `"********"` and counted,
whether it is the number itself, inside a longer one, or `N.0`. Before the number-masking-unification change
the artifact routes masked it through their own copy of the rule,
while `JsonMasker` returned every number untouched, so `/input`, `GET
/v1/tasks/{id}` and `/logs` served the digits in clear: on a log line the
structural walk masked anything else in, `redact_lines` skips its text pass
(owner decision, 2026-09-30), and nothing else looked at a number. Two
copies of one rule had already drifted once; `json_masking` now calls the
same method, and `tests/unit/control_plane/test_learned_number_literal_387.py`
holds the routes to one answer.

The CLI and the MCP tools say `masked N`: `swarm status` ends each line with
it, `swarm result` prints `masked 3  (input 2 · metadata 1)`, `swarm
workflow-status` puts it on each step, and `swarm_status`, `swarm_result`,
`swarm_wait`, `swarm_follow`'s outcome and `swarm_workflow_status` carry
`masked: {input, metadata}`. A count the API did not send is `—` in a terminal
and `null` in JSON, never 0: an older deployment serves the input unmasked, and
0 would say it looked.

**The metadata is masked too** (the owner's "mask it everywhere", 2026-09-26).
Details drew `task.metadata` raw between two masked blocks, and
`TaskCreate.metadata` is caller-supplied. The task's metadata is masked by the
**same masker** as its input, so a literal the metadata names as a credential
is masked in the prompt, and a value the prompt assigns (`DB_PASSWORD=<v>`) is
masked in the metadata. It is served with `metadata_redaction_count` on the
agent, and as `/input`'s `metadata` block (`value`, `redaction_count`,
`platform_keys`). Details draws only that block, with its own `masked N`.

**The keys the platform writes stay readable, and one fact tells them apart.**
`dispatch`, `input_from` and `expected_outputs` (`RESERVED_METADATA_KEYS`) are
refused at submission from every caller, so a value under one of them was
written by `SubmissionService` and by nothing else. They are served exactly as
stored and never counted: the worker, the UI's workflow joins and
`dispatch_of` read them, and a masked filename in `input_from` would be a
staged input nobody can find. Details marks those rows `platform · as stored`.
`unit`, `source` and `origin` are the labels this platform's own CLI, plugin
and scripts write, but they are **not** reserved, so any caller can write them
and nothing tells the platform's value from a caller's. They go through the
masker like every caller key. A label is never credential-shaped, so it is
served as written, and a credential put there is masked. Exempting them by name
would be a place to store a secret the API serves raw.

**What this costs.** Every agent a route serves is masked on the way out: the
list route masks up to a page of inputs, each up to `max_input_bytes`
(256 KiB). The rules are linear on 256 KiB (about 25 ms for the key/value
rule) and at most 256 learned literals are carried, but a page of
large inputs has not been measured on Cloud Run.

**One known difference.** A workflow step's input is masked with the step's
own masker. The frozen `Workflow` has no metadata, so a literal named only in
the agent's caller metadata is masked on the agent and not on the step.

## CPU in Details: peak and mean of the limit, as typed attempt fields

The worker already sampled CPU (`agent_worker.metrics`), but nothing
displayed the figures. The mean existed only after a runner stopped, and the
limit was recorded nowhere.

The HEARTBEAT CPU-reporting change put the figures on HEARTBEAT events, because the frozen `Attempt` had no
CPU fields. `GET /v1/tasks/{id}/attempts?include=usage` read them back with
one descending events read per request. That was the interim path.

**Contract request 15 was accepted on the deliverables-location change (2026-09-25), and it replaces the
interim path.** `Attempt` carries four fields: `cpu_seconds`,
`peak_cpu_cores`, `mean_cpu_cores` and `cpu_limit_cores`. Each is the
attempt's, meaning every runner it started, combined.

* **The worker writes them on its own attempt document**
  (`control.record_cpu_usage`). It writes them with each periodic reading
  while a runner runs, which is every fifth heartbeat, the same cadence as
  the HEARTBEAT event. It writes them again when each runner is reaped, and
  on every exit beside the attempt's spend (`_upload_outputs`, `_cleanup`),
  which covers a runner still alive at a crash or killed at cleanup without
  being reaped. A failed memory-peak write no longer skips the CPU write after
  it: the memory peak is telemetry too, and its failure is logged. A key
  that was not measured is left out, not written as null, because the write
  is a merge and a null would erase an earlier figure. Nothing is written
  when nothing was measured, not even the limit.
* **The limit** is cgroup v2 `cpu.max` when that says anything. Otherwise it
  is the catalogue cpu of the class the container was *sized* with, which is
  the agent's own class and not the profile's. Which of the two supplied it is
  no longer recorded (see below).
* **The HEARTBEAT event is back to what it carried before the HEARTBEAT CPU-reporting change:**
  `elapsed_seconds`, `peak_rss_bytes`, `checkpoints`, the cumulative
  `cpu_seconds` and `cpu_source`. The reconciler's stuck-browser judgement
  (`reconciler.progress`) turns two consecutive `cpu_seconds` into a rate,
  and it is the reason those two stay. The `final` HEARTBEAT that the HEARTBEAT CPU-reporting change emitted
  when a runner was reaped is gone.
* **The API serves the four fields on every attempt row** (`attempt_to_api`),
  with no opt-in, because serving them costs no read the route was not already
  making. `include=usage` is no longer read. `swarm_api.attempt_usage`, the
  events reader, is removed. `attempt_is_over`, which `/answer` also uses,
  moved to `swarm_api.attempt_state`.
* **The attempt document is not fenced** for these writes, like the memory
  peaks beside them. It is the attempt's own document, and the fence guards
  the agent, its lease and its event stream, none of which this touches. The
  tenant-mismatch exit writes nothing.

### When the reading was taken, and where its limit came from (request 26)

The four fields of request 15 carried no time and no limit source, so a live
reading said `age not recorded`, and a limit that was not its class's said
`reported limit`. A worker that had stopped writing an hour ago looked exactly
like one that wrote a second ago. **Contract request 26 was accepted on the deliverables-location change
(2026-09-26)**: `Attempt` carries `cpu_measured_at` and `cpu_limit_source`.

* **The worker dates every write that carries a figure** (`cpu_measured_at`,
  its own clock, stamped in `control.record_cpu_usage`) and sources the limit
  (`cgroup` from the kernel's `cpu.max`, `resource_class` from the catalogue).
  Neither is ever written without a figure beside it. **The periodic reading
  is written even when the figures did not move.** An idle agent's figures
  barely change, and skipping an unchanged write would make its reading age
  as if the worker had stalled. The reap and exit writes still skip an
  unchanged reading, because they add no time anyone reads.
* **The API ages the reading on its own clock**:
  `cpu_reading_age_seconds` is the route's `read_at` minus
  `cpu_measured_at`, clamped at zero for a worker clock that runs ahead. Both
  attempt routes serve `read_at`. The browser-clock-age review's point still holds: an age
  taken from the browser's clock would be a guess drawn as a measurement, so
  the UI never computes one from `cpu_measured_at`.
* **Details says it**: `live reading · 20s ago` in the strip every width
  shows, `last written · 3m ago` for an attempt that ended without a recorded
  finish, and `cgroup limit`, the class's name, or `class limit` beside the
  ceiling, from the typed source.
* **An attempt from before the change** keeps the old words, `age not
  recorded` and `reported limit`, and the legacy heartbeat reader below stays
  (the owner kept it on the deliverables-location change).

### Attempts from before the typed fields

Attempts that ran between the HEARTBEAT CPU-reporting change's deploy to dev (about 23:08 UTC on
2026-09-25) and this change's deploy carry their CPU only on HEARTBEAT
events. A read-only look at dev's Firestore at 23:16 UTC that day visited the
40 newest agents. It found one such agent, `task_49dde08b768b49748588` (mock,
the HEARTBEAT CPU-reporting change's deploy's smoke), with two interim readings, one of them `final`.
Every attempt that runs before this change deploys adds another.

**Attempts from before the HEARTBEAT CPU-reporting change were measured too.** Every HEARTBEAT before the HEARTBEAT CPU-reporting change
carried `cpu_seconds` and `cpu_source`, and no cores. The HEARTBEAT CPU-reporting change's reader drew those
cpu-seconds on main. The input-masking-screens PR's review found that the legacy reader asked for
`peak_cpu_cores` only, so those attempts read `never measured`, with a sentence
saying no heartbeat on the page carried a figure while the page held one.

Their typed fields are null, and "never measured" would be false of both kinds
of attempt. So Details keeps one small legacy reader, `interimReading`, in the
UI. For an attempt whose typed fields carry nothing, it takes the newest
HEARTBEAT of that attempt on the drawer's own event page that carries a
**figure**, and labels it `heartbeat event`. A key with no value does not
count. When that event has no cores, the peak and mean rows draw em dashes, the
mean row keeps the cpu-seconds, and the strip says `cpu-seconds only`. The
reader adds no server read, because the page is already held. The page is the
agent's first 200 events, oldest first, so on a long attempt the newest reading
on it can be an early one. The mark says so, and when the page is full (200
events) and the reading is not the one taken at exit, the strip says
`page full; newer readings may exist`. When no heartbeat on the page carries a
figure the row says `never measured` without claiming anything about events
past the page. When the event read FAILED, the row says `events not read`
with the not-read mark, because nothing can be said about a page nobody read.
The reader does nothing for an attempt the worker wrote typed fields for.

Neither kind of attempt ages out, so the reader stays as long as those attempts
can be opened. The owner can decide to drop it; the cost is that every attempt
from before this change reads `never measured`.

Keeping the server-side reader for those attempts was the alternative. It was
not chosen, because the owner's decision was that the typed fields replace
the path. That reader cost an events query per drawer read. The UI reader
costs nothing, because it reads the page the drawer already holds, and the
price is that it sees only the agent's first 200 events.
