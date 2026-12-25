"""Runner: Claude Code, non-interactive.

The CLI is started in print mode with STREAMED JSON output (one event per line,
`--output-format stream-json --verbose`), in the repository checkout when the
task has one and in the attempt's isolated work directory when it has none,
with HOME the work directory either way and `--model` the Job's `MODEL`.

Its environment is built from scratch by `cliagent.run_cli_agent`, not
inherited. It holds the platform's own values (`PATH`, `HOME`, the locale,
`TERM`, `CI`, `NO_COLOR`, `SWARM_ARTIFACTS_DIR`, `SWARM_WORK_DIR`, and this
runner's `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` and
`CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG`), one provider credential,
and exactly these from the worker's own environment: `TMPDIR`; `HTTPS_PROXY`,
`HTTP_PROXY`, `NO_PROXY` and `NODE_EXTRA_CA_CERTS` when set (the two proxy
URLs registered for redaction, since one can embed a password); and, when set,
the dispatcher's git identity, `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`,
`GIT_COMMITTER_NAME` and `GIT_COMMITTER_EMAIL` (archived pull request 764, `agent_worker.gitidentity`),
which the worker sets from the task so an agent's `git commit` names that
person; the worker's cache variables (`cachedirs.AGENT_CACHE_ENV`:
`UV_CACHE_DIR`, `npm_config_cache`, `PIP_CACHE_DIR`, `TF_PLUGIN_CACHE_DIR`,
`XDG_CACHE_HOME` and their switches, CACHE-SCRATCH), so the agent's tool
caches stay off the workspace volume; `PLAYWRIGHT_BROWSERS_PATH` when the image sets it (the browser
image only, below); and, when the worker set them, the live hand-off's
variables -- `SWARM_HANDOFF`, `SWARM_CDP_ENDPOINT`, `SWARM_BROWSER_UPLOADS`,
and the workspace's Jev judgment backend `SWARM_JEV_BACKEND` with, for an
internal backend, its in-cluster `JEV_API_URL` (JUDGE-SELECT; the jev MCP
server inherits them from the CLI) (`handoff.HANDOFF_ENV`,
`handoff.AGENT_PASSTHROUGH_ENV`; directories, a loopback address, a name and
a cluster address, never a credential). The CLI's environment
is what its Bash tool inherits, so without them `swarm-handoff` found no spool
and the agent had to export `SWARM_HANDOFF` itself (MEASURED 2026-10-13,
task_1f28d5bfa5a14f618f83; LB-POLISH, part of archived issue 1030). On an attempt resumed
after a hand-off park, the worker's summary of the earlier attempts'
hand-offs, `$SWARM_HANDOFF/resumed.md`, follows the caller's prompt
(`resume_summary`; RESUME-PROGRESS), and on an attempt whose proxied browser
has no egress, `$SWARM_HANDOFF/egress.md` says so (`egress_notice`;
EGRESS-GATE), as `$SWARM_HANDOFF/qa-target.md` says why the gate could not
sign the agent in to its QA target (`qa_target_notice`; VQ4-WIRE). Nothing else crosses. The credential is the tenant's secret, or a pool
account's OAuth token when the attempt holds an account, and it is passed in
exactly one variable: `ANTHROPIC_API_KEY` (metered API access) or
`CLAUDE_CODE_OAUTH_TOKEN` (a Claude subscription token from
`claude setup-token`). The tenant's one secret is projected into both, so
`cliagent._credential_env` picks by the value's shape -- the subscription
token's prefix, `_OAUTH_TOKEN_PREFIX`, means the OAuth variable -- and the
other variable is dropped.

About permissions: an interactive permission prompt in a non-interactive
container is a hang, not a safety feature -- nobody is there to answer it, and
the attempt would burn its whole timeout waiting. The real boundary is the
container itself: non-root, read-only root filesystem, dropped capabilities, a
workspace that is deleted afterwards and a NetworkPolicy that denies egress to
every other tenant's namespace. Within that box the agent is allowed to work
without asking, and the deployment can turn that off by setting
CLAUDE_CODE_ARGS.
The checkout is marked trusted in `work/.claude.json` before launch
(`trust_workspace`, WK-TRUST, 2026-10-12), so the repository's own
`.claude/settings.json` applies as it does in a local lane -- its deny rules
included. Nothing beyond what that file grants is added.

WHY stream-json (#184, 2026-09-25). With `--output-format json` the CLI prints
ONE object when it ends and nothing before, so a running claude-code attempt
had nothing for the live tail to show, and the object it did print kept only
the final answer: the reference run (task_73b5f4d9ca3641fbb914) took seven
turns and recorded none of them. `stream-json` prints each event as it happens
-- the init record, every assistant block and tool call, every tool result,
the `rate_limit_event` readings the account pool wants, and the same `result`
event last -- and the CLI requires `--verbose` alongside it in print mode.
`cliagent` already parses a streamed run (`_parse_cli_output` returns the list
of events and `_spend_of` reads the last one that carries spend). The agent's
stdout capture, `claude-code.stdout.log`, is therefore NDJSON, and the worker
publishes its tail every five seconds while the attempt runs.

WHY THE CHECKOUT AND A PINNED MODEL (archived issue 226, owner decisions of 2026-09-26). A
step should behave like the same work run in a local Claude Code lane wherever
the difference is a choice. Locally the CLI starts in the repository and loads
its `CLAUDE.md` by itself; here it started in `work/`, with the checkout at
`./repo`, and read `CLAUDE.md` only when a prompt said to. And no Job set
`MODEL`, so the CLI's own default ran (`claude-sonnet-5`, on the QA task of
that day) instead of the model the operator's lanes run. `MODEL` is now set on
this profile's Job in Terraform (`local.runner_models`), and a caller's
`input.model` is refused (invariant 10). See
`cliagent.agent_working_directory` and docs/agent-output.md.

WHY NO BACKGROUND COMMANDS (owner decision 2026-10-05, lane review W1+G5).
In 3 of 17 implement steps the agent started its test run with
`run_in_background`, ended its turn with "the suite is still running, I'll
report", and the print-mode session ended there: the worker committed a tree
whose tests never finished. Headless, there is no later turn for a background
command to report into. So the CLI is started with background tasks switched
off twice over -- the CLI's own `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS`, and a
PreToolUse hook in a generated `--settings` file (`write_headless_settings`)
that refuses any call asking for `run_in_background` and tells the agent to run
it in the foreground. The hook is the layer that holds when a CLI release
renames or ignores the variable. And when an answer still announces pending
work, `cliagent` resumes the session once to finish (`finish_on_pending`).

WHY REPAIR TURNS (archived issue 624, owner decision 2026-10-05, history I1). About $201 --
14.9% of all spend -- went to agents that finished and then failed a check
they were never shown: an expected output not written, or a credential-shaped
line in the final tree, both checked by the worker only after the agent had
exited. So after the turn ends (and after any finish pass) `cliagent` runs the
same expected-outputs check and the same publish credential scan
(`agent_worker.publish_scan`) against the tree, and when either fails resumes
the session for up to two repair turns, naming each missing file's path or
each flagged `path:line rule` -- never the matched text (`repair_checks`).

WHY A PRE-PUBLISH GATE (SPEED-D1, owner decision 2026-10-14). 0.52 red CI
runs per pull request, and 128 of 150 needed an update from main. After the
repair turns the runner rebases the lane onto the current base through the git
tools (one conflict turn) and runs the repository's own checks on what the
diff touches (one fix turn); what still fails is published with its output in
the pull request body (`agent_worker.prepublish`, `prepublish`).

WHY A BROWSER NOTE ON agent-runtime-browser (contract request 67, owner
2026-10-11). `claude-code-browser` runs this runner on the browser image, so
an agent can render and screenshot pages. The image installs Chromium under
`PLAYWRIGHT_BROWSERS_PATH` (the image's ENV), which the lifecycle hands this
runner; the CLI's environment is built from scratch, so without passing it on
the agent's Playwright looks under `$HOME/.cache/ms-playwright` -- HOME is
`work/` -- and finds no browser. And Chromium's own sandbox cannot start in
the pod (no user namespaces, every capability dropped: the pod is the
isolation, images/agent-runtime-browser/Dockerfile), so an agent that asks for
it fails to launch. When the variable is set, both are handled here: it is
passed on, and one paragraph is added to the prompt saying how to launch.
Keyed on the image's variable, not the profile's name, so it holds on any
profile that runs the browser image and never on agent-runtime-base.

WHY THE LIVE BROWSER IS THE ONLY ONE (BROWSER-ENFORCE, owner decision
2026-10-13, part of archived issue 1030). On task_7cda0d5335f049b4b442 the agent followed the
note above, launched its own headless Chromium, and the person watching the
live browser saw none of its work. So when the live browser exists -- the
dispatcher set `SWARM_CDP_ENDPOINT`, which it does only with the display
sidecar -- four things change, and only then:
  * the agent's `PLAYWRIGHT_BROWSERS_PATH` is `AGENT_BROWSERS_PATH`, a
    directory the image fills with a stub (images/agent-runtime-browser/
    live-browser-only), so any `chromium.launch()` fails with a message
    naming the CDP endpoint. The worker's own value, which the gate and the
    `browser` runner read, is untouched;
  * the Playwright MCP server is registered with `--cdp-endpoint`
    (`write_mcp_config`), so the agent's browser_* tools drive the live
    browser and the tabs they open are the console's;
  * the note says so, and names `swarm_browser.live()` for Python;
  * dev-browser (DEVB-INSTALL) gets its state directory under `work/`
    (`DEV_BROWSER_HOME`) and the stub as its Chrome, and the note gains one
    paragraph naming it as an alternative to the browser_* tools.
And on the browser image the CLI's PATH puts `VENV_BIN` first, so the agent's
`python` is the one with Playwright and the helper. Without the endpoint the
browser image behaves as before: the real browsers and the headless note.

A TEST PROCESS MAY LAUNCH ITS OWN CHROMIUM (PW-TESTRUNNER, the owner 2026-10-24,
"Test-runner exception on browser"; part of #2253). With the stub above, a
repository's own `npx playwright test` could not launch the headless Chromium
it needs, and the image's browsers directory is read-only, so the revision its
`@playwright/test` pins had nowhere to go (task_2791f0996eab4f958252). So on
the browser image, live browser or not, the runner makes a writable directory,
`<XDG_CACHE_HOME>/swarm-test-browsers` (`prepare_test_browsers`), seeded with
links to the image's revisions, and names it to the agent as
`SWARM_TEST_BROWSERS_PATH`. The image's `swarm-test-browsers <command>` runs
that ONE command with `PLAYWRIGHT_BROWSERS_PATH` pointed there; the agent's
own default stays the stub, so its scripts, the browser_* tools and
dev-browser are unchanged, and the note says the command is for test suites
only. In the attempt's cache, not `work/`: a revision is ~170 MB, which a
checkpoint (capped at 2 GiB) would carry and the 5 GiB GKE workspace volume
would count; the cache is never checkpointed, is its own disk on GKE and
counts in the workspace tmpfs on Cloud Run, and is emptied each attempt, so a
resumed attempt downloads the revision again. Named so that Playwright never
finds it by itself (its default is `ms-playwright`): only a process pointed
at it launches from it. No size is refused.

THE GIT TOOLS (docs/runner-git-tools.md §1.3, lane G6). When the worker
offers the attempt the runner git tools it sets `SWARM_GIT`, the spool, and
only then: this runner names the `swarm-git` shim (`agent_worker.gitmcp`) in
`--mcp-config`. With the live browser too, both servers go in ONE config file
(`write_mcp_config`), because the CLI takes the servers of one `--mcp-config`
and a second flag is a second reading of the same option. The shim holds
nothing: no token, no key, no network. It writes requests the worker answers.

THE SEARCH TOOL (docs/search-tool.md, lane SEARCH-TOOL, part of archived issue 1030). When
the worker offers the attempt the search tool it sets `SWARM_SEARCH`, the
spool, and only then -- swarm-api's SEARCH_TOOL_ENABLED on, a live-browser
profile, a registered attempt key: this runner names the `swarm-search` shim
(`agent_worker.searchmcp`) in the same `--mcp-config`, and the live-browser
note gains `LIVE_BROWSER_SEARCH_NOTE`. With the flag off the note says nothing
about a search tool, because an agent told to use a tool it does not have
loses turns looking for it.

THE GRAPH TOOLS (docs/design/context-quality.md §4.4, lane CTXQ-S). When the
worker staged the repository's graph snapshot (`graphstage.prepare`, decided
by the stored setting, never the caller) it sets `SWARM_GRAPH_SNAPSHOT`, and
only then this runner names `swarm-graph` (`agent_worker.graphmcp`) in the
same `--mcp-config`. When the setting asked for context and none could be
staged it sets `SWARM_GRAPH_UNSTAGED` instead, and the prompt gains one line
saying so. The server reads only the staged directory: no network, no key.

SERVED INSTEAD OF STAGED (docs/design/graph-service.md §4.2, lane GS-WORKER).
When the workspace's stored `graph_delivery` is `service` and the worker's
pin, ticket and probe all held, it sets `SWARM_GRAPH_PIN` and
`SWARM_GRAPH_TICKET_FILE` instead of the snapshot, and `swarm-graph` is the
pod's shim (`graphstage.shim_argv`), under the same name and with the same
tools. The service URL is the worker's `SWARM_GRAPH_URL`, written into the
server entry's `env`, never an argument. claude-code-browser runs this same
module, so its `--mcp-config` carries the shim beside the live browser's
servers.

THE JEV GATE (JEV-RUNNER + BSTATUS-API + JUDGE-SELECT, part of archived issue 1030). The
`jev` MCP server is registered when BOTH hold. (a) The task's `browser_tool`
allows it: `jev` or `auto` (`browser_tools.choose`; never `playwright` or
`dev-browser`). (b) The workspace's judgment backend `SWARM_JEV_BACKEND` can
run it (`_jev_backend_key`): `internal-jev` / `internal-laya` need NO
TypeSafe key and no key file is ever written (the entry is the wrapper
itself), but they need the route: `JEV_API_URL`, which the dispatcher sends
only while the tailnet egress is on. Without it the wrapper refuses to
start, so the server is NOT registered and the note says why (`no_route`;
JEV-OFF, archived issue 1345: measured 2026-10-15, a registered server failed and the
agent fell back to Playwright with nothing said); `typesafe`, or
unset on an old pod, needs the worker's key file (`SWARM_JEV_KEY_FILE`, a
0600 file in `private/`, never the key; `agent_worker.jevkey`). For a key
file the entry's command is `jev_launch.py`, which reads it and execs the
wrapper with TYPESAFE_API_KEY in that process's environment only: the key is
in neither the MCP config nor the CLI's environment. A binary missing from
the image skips the registration (`not_installed`, and `jev_unavailable` is
logged); the file is removed when the agent has finished. jev-browser sends
page text and labels to TypeSafe (api.typesafe.ai) only on the `typesafe`
backend, which the owner accepted.

THE CALLER'S MCP SERVERS (docs/design/registered-mcp-servers.md §4.7,
lane MCP-RUNNERS, part of archived issue 1433). When the worker attached the servers the
task's signed input names and serves its relay (`agent_worker.mcp_relay`), it
sets `SWARM_MCP_RELAY`, the path of a 0600 file in `private/`, and only then:
each server is written into the same `--mcp-config` as an `http` entry whose
URL is the relay's loopback path and whose one header is the per-attempt
LOCAL token (`write_mcp_config`), and the prompt gains one line per server
(`mcp_servers_note`). The caller's credential is never in that file, this
process or the CLI's environment: the relay adds it on the way out. The
config is in `work/`, which checkpoints carry, and that is deliberate: a
loopback URL and a token nothing outside this pod can reach and nothing after
this attempt accepts (§4.7 step 5). Measured against the pinned 2.1.283 with
a loopback fake: the entry is accepted, the server's tools reach the model
as `mcp__<name>__<tool>`, and
the repository's own `.mcp.json` IS loaded under `--print` (no
`--strict-mcp-config` here), with this config's server winning a name both
declare. While SWARM_MCP_SERVERS is off no task names a server, nothing is
attached, and nothing here changes.

WHY BASH STDIN IS /dev/null (archived issue 750, owner decision 2026-10-06). A Bash command
that read stdin with nothing attached sat until the Bash timeout killed it:
the CLI adds `< /dev/null` itself only to a command with no heredoc and no `<`
redirect. A second PreToolUse hook in the same settings file
(`stdin_hook.py`, shipped in this package) wraps each Bash command so its
outer stdin is /dev/null, leaving pipes and redirects inside it alone.

WHY A RELATED-TESTS NOTE (RELATED-TESTS, part of archived issue 1694, owner decision
2026-10-20). Agents ran whole test suites and lost hours: measured 2026-10-19
to 20, 36 vitest runs with no file filter at about 22 min each (2.05 h), 8
pytest runs over whole tests/unit directories (0.73 h), and both out-of-memory
kills came from four vitest shards started in the background. So when the
checkout carries `scripts/related-tests.sh` the prompt gains the standing rule
(`RELATED_TESTS_NOTE`): run the related tests through that script, never
vitest without file arguments, never pytest over a whole directory or with
`-n auto` across the suite, never parallel shards or background batches
polled with sleep. Keyed on the script being in the checkout, so another
tenant's repository is never told to run a script it does not have. The note
once ended "run `scripts/changed-guards.sh` once at the end"; since the owner's
decision of 2026-11-01 (archived issue 2981) it says the opposite: this runner has the
pre-publish gate (`prepublish=True`), which runs that script after the turn
and hands back what fails, and on a large patch the agent's own run hit its
10-minute command limit (about ten minutes a step) only for the gate to run
the same guards again.

WHY A SCRATCH NOTE (archived issue 2436). task_73850f24085447368991 was evicted twice
with `EmptyDir volume "tmp" exceeds 3Gi`: its agent wrote a Postgres data dir,
test logs and Chromium's libraries to a literal /tmp while TMPDIR pointed at
the 20 GiB cache volume. Every repository step's prompt gains
`cachedirs.scratch_note` (`scratch_note_for`): big scratch data under $TMPDIR,
never a literal /tmp or the workspace. Where the worker put
PLAYWRIGHT_BROWSERS_PATH under the cache (an image with no browser), this
runner hands that path to the agent itself, and never reads it as an image's
browser (`cachedirs.image_browsers_path`).

WHY LANE CAPS (TOKEN-A, archived issue 2524 items 6 and 8, the owner 2026-10-27). A token
analysis of 2026-10-20..27 (wf_9a256dde8d174201947c) found 97% of the pool's
tokens were cache reads: the same long context re-read on every turn. What
sits in that context is capped here. The repository's own `swarmcloud` MCP
server (`.mcp.json`) is not loaded (`disabledMcpjsonServers`): no lane in the
sample called it and its ~100 tool schemas were in every prefix. A Bash
result is capped at about 12,000 characters (`BASH_MAX_OUTPUT_LENGTH`). A
second `scripts/changed-guards.sh` on a tree nothing has changed since the
last one is warned, never blocked (`guards_repeat_hook.py`). And the prompt
gains one line (`exploration_note`): the graph's `search` and `call_graph`
before a `grep -rn` across the tree, and broad exploration sent to a sonnet
or haiku child, each clause only when the attempt has that tool.

LIGHTPANDA (docs/design/lightpanda-runtime.md §6.2, contract request 127).
On `claude-code-lightpanda` (SWARM_RUNNER_PROFILE, which the worker sets) this
runner starts and supervises `lightpanda serve` on 127.0.0.1:9223 under
`env -i`, sets SWARM_LIGHTPANDA_CDP and never SWARM_CDP_ENDPOINT, registers the
`lightpanda` MCP server and no `playwright` one, denies three of its tools and
adds `lightpanda.lightpanda_note` to the prompt. There is no live view, so no
`browser.json`. Checkpointing and fencing are this runner's, unchanged: the
child starts inside `body`, after the worker's fencing check, and stops with
it (`agent_worker.lightpanda`).
"""

from __future__ import annotations

import dataclasses
import json
import os
import shlex
import shutil
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Mapping

from swarm_common.models import (
    MCP_SERVER_NAME as REGISTERED_MCP_SERVER_NAME,
    RESERVED_MCP_SERVER_NAMES,
    RESERVED_MCP_SERVER_PREFIX,
)
from swarm_rollup.agentimage import QA_TOOL_MODULE, VENV_BIN, VENV_PYTHON, runs_qa_tool

from .. import browser_tools, graphstage, lightpanda, stepservers
from ..graphmcp import lookup as graph_lookup
from ..graphmcp import lookup_hooks as graph_hooks
from ..graphmcp.tools import LOOKUP_OPS
from . import graph_hint_hook
from ..budget import NOTE_ENV as BUDGET_NOTE_ENV
from ..scratchusage import SCRATCH_NOTE_ENV
from ..cachedirs import image_browsers_path, scratch_note
from ..children import CHILDREN_ENV, SCREEN_REVIEW_GUIDE_NAME, git_shim_argv, search_shim_argv
from ..mcp_attach import MAX_SERVERS as MAX_MCP_SERVERS
from ..mcp_attach import RELAY_ENV as MCP_RELAY_ENV
from ..mcp_relay import LOOPBACK as MCP_RELAY_HOST
from ..mcp_relay import PATH_PREFIX as MCP_RELAY_PATH
from ..gitmcp.server import SERVER_NAME as GIT_MCP_SERVER_NAME
from ..gitmcp.server import SPOOL_ENV as GIT_SPOOL_ENV
from ..searchmcp.server import SERVER_NAME as SEARCH_MCP_SERVER_NAME
from ..searchmcp.server import SPOOL_ENV as SEARCH_SPOOL_ENV
from ..statemcp.server import SERVER_NAME as STATE_MCP_SERVER_NAME
from ..statemcp.server import SPOOL_ENV as STATE_SPOOL_ENV
from ..statemcp.server import shim_argv as state_shim_argv
from ..handoff import AGENT_PASSTHROUGH_ENV, EGRESS_NOTICE_NAME, HANDOFF_ENV, RESUME_NAME
from ..jevkey import BACKEND_ENV as JEV_BACKEND_ENV
from ..jevkey import INTERNAL_BACKENDS as JEV_INTERNAL_BACKENDS
from ..jevkey import KEY_FILE_ENV as JEV_KEY_FILE_ENV
from ..judge.attempt import CONFIG_ENV as JUDGE_CONFIG_ENV
from ..judge.mcp import SERVER_NAME as JEV_DECIDE_SERVER_NAME
from ..judge.mcp import TOOL_NAME as JEV_DECIDE_TOOL
from ..judge.register import server_entry as jev_decide_entry
from ..logs import StructuredLogger
from ..qa_identity import NOTICE_NAME as _QA_NOTICE_NAME
from ..qa_identity import requested as qa_identity_requested
from ..qa_target import NOTICE_NAME as QA_TARGET_NOTICE_NAME
from .base import RunnerContext, RunnerFailure, run_runner
from ..livegate.presets import PRESETS as DEVICE_PRESETS
from . import ceiling, question_bridge
from .cliagent import (
    CliAgentSpec,
    agent_working_directory,
    ceiling_state_file,
    cli_stream_files,
    run_cli_agent,
)

#: The CLI's documented switch for every background-task feature: the Bash and
#: subagent `run_in_background` parameter, auto-backgrounding and Ctrl+B.
NO_BACKGROUND_ENV = "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"

#: The CLI's own way of saying that continuing a session under another account
#: is intended. From 2.1.341 (and 2.1.348 for a plan chat continued on a Console
#: key) `claude -p` stops before continuing a session another account or API
#: key started, unless given `--allow-account-switch` or this variable. The
#: worker does exactly that on purpose: the swap at a turn boundary resumes the
#: session on the account the quota broker moved the attempt to, and the
#: finish, wrap-up, repair, pre-publish, answered-question and next-attempt
#: resumes may all run on an account other than the session's first. That
#: rotation is the platform's own, within the pool accounts the task's tenant
#: may use; this switch changes nothing about which account an attempt is
#: given. The variable, not the flag: a release before 2.1.341 ignores an
#: unknown variable but refuses an unknown flag, and the worker does not know
#: the image's CLI version when it builds argv. A platform constant in the
#: runner's `extra_env`, never read from the environment or a caller.
ACCOUNT_SWITCH_ENV = "CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG"

#: Where the generated settings and hook live: in the attempt's `work/`, which
#: is HOME, never in the checkout (the harvest's patch) nor in `artifacts/`.
SETTINGS_DIR_NAME = ".swarm-claude-code"

#: The tools whose calls can ask to run in the background.
_BACKGROUND_TOOLS = "Bash|Task|Agent"

#: The PreToolUse hook that runs every Bash command with its outer stdin from
#: /dev/null (archived issue 750; the why is in its docstring). Unlike the background
#: refusal it is not generated into `work/`: it ships in this package and is
#: named by absolute path, so an agent cannot edit the copy a later attempt
#: runs, and it is the file the tests run.
STDIN_HOOK_NAME = "stdin_hook.py"
STDIN_HOOK = Path(__file__).resolve().parent / STDIN_HOOK_NAME
#: The PostToolUse hook that puts the gate's CAPTCHA hand-off into the agent's
#: next tool result (CAPTCHA-HANDOFF-2; the why is in its docstring). Shipped
#: and named by absolute path, as the stdin hook is.
GATE_WAIT_HOOK_NAME = "gate_wait_hook.py"
GATE_WAIT_HOOK = Path(__file__).resolve().parent / GATE_WAIT_HOOK_NAME
#: The budget's 80% note (archived issue 2459), handed to the agent once by a PostToolUse
#: hook: the one way text reaches a headless run mid-turn. Registered only
#: when the worker named a note file (`agent_worker.budget.NOTE_ENV`).
BUDGET_NOTE_HOOK = Path(__file__).resolve().parent / "budget_note_hook.py"
#: The PreToolUse hook that warns a second `scripts/changed-guards.sh` on a
#: tree nothing has changed since the last one (module docstring, LANE CAPS).
#: Shipped and named by absolute path, as the stdin hook is; its state is a
#: file beside the settings, reset each time the settings are written.
GUARDS_REPEAT_HOOK = Path(__file__).resolve().parent / "guards_repeat_hook.py"
GUARDS_STATE_NAME = "guards-state.json"
#: The PreToolUse hook of the `skill` graph shape: the grep nudge and the
#: subagent line (SKILL-ON-DEMAND; the why is in its docstring). Its state,
#: the names already hinted, beside the settings file.
GRAPH_HINT_HOOK = Path(__file__).resolve().parent / "graph_hint_hook.py"
GRAPH_HINT_STATE_NAME = "graph-hint-state.json"
#: The PreToolUse hooks of the `terse-hooks` shape: the code index's answer
#: attached to a grep for an identifier and an outline to a whole-file read of
#: a large file (`graphmcp.lookup_hooks`, the why is there). Its state, the
#: names and files already answered and the per-step counts, beside the
#: settings file (`graph_hooks.STATE_NAME`).
GRAPH_LOOKUP_HOOK = Path(__file__).resolve().parent / "graph_lookup_hook.py"
#: The CLI's own backstop on the hook process: the hook drops any answer past
#: `graph_hooks.HOOK_SECONDS` (2 s) itself; this only covers an
#: interpreter that hangs before it starts, and fails open.
GRAPH_LOOKUP_HOOK_TIMEOUT = 5
#: The repository `.mcp.json` servers a lane does not load (LANE CAPS).
REPO_MCP_SERVERS_OFF = ("swarmcloud",)
#: The most characters of one Bash result the CLI keeps (LANE CAPS). A
#: string, as the settings' env is.
BASH_MAX_OUTPUT = "12000"

#: Where agent-runtime-browser installed Chromium (its Dockerfile's ENV). Set
#: only in that image; the lifecycle passes it to this runner by name.
BROWSERS_PATH_ENV = "PLAYWRIGHT_BROWSERS_PATH"

#: What an agent on the browser image is told, once, after its prompt. The
#: launch flags are the ones the image's own build check launches with.
BROWSER_NOTE = (
    "A headless Chromium is installed for Playwright in this environment "
    "(Python: `from playwright.sync_api import sync_playwright`). Launch it "
    "with `p.chromium.launch(headless=True, channel=\"chromium\", "
    "chromium_sandbox=False, args=[\"--no-zygote\"])`: the image has the full "
    "Chromium only, and its own sandbox cannot start in this "
    "container, which is itself the sandbox. Save screenshots and other "
    "captures under $SWARM_ARTIFACTS_DIR so they are uploaded."
)

#: The helper whose presence in the checkout turns the note below on.
RELATED_TESTS_SCRIPT = "scripts/related-tests.sh"

#: The standing test rule, once, after the prompt (module docstring). The ONE
#: place a first message says which tests to run (ONE-PLACE, 2026-11-03: the
#: rule was said four times); the background-and-sleep rule is the time-limit
#: line's (`cliagent.time_limit_line`), not restated here.
RELATED_TESTS_NOTE = (
    "Run tests narrowly: only the tests related to what you change. "
    "`scripts/related-tests.sh` prints the related test files and the runs of "
    "named files that test them; `scripts/related-tests.sh --run` runs those "
    "one after another in the foreground. You must never run vitest without "
    "file arguments, never run pytest over a whole directory or with `-n auto` "
    "across the suite, and never start parallel test shards: whole-suite runs "
    "cost lanes hours and parallel shards are what ran containers out of "
    "memory. Do not run "
    "scripts/changed-guards.sh yourself: the worker's pre-publish gate runs it "
    "after your turn and hands you back what fails, to fix in a further turn; "
    "CI runs everything else."
)

#: Where to explore first (LANE CAPS, archived issue 2524 item 8), once, after the prompt;
#: each clause only when the attempt has the tool it names (`exploration_note`).
EXPLORATION_GRAPH_CLAUSE = (
    "use the swarm-graph `search` and `call_graph` tools before a `grep -rn` "
    "across the tree"
)
#: The children clause names no path: the child path's own line
#: (`children.prompt_line`) names it, once (ONE-PLACE, 2026-11-03).
EXPLORATION_CHILDREN_CLAUSE = (
    "send broad exploration to a child task with `model_class` \"sonnet\" or "
    "\"haiku\" rather than reading the tree yourself"
)

#: When a sub-agent (the CLI's Agent tool) is worth starting (the owner's
#: "Shorter sessions" plan, wave 3): a read of 30 days of task records on
#: 2026-11-23 put sub-agent spend at about 15% of recorded cost. A standing
#: paragraph, so it rides the system prompt once per session. It steers and
#: caps nothing: a cap is decided on the scorecard's measure
#: (scripts/lib/scorecard.py `subagent_share_by_role`).
SUBAGENT_NOTE = (
    "Sub-agents: start one for a broad search across many files or for "
    "independent work whose full output you do not need, only its conclusion. "
    "Do it yourself instead for a lookup of a known target, a handful of tool "
    "calls or a check you could run yourself: there a sub-agent costs more than "
    "it saves. When you start one, brief it with the goal and what you have "
    "already ruled out."
)

#: AGENTS-USE-TOOLS (owner's choice, 2026-11-02; part of archived issue 2688). The first
#: experiment batch offered `swarm-graph` in all 42 steps with code
#: intelligence on and no agent called it: its tools sat behind the CLI's
#: tool search and nothing said when to use them. Now its `--mcp-config`
#: entry carries `alwaysLoad` (`ALWAYS_LOAD`) and the prompt this line, only
#: when the graph is registered.
GRAPH_FIRST_NOTE = (
    "Code graph: the swarm-graph tools are loaded for this task and answer "
    "who calls a function, where a symbol is defined and what a change touches "
    "(callers, tests, docs) better than a text search: use them first for those "
    "questions (`search`, `call_graph`, `impact`, `tests_for`)."
)
#: Claude Code's per-server `--mcp-config` field: "all tools from this server
#: are always included in the prompt and never deferred behind tool search"
#: (the CLI's schema, 2.1.283). Set on the servers a step is told to use
#: first: swarm-graph, jev-browser and swarm-jev.
ALWAYS_LOAD = "alwaysLoad"
#: The agent's own `jev_decide` (`judge/mcp.py`), registered only on a step
#: whose workspace opted in to Jev judgments (`judge.attempt.CONFIG_ENV`).
JEV_DECIDE_NOTE = (
    f"Jev decision: the `{JEV_DECIDE_TOOL}` tool is loaded for this task: for a "
    "judgement call (which option fits, whether something meets criteria), ask it "
    "typed questions first and weigh its advisory answer; it shares this task's "
    "Jev budget, and credential-shaped text is removed before anything is sent."
)

#: AGENTS-USE-TOOLS-WHEN (part of archived issue 2688). Experiment batch two was stopped on
#: 2 November 2026: graph-on build steps called the graph 1, 0, 0, 0, 0 and 0
#: times against 200-560 built-in calls, and Jev-on steps never called
#: `jev_decide`. Their transcripts show both servers `connected` and their
#: tools listed: loaded, not chosen. The one line naming them sat after the
#: whole brief while CLAUDE.md, in the system context, says "`grep -n` or
#: `rg` first", and nothing named a moment for either tool. So the moments go
#: in `--append-system-prompt` (`system_note`), at CLAUDE.md's weight and in
#: every session of the attempt -- a resumed one, and a fresh one after a
#: context handoff whose prompt is only the handoff -- and only when the
#: switch is on. Each names where the tool beats grep or a solo call, and
#: when to skip it, so no call is forced where it adds nothing.
GRAPH_SYSTEM_NOTE = (
    "Code intelligence is on for this step: the swarm-graph tools hold this "
    "repository's symbols, call edges, covering tests and history. A text search "
    "misses calls through imports, aliases and methods and cannot tell a call from "
    "a mention, so use the graph at these three moments:\n"
    "1. Before you edit an existing function, class or file, call `context` on the "
    "symbol (callers, callees and covering tests in one call) or `impact` on the "
    "file: those callers are what your change must keep working.\n"
    "2. Before you run tests, call `tests_for` with the files you changed (`files`, "
    "repo-relative paths) and run what it lists beside the tests you chose.\n"
    "3. Before you finish, call `impact` on each existing file you changed and "
    "check every caller it lists still holds.\n"
    "Skip them for a file you created in this step and for a docs-only change. A "
    "row marked `stale` is on a path changed since the index, and zero callers or "
    "tests is unknown, not none: then grep. A repository rule to grep first and "
    "read big files by window is about reading files; it is not a reason to skip "
    "these calls."
)
JEV_SYSTEM_NOTE = (
    f"Jev is on for this step: the `{JEV_DECIDE_TOOL}` tool gives an independent "
    "second judgement on a state you pass. Call it where you would otherwise "
    "decide alone:\n"
    "1. a choice the brief leaves open between designs, wordings or approaches: "
    "ask which option fits, with the options as criteria;\n"
    "2. before you finish, the acceptance check: ask whether each requirement the "
    "brief states is met, giving your evidence for each;\n"
    "3. when a test or check fails and it is unclear whether the code or the test "
    "is wrong.\n"
    "Do not call it for a fact you can check yourself. Its answer is advisory: "
    "weigh it. It shares this task's Jev budget, and credential-shaped text is "
    "removed before anything is sent."
)
#: The CLI flag carrying `system_note` (Claude Code 2.1.283: "Append a custom
#: system prompt to the default system prompt", print mode included).
APPEND_SYSTEM_PROMPT_FLAG = "--append-system-prompt"


#: SKILL-ON-DEMAND (the owner's pick of 3 November 2026, "Skill on demand,
#: with a nudge"; part of archived issue 2688). Batch one deferred the ten graph tools
#: behind tool search: 0 calls in 45 steps. Batch two loaded them on every
#: turn, about 1,900 tokens, for 2 calls in 12 steps, the first an ambiguity
#: error after which that agent never came back; subagents, a third to two
#: thirds of all calls, were never told. So a step's graph takes one of two
#: SHAPES, chosen by the workflow switch `graph_shape` (`graphstage
#: .shape_of`), `skill` unless it says otherwise:
#:
#:   skill  the code-graph skill (`write_graph_skill`): its description,
#:          about 100 tokens, names the three moments it pays off; its body,
#:          read only when invoked, gives the one `slice` query, the only
#:          tool the server lists, deferred like any other until asked for.
#:          A PreToolUse hook nudges a grep for an identifier and passes the
#:          skill's line on to every subagent prompt (`graph_hint_hook.py`).
#:   tools  batch two exactly: the ten tools loaded (`ALWAYS_LOAD`),
#:          `GRAPH_FIRST_NOTE` and `GRAPH_SYSTEM_NOTE`, for the comparison.
#:   terse  (2026-12-06) no skill and no swarm-graph server, so no schema:
#:          the shell command `swarm-lookup` (`graphmcp.lookup`) on the
#:          agent's PATH, over the same handlers and the same delivery (the
#:          staged snapshot, or the service with this step's ticket), named in
#:          `GRAPH_TERSE_SYSTEM_NOTE`; the hint hook names the command. WHY:
#:          measured here, steps with the graph called it in 62 of 903 cases
#:          while text searches were 53-71% of build-step tool calls; agents
#:          work in the shell, so the graph meets them there. Only a workflow
#:          that sets the switch gets it.
#:   terse-hooks  (2026-12-06) everything `terse` does, plus the code
#:          index's answer attached to a grep for one identifier and an
#:          outline to a whole-file read of a large indexed file
#:          (`GRAPH_LOOKUP_HOOK`, `graphmcp.lookup_hooks`): a command the agent
#:          must remember to run is still skipped. Its own value, so lookups
#:          alone and lookups plus hooks are separate arms; off by default.
GRAPH_SHAPE_SKILL = graphstage.SHAPE_SKILL
GRAPH_SHAPE_TOOLS = graphstage.SHAPE_TOOLS
GRAPH_SHAPE_TERSE = graphstage.SHAPE_TERSE
GRAPH_SHAPE_TERSE_HOOKS = graphstage.SHAPE_TERSE_HOOKS
#: The skill's directory under the CLI's HOME (`work/`, cliagent): the CLI
#: reads a personal skill from `~/.claude/skills/<name>/SKILL.md`. Never the
#: checkout, so nothing of it reaches a commit.
GRAPH_SKILL_NAME = "code-graph"
GRAPH_SKILL_DIR = Path(".claude") / "skills" / GRAPH_SKILL_NAME
#: The MCP name of the slice tool: server `swarm-graph`, tool `slice`.
GRAPH_SLICE_TOOL = f"mcp__{graphstage.SERVER_NAME}__slice"
#: The description is what the session pays for on every turn: the three
#: moments, nothing about how (the body says how).
GRAPH_SKILL_DESCRIPTION = (
    "This repository's code graph in one query. Use it before changing an "
    "existing function (who calls it), before finishing (which tests cover the "
    "files you changed) and when a change spans modules (what it touches); it "
    "sees calls through imports and methods that grep misses."
)
GRAPH_SKILL_BODY = f"""\
# Code graph

One tool answers: `{GRAPH_SLICE_TOOL}`. It is deferred: load it once with the
ToolSearch tool, query `select:{GRAPH_SLICE_TOOL}`, then call it.

Arguments: `files` (repo-relative paths) and/or `symbols` (a name or an id
`path#name`), `depth` 1-3 hops (default 1), `include` any of `callers`,
`callees`, `tests`, `docs` (default callers and tests). The answer is one JSON
page of at most 4 KiB; pass its `next_cursor` back as `cursor` for the next.

When:
1. Before changing an existing function or class: `{{"symbols": ["name"]}}`.
   Every caller listed must keep working after your change.
2. Before finishing: `{{"files": [<each existing file you changed>],
   "include": ["tests"]}}`, and run the tests it lists beside your own.
3. A change across modules: `{{"files": [...], "depth": 2,
   "include": ["callers", "callees", "docs"]}}` for what it touches.

Reading it: a name several symbols share answers the best match and lists the
rest under `also_matched`: pass the id you meant to ask again. A row marked
`stale` is on a path changed since the index. Zero callers or tests is
UNKNOWN, not none: then grep. Skip it for a file you created in this step.

When you write a prompt for a subagent, tell it the code graph is there and
that this skill answers callers and covering tests.
"""
#: The `skill` shape's system-prompt line: CLAUDE.md, in the same system
#: context, says grep first; this says when the skill is the better first move.
GRAPH_SKILL_SYSTEM_NOTE = (
    f"Code intelligence is on for this step: invoke the `{GRAPH_SKILL_NAME}` skill "
    "before changing an existing function, before finishing and when a change "
    "spans modules. A rule to grep first is about reading files, not a reason to "
    "skip it."
)
#: The exploration line's clause in the `skill` shape (`exploration_note`).
EXPLORATION_SKILL_CLAUSE = (
    f"invoke the `{GRAPH_SKILL_NAME}` skill before a `grep -rn` for a symbol "
    "across the tree"
)
#: The lookup line's tool in the `skill` shape (`graph_lookup_line`).
GRAPH_LOOKUP_SKILL = f"invoke the `{GRAPH_SKILL_NAME}` skill"
#: The `terse` shape's one system line: the command, and when it pays.
GRAPH_TERSE_SYSTEM_NOTE = (
    f"Code graph: the shell command `{graph_lookup.COMMAND}` answers from this "
    f"repository's code graph (`{graph_lookup.COMMAND} --help`); run `"
    f"{graph_lookup.COMMAND} callers NAME` or `def NAME` before grepping for an "
    f"identifier, and `{graph_lookup.COMMAND} outline FILE` or `section FILE NAME` "
    "before opening a large file."
)
#: The exploration line's clause and the lookup line's tool in that shape.
EXPLORATION_TERSE_CLAUSE = f"run `{graph_lookup.COMMAND}` before a `grep -rn` for a symbol"
GRAPH_LOOKUP_TERSE = f"run `{graph_lookup.COMMAND}`"


def graph_lookup_line(payload: Mapping[str, Any], work_dir: Path, *,
                      shape: str) -> str | None:
    """The one brief line naming the graph's lookup for an implement, review
    or fix step (`contextpack.lookup_line`, the owner's pick of 6 November 2026),
    in this shape's words, or None. Called only for a step with the graph."""
    from .. import contextpack  # lazy, as `run_cli_agent` imports it

    tool = {GRAPH_SHAPE_SKILL: GRAPH_LOOKUP_SKILL,
            GRAPH_SHAPE_TERSE: GRAPH_LOOKUP_TERSE}.get(shape, contextpack.GRAPH_LOOKUP_TOOL)
    return contextpack.lookup_line(payload, work_dir, tool=tool)


def graph_shape(environ: Mapping[str, str]) -> str:
    """The step's graph shape from the worker (`graphstage.SHAPE_ENV`):
    `tools`, `terse` or `terse-hooks` only when it says so, else `skill`, the
    owner's pick."""
    value = (environ.get(graphstage.SHAPE_ENV) or "").strip()
    return (value if value in (GRAPH_SHAPE_TOOLS, *graphstage.TERSE_SHAPES)
            else GRAPH_SHAPE_SKILL)


def write_graph_skill(home: Path, *, on: bool) -> Path | None:
    """Write the code-graph skill under `home` when `on`, else remove what an
    earlier attempt left there (`work/` travels in checkpoints); return the
    SKILL.md written, or None."""
    directory = home / GRAPH_SKILL_DIR
    if directory.is_symlink() or directory.is_file():
        directory.unlink()
    elif directory.exists():
        for child in directory.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
        directory.rmdir()
    if not on:
        return None
    for parent in (home / ".claude", home / ".claude" / "skills"):
        if parent.is_symlink():
            parent.unlink()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "SKILL.md"
    _write_private(path, f"---\nname: {GRAPH_SKILL_NAME}\ndescription: "
                         f"{GRAPH_SKILL_DESCRIPTION}\n---\n\n{GRAPH_SKILL_BODY}")
    return path


def system_note(*, graph: bool, jev: bool, shape: str = GRAPH_SHAPE_TOOLS) -> str | None:
    """The system-prompt block for the switched-on tools, or None with both off.
    The graph's block is its `shape`'s: the moments for the loaded tools, the
    one line for the skill."""
    graph_note = {GRAPH_SHAPE_SKILL: GRAPH_SKILL_SYSTEM_NOTE,
                  GRAPH_SHAPE_TERSE: GRAPH_TERSE_SYSTEM_NOTE}.get(shape, GRAPH_SYSTEM_NOTE)
    blocks = [note for on, note in ((graph, graph_note), (jev, JEV_SYSTEM_NOTE)) if on]
    return "\n\n".join(blocks) or None

#: Set by the dispatcher on the worker container only with the live browser's
#: display sidecar (scheduler/dispatch.py); the lifecycle passes it on.
CDP_ENDPOINT_ENV = "SWARM_CDP_ENDPOINT"

#: The agent's PLAYWRIGHT_BROWSERS_PATH when the live browser exists: the
#: image's stub directory, where every Chromium Playwright could launch is
#: `live-browser-only` (images/agent-runtime-browser/install-browser-stub.py).
AGENT_BROWSERS_PATH = "/opt/swarm/live-browser-only"

#: PW-TESTRUNNER (module docstring): the writable browsers directory a test
#: process is pointed at, in the attempt's cache, by the variable the image's
#: `swarm-test-browsers` reads. Never `ms-playwright`, Playwright's default
#: name, so no process finds it unless it is pointed at it.
TEST_BROWSERS_ENV = "SWARM_TEST_BROWSERS_PATH"
TEST_BROWSERS_DIR_NAME = "swarm-test-browsers"
CACHE_HOME_ENV = "XDG_CACHE_HOME"

#: Appended to the browser note when the test directory exists.
TEST_RUNNER_NOTE = (
    "To run a repository's own Playwright suite, prefix each of its commands "
    "with `swarm-test-browsers` (`swarm-test-browsers npx playwright install "
    "chromium`, then `swarm-test-browsers npx playwright test`): that one test "
    "process gets a writable browsers directory for the Chromium revision the "
    "repository pins. That directory is `$SWARM_TEST_BROWSERS_PATH`; a test "
    "runner the prefix cannot wrap is pointed at it the same way, "
    "`PLAYWRIGHT_BROWSERS_PATH=\"$SWARM_TEST_BROWSERS_PATH\" npx playwright test`. "
    "Chromium's libraries and fonts are already installed, so "
    "never pass `--with-deps`. Use it only for test suites, never for your own "
    "browsing."
)

#: The Playwright MCP server the browser image pins (`@playwright/mcp`), by
#: absolute path: the npm global prefix the base image installs CLIs into.
PLAYWRIGHT_MCP_BIN = "/usr/local/share/npm-global/bin/playwright-mcp"
#: The guard the `playwright` server is registered through, run by the image's
#: node with PLAYWRIGHT_MCP_BIN as its first argument
#: (images/agent-runtime-browser/playwright-mcp-guard.mjs). When the server's
#: browser backend answers "Cannot read properties of undefined (reading
#: 'length')" -- which upstream then answers on every later call -- the guard
#: kills the server, starts a fresh one on the same live browser, retries a
#: read-only call once and answers anything else with a clear error.
PLAYWRIGHT_MCP_GUARD = "/opt/swarm/playwright-mcp/playwright-mcp-guard.mjs"
PLAYWRIGHT_MCP_NODE = "/usr/local/bin/node"
MCP_SERVER_NAME = "playwright"
MCP_CONFIG_NAME = "mcp.json"
#: QA-KIT (owner decision 2026-10-19, part of archived issue 1649): where Playwright MCP
#: writes what it names itself, under the task's artifacts, so every
#: `browser_take_screenshot` taken WITHOUT a filename is uploaded and the
#: console draws it. `--output-dir` is @playwright/mcp 0.0.83's flag ("the
#: directory for automatically named output files"); a screenshot given a
#: filename is resolved against the workspace root instead -- the checkout --
#: and, read off 0.0.83's own code, is then NOT returned to the model as an
#: image, which is why the note asks for no filename. No
#: `--output-max-size`, so nothing is evicted before the upload. Other
#: auto-named files (a page's download, a console log the server writes) land
#: here too, in the tenant's own artifacts.
SCREENSHOTS_DIR_NAME = "screenshots"
#: TOKEN-RENDER (the owner 2026-10-27, archived issue 2524 item 2): every session this runner
#: starts registers Playwright MCP with `--image-responses omit`, so a
#: screenshot is saved (under SCREENSHOTS_DIR_NAME) and its bytes never return
#: into the session's context. An image in a tool result stays in context for
#: every later turn: up to 15.7 MB of tool results in one lane, browser
#: implement steps at ~159 turns, render lanes at a 164-382k mean context. A
#: frame is judged instead in one Sonnet child per screen
#: (`children.screen_review_request`), whose verdict comes back as text, and
#: the parent reads only the crop `swarm-handoff compare` writes for a frame
#: over its threshold. The child runs this same runner, so it too gets no
#: inline image: it reads its own shots with Read, in its own context.
IMAGE_RESPONSES = ("--image-responses", "omit")
#: The tool whose results `screenshot_images` reads, as the CLI names it.
SCREENSHOT_TOOL = f"mcp__{MCP_SERVER_NAME}__browser_take_screenshot"

#: BROWSER-START (part of archived issue 1366): the runner's own refusal to start a
#: live-browser attempt's agent without its browser. The lifecycle sets
#: SWARM_HANDOFF for every live-browser attempt and nothing else, and fails the
#: attempt retryably (`handoff.LIVE_GATE_UNAVAILABLE`) before the runner when
#: the gate or its CDP endpoint is not ready; so a runner that sees the spool
#: with no endpoint, no browser image or no Playwright MCP entry in its
#: `--mcp-config` has met a defect, and says so in `last_error` rather than run
#: the agent headless (devb-1015: 8 of 60 did, silently). The binary itself is
#: the image's to prove: images/agent-runtime-browser/selftest.py fails the
#: build without it.
LIVE_BROWSER_UNAVAILABLE = "live_browser_unavailable"

#: The image's venv, first on the agent's PATH on the browser image, is
#: `VENV_BIN`, imported above from `swarm_rollup.agentimage`: the one constant
#: the visual-check brief's interpreter path (`swarm_api.qaspec`) is built from.

#: How long the venv's interpreter has to import the capture tool before a
#: visual-check step is failed (`qa_tool_refusal`). An import of one module
#: from site-packages takes well under a second; this bounds a hung start.
QA_TOOL_CHECK_SECONDS = 30

#: What an agent is told, once, after its prompt, when the live browser exists.
#: ONE-PLACE (the owner's ask of 2026-11-03): each rule once, in as few words
#: as hold it -- the note was 4,754 characters with every lead and strength
#: line, and said the CAPTCHA rule, the hand-off wait and where captures go
#: twice each. What `swarm-handoff wait` prints on return (`handoff.NEXT`)
#: says the rest of how to read the page again, so the note does not.
LIVE_BROWSER_NOTE = (
    "This task has a live browser that a person watches on the console, the "
    "only browser here: your own `chromium.launch()` fails by design. Drive it "
    "with the browser_* tools (browser_navigate, browser_snapshot, "
    "browser_click, browser_tabs, browser_take_screenshot), or from Python "
    "with `from swarm_browser import live; playwright, browser, context = "
    "live()` (CDP to $SWARM_CDP_ENDPOINT; `playwright.stop()` when done, never "
    "`browser.close()`). Open each new page in its own tab. "
    # CAPTCHA-AVOID (the owner, 2026-10-23; part of archived issue 2058): do not provoke the
    # challenges below. The 2026-10-15 benchmark met 11 to 21 Google 429s a
    # batch from searches typed into google.com in this browser. WebSearch is
    # the CLI's built-in tool and this runner restricts none: SPEC passes no
    # --allowedTools and the generated settings deny nothing, so the tool
    # named here is one the agent has.
    "For a web search, use the WebSearch tool, never a search engine's page in "
    "the browser. When a site has an official API for what is asked, prefer it "
    "to scraping its pages. And on any one site, keep to about one navigation a "
    "second. "
    # CAPTCHA-HANDOFF (the owner, 2026-10-23; part of archived issue 2058): the gate raises the
    # hand-off itself when it sees a challenge on the agent's page.
    "Never try to solve or get around a CAPTCHA yourself: the platform asks a "
    "person to solve it. On a CAPTCHA, a bot check, a consent wall or a "
    "sign-in, do not switch to a different site: run `swarm-handoff request "
    "--reason \"<what the person should do>\" --expect <domain>` (when the "
    "browser has stopped answering on one, the gate has asked already), then "
    "wait, do not poll the browser: run `swarm-handoff wait` in the foreground "
    "and nothing else; on exit 75 run it again, on exit 3 (nobody came) write "
    "where you stopped into $SWARM_HANDOFF/notes.md and stop, on exit 5 (refused) "
    "say so and name the alternative you use. Then read the page again from the "
    "tab the person left (`swarm_browser.handoff_page(context)` on a fresh "
    "`live()`, or browser_tabs then browser_snapshot), never from a handle "
    "taken before the hand-off. "
    # QA-KIT (owner decision 2026-10-19): one line each, built from the
    # gate's own list so a preset added there is named here.
    "Read a page with browser_snapshot; take screenshots with "
    "browser_take_screenshot without a filename: each is saved under "
    "$SWARM_ARTIFACTS_DIR/screenshots and does not come back to you as an image. "
    # TOKEN-RENDER (the owner 2026-10-27, archived issue 2524 item 2): IMAGE_RESPONSES.
    "To judge rendered frames, send them to one Sonnet child per screen, as "
    f"$SWARM_CHILDREN/{SCREEN_REVIEW_GUIDE_NAME} says, and keep its text verdict; "
    "`swarm-handoff compare` writes a crop of a frame over threshold and you "
    "Read only the crop (a child itself reads its own shots). "
    "`swarm-handoff device <preset>` makes the browser one of "
    + ", ".join(f"{p.name} ({p.width}x{p.height})" for p in DEVICE_PRESETS.values())
    + "; browser_resize is refused, as the gate owns the browser's size. "
    "`swarm-handoff theme dark|light|system` sets prefers-color-scheme. "
    # QA-FLOWS (owner decision 2026-10-19, part of archived issue 1649): one line each.
    "`swarm-handoff record start <name>`, the flow, then `swarm-handoff record "
    "stop` saves $SWARM_ARTIFACTS_DIR/flows/<name>.gif (a frame at each "
    "navigation and every second, up to 200 frames, 8 MiB or 15 minutes). "
    "`swarm-handoff serve <dir>` serves a mockup at the http://127.0.0.1:<port>/ "
    "it prints (file:// is blocked). "
    # LIVE-WORKER-FLOOR (archived issue 3104, the owner's plan of 2026-11-12): the browser
    # has a container of its own; the agent's dev server does not, and one
    # beside `npm ci` and the CLI OOM-killed a 3 GiB worker container.
    "A dev server you start (next dev, vite) runs in your container, not the "
    "browser's, and shares its memory limit with you: start a Node one with "
    "NODE_OPTIONS=--max-old-space-size=2048."
)

#: dev-browser (DEVB-INSTALL, owner decision 2026-10-14, part of archived issue 1030): the
#: browser image's opt-in CLI beside the Playwright MCP server, which stays
#: registered and stays the default. Its state directory -- the daemon's
#: socket and the named-page map -- goes under `work/`, so the pages an agent
#: named survive with the workspace across a park; DEV_BROWSER_CHROME is the
#: image's copy of the live-browser-only stub, so even the real binary, run by
#: its path, cannot launch a hidden Chromium (images/agent-runtime-browser/
#: Dockerfile). All three are set only when the live browser exists.
DEV_BROWSER_HOME_ENV = "DEV_BROWSER_HOME"
DEV_BROWSER_HOME_NAME = ".dev-browser"
DEV_BROWSER_CHROME_ENV = "DEV_BROWSER_CHROME"
DEV_BROWSER_CHROME = "/opt/swarm/dev-browser/live-browser-only"
DEV_BROWSER_SKIP_DOWNLOAD_ENV = "DEV_BROWSER_SKIP_DOWNLOAD"

#: Appended to `LIVE_BROWSER_NOTE` whenever the live browser exists.
LIVE_BROWSER_DEV_BROWSER_NOTE = (
    "dev-browser is also available, as an alternative to the browser_* tools "
    "for scripted multi-step browsing (run `dev-browser --help`). It always "
    "drives the same live browser the person watches. After every "
    "`swarm-handoff wait` returns, run `dev-browser stop` before your next "
    "script, so it re-attaches to the pages as the person left them."
)

#: QI-INSTRUCT (docs/design/qa-identity.md §4.7; owner decisions 2026-10-19,
#: part of archived issue 1649). Appended to `LIVE_BROWSER_NOTE` only when the task's input
#: names an identity the frozen catalogue offers (`qa_identity.requested`):
#: the gate then adds the QA account's IAP credential to console requests, so
#: the console is signed in. A task that names none is not told, because its
#: console is not signed in. The hand-off is refused there (`qa_identity_host`,
#: Q7): a person's own sign-in would hand the agent that person's workspaces.
#: The notice is the worker's (`qa_identity.NOTICE_NAME`), in the hand-off spool
#: whenever the browser holds no credential.
QA_IDENTITY_NOTE = (
    "This browser is already signed in to the SwarmCloud console as its QA "
    "identity, a service account that is a member of its own QA workspace: open "
    "console pages directly and you see what a member of that workspace sees, "
    "and nothing of any other workspace or of the admin screens. Do not run "
    "`swarm-handoff request` for a console page; it is refused there "
    "(`qa_identity_host`), because a person's own sign-in would give you their "
    "workspaces. If a console page shows a Google sign-in, never type a password "
    "or an address into it: read $SWARM_HANDOFF/" + _QA_NOTICE_NAME + ", which "
    "exists only while the browser is signed out of the console and says why. "
    "Finish what you can check without the console, and say in your answer that "
    "the console sign-in was unavailable, naming the cause it gives. Hand-offs "
    "for other sites work as above."
)

#: THE BROWSER TOOL (BSTATUS-API, contract request 77, owner decision
#: 2026-10-14 "Picker on Submit, Auto by default"). `input.browser_tool` names
#: one of `browser_tools.SELECTIONS`; `browser_tools.choose` says what that
#: registers, and the note NAMES THE SELECTED TOOL FIRST, then the live
#: browser's rules (`LIVE_BROWSER_NOTE`), then each registered tool's
#: strength, in the choice's order. Playwright MCP is registered on every
#: choice: alone for `playwright`, as the fallback for `dev-browser` and `jev`.
#:
#: jev-browser (JEV-IMAGE): the image's wrapper, off PATH, registered as an
#: MCP server only when it is installed and a TypeSafe key is in this
#: runner's environment (the key's delivery is lane JEV-RUNNER's).
JEV_MCP_BIN = "/opt/swarm/jev-browser/bin/jev-browser-mcp"
JEV_MCP_SERVER_NAME = "jev"
#: The decision API's address for an internal judgment backend, set by the
#: dispatcher only while the tailnet egress is on (scheduler.judgment
#: JEV_API_URL_ENV) and passed on by handoff.AGENT_PASSTHROUGH_ENV.
JEV_URL_ENV = "JEV_API_URL"
JEV_KEY_ENV = "TYPESAFE_API_KEY"
#: Run by absolute path with this runner's interpreter, like the stdin hook,
#: so the agent cannot edit the copy a later attempt runs (key-file path only).
JEV_LAUNCH = Path(__file__).resolve().parent / "jev_launch.py"
#: jev-browser's own switch: never download a Chromium on first use.
JEV_NO_INSTALL_ENV = "JEV_BROWSER_NO_INSTALL"

#: THE LANE QUALITY GATES (JEV-LANES, the owner 2026-10-31; `agent_worker.qualitygates`).
#: jev-belay 0.2.0 (a Stop hook that blocks an unverified "done") and
#: jev-enforce 1.1.1 (the final reply and every edit against the repository's
#: CLAUDE.md rule files, `JEV_ENFORCE_MODE=end`: edits recorded, checked once
#: at the Stop), installed by images/agent-runtime-base beside this launcher,
#: which every hook command names with the gates' config PATH. The launcher
#: reads the workspace key into its own process alone, sends only to
#: TypeSafe's API (or the worker's shim), and scrubs the registered secrets
#: from what it sends (docs/jev-data-flow.md, "The lane hooks").
JEV_GATES_LAUNCHER = "/opt/swarm/jev-gates/bin/swarm-jev-gate.mjs"
#: `qualitygates.CONFIG_ENV`, restated so the runner never imports the key
#: code; the two are held equal.
JEV_GATES_CONFIG_ENV = "SWARM_JEV_GATES_CONFIG"
JEV_GATES_NODE = "/usr/local/bin/node"
JEV_ENFORCE_MODE_ENV = "JEV_ENFORCE_MODE"
#: The tools' own hook timeouts (their hooks/hooks.json), in seconds.
JEV_BELAY_TIMEOUT = 25
JEV_ENFORCE_TIMEOUT = 30
#: jev-enforce's PostToolUse matcher (its hooks/hooks.json).
JEV_ENFORCE_EDIT_MATCHER = "Edit|Write|MultiEdit"


def jev_gates_config() -> str | None:
    """The gates' config PATH when the worker handed one and the image has
    the launcher, else None: the hooks are not registered and nothing leaves."""
    config = os.environ.get(JEV_GATES_CONFIG_ENV, "").strip()
    if not config or not Path(config).is_file() or not Path(JEV_GATES_LAUNCHER).is_file():
        return None
    return config


def _jev_gate_hook(config: str, mode: str, timeout: int) -> dict[str, Any]:
    node = JEV_GATES_NODE if Path(JEV_GATES_NODE).is_file() else "node"
    return {
        "type": "command",
        "command": " ".join(shlex.quote(part) for part in (node, JEV_GATES_LAUNCHER, config, mode)),
        "timeout": timeout,
    }


#: THE MANAGED PLUGINS (docs/design/managed-plugins.md section 4, lane 8;
#: `agent_worker.pluginload`). The worker installs each plugin of the signed
#: set under `private/plugins/<install_id>` and hands this runner the load
#: file's PATH (`pluginload.LOAD_ENV`, restated so the runner never imports
#: the worker's install code; the two are held equal): per plugin its
#: folder, its manifest name, the
#: `userConfig` options (a sensitive one only as a placeholder) and the skills
#: the step turned off.
PLUGIN_LOAD_ENV = "SWARM_PLUGIN_LOAD"
#: The folder of the launcher's per-plugin env files (`pluginload.ENV_DIR_ENV`,
#: restated). Every wrapped hook and server command is the launcher, which
#: finds its plugin's file only through this variable, and the CLI's
#: environment is built from scratch (`cliagent.run_cli_agent`), so the
#: runner hands it on when a managed plugin loads. A directory, never a value;
#: the launcher drops it (`SWARM_*`) from the plugin's own process. Measured
#: 11 November 2026: without it every managed hook ran nothing and exited 1,
#: and no run was recorded (docs/design/managed-plugins.md section 16).
PLUGIN_ENV_DIR_ENV = "SWARM_PLUGIN_ENV_DIR"
PLUGIN_DIR_FLAG = "--plugin-dir"
#: At most eight plugins per step (managed-plugins.md section 13).
MAX_MANAGED_PLUGINS = 8
MAX_PLUGIN_LOAD_BYTES = 256 * 1024
_PLUGIN_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_PLUGIN_SKILL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_PLUGIN_OPTION = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,63}$")
#: The owner's answer to Q14 (8 November 2026): a managed Jev plugin replaces
#: the built-in gate for its step, so the step never runs both. Manifest
#: name -> the built-in gate modes it replaces.
MANAGED_JEV_REPLACES = {
    "jev-belay": ("belay",),
    "jev-enforce": ("enforce-stop", "enforce-edit"),
}


def managed_plugins(environ: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """The worker's load file's plugins, each checked: a folder that exists
    under the load file's own folder, a manifest name, options and disabled
    skills of the shapes the worker writes. Anything else is left out, and
    no file means none."""
    environ = os.environ if environ is None else environ
    raw = (environ.get(PLUGIN_LOAD_ENV) or "").strip()
    if not raw:
        return []
    path = Path(raw)
    try:
        if not path.is_file() or path.stat().st_size > MAX_PLUGIN_LOAD_BYTES:
            return []
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    plugins = document.get("plugins") if isinstance(document, dict) else None
    root = path.parent.resolve()
    out: list[dict[str, Any]] = []
    for item in plugins if isinstance(plugins, list) else ():
        if not isinstance(item, dict) or len(out) >= MAX_MANAGED_PLUGINS:
            continue
        name, folder = item.get("name"), item.get("dir")
        if not isinstance(name, str) or not _PLUGIN_NAME.match(name) or not isinstance(folder, str):
            continue
        resolved = Path(folder).resolve()
        if root not in resolved.parents or not (resolved / ".claude-plugin" / "plugin.json").is_file():
            continue
        options = item.get("options") if isinstance(item.get("options"), dict) else {}
        disabled = item.get("disabled_skills") if isinstance(item.get("disabled_skills"), list) else []
        out.append({
            "name": name, "dir": str(resolved),
            "options": {k: v for k, v in options.items()
                        if isinstance(k, str) and _PLUGIN_OPTION.match(k)
                        and isinstance(v, (str, int, float, bool, list))},
            "disabled_skills": [d for d in disabled if isinstance(d, str) and _PLUGIN_SKILL.match(d)],
            "adapter": item.get("adapter") is True,
        })
    return out


def plugin_dir_args(plugins: list[dict[str, Any]]) -> list[str]:
    """`--plugin-dir <folder>` per managed plugin: every component loads,
    hooks, skills, commands, agents and MCP servers (spike section 1)."""
    out: list[str] = []
    for plugin in plugins:
        out += [PLUGIN_DIR_FLAG, plugin["dir"]]
    return out


def replaced_gates(plugins: list[dict[str, Any]]) -> set[str]:
    """The built-in gate modes a managed Jev plugin of this step replaces:
    only one whose adapter got the TypeSafe key (the load file's `adapter`).
    A keyless managed copy fails open, so the built-in gate keeps running."""
    return {mode for p in plugins if p.get("adapter") is True
            for mode in MANAGED_JEV_REPLACES.get(p["name"], ())}


#: The first sentence of the live-browser note, per selection.
BROWSER_TOOL_LEAD = {
    "auto": (
        "Browser tools for this task (auto, chosen at submission): every tool "
        "available here -- pick the one that suits each step."
    ),
    "playwright": (
        "Browser tool for this task (chosen at submission): Playwright, the "
        "browser_* tools. Use only those."
    ),
    "dev-browser": (
        "Browser tool for this task (chosen at submission): dev-browser. Use it "
        "first; the browser_* tools are the fallback."
    ),
    "jev": (
        "Browser tool for this task (chosen at submission): jev, the jev MCP "
        "tools. Use them first; the browser_* tools are the fallback."
    ),
}

#: The `auto` lead when jev is ready (AGENTS-USE-TOOLS, owner's choice
#: 2026-11-02): the first batch offered jev on every rendered step of the Jev
#: groups and Playwright did every call. jev's tools load up front
#: (`ALWAYS_LOAD`); Playwright stays registered as the fallback.
BROWSER_TOOL_LEAD_JEV_FIRST = (
    "Browser tools for this task (auto, chosen at submission): jev is ready, so "
    "use the jev MCP tools first on every rendered page; the browser_* tools "
    "(Playwright) are the fallback, for what jev cannot do."
)

#: Each tool's strength, appended in the choice's order.
BROWSER_TOOL_STRENGTH = {
    "playwright": (
        "The browser_* tools (Playwright MCP) are best for step-by-step work: "
        "read the page with browser_snapshot, then act on the element it names."
    ),
    "jev": (
        "The jev tools (jev-browser MCP) are best for reading and judging a page "
        "as a whole -- finding what matters on it, checking it looks right. They "
        "send the page's text and element labels to TypeSafe (api.typesafe.ai) "
        "to do so; do not use them on a page whose content must not leave "
        "SwarmCloud."
    ),
}

#: The jev strength line for an INTERNAL judgment backend: nothing goes to TypeSafe.
BROWSER_TOOL_STRENGTH_JEV_INTERNAL = (
    "The jev tools (jev-browser MCP) are best for reading and judging a page "
    "as a whole -- finding what matters on it, checking it looks right."
)

#: Said when `jev` was chosen and cannot run on this attempt.
JEV_UNAVAILABLE_NOTE = {
    browser_tools.NO_KEY: (
        "jev was chosen for this task but no TypeSafe key is available to this "
        "attempt, so it is not registered: use the browser_* tools."
    ),
    browser_tools.NOT_INSTALLED: (
        "jev was chosen for this task but is not installed in this image, so it "
        "is not registered: use the browser_* tools."
    ),
    browser_tools.NO_ROUTE: (
        "jev was chosen for this task but is unavailable: this workspace judges "
        "with your internal decision API, and this attempt has no route to it "
        "(the tailnet egress is off), so it is not registered: use the browser_* "
        "tools."
    ),
}

#: Appended to `LIVE_BROWSER_NOTE` only when the search tool is offered
#: (`SWARM_SEARCH` is set). Owner decision 2026-10-13, "Both: search tool +
#: proxy": a query typed into a search engine's page is what Google answered
#: 429 /sorry to (docs/browser-egress.md §0).
LIVE_BROWSER_SEARCH_NOTE = (
    "To search the web, use the search tool, then open the results in the live "
    "browser: do not type queries into a search engine's page."
)

#: The PreToolUse hook. Standard library only, run by this runner's own
#: interpreter. Exit 2 is the CLI's "block this tool call", and what it writes
#: to stderr is what the model reads. Input it cannot read is let through: a
#: hook that wedged every tool call would cost the step, and the variable above
#: is still in force.
_HOOK = """\
import json, sys
try:
    call = json.load(sys.stdin)
except Exception:
    sys.exit(0)
tool_input = call.get("tool_input") if isinstance(call, dict) else None
asked = tool_input.get("run_in_background") if isinstance(tool_input, dict) else None
if asked is True or (isinstance(asked, str) and asked.strip().lower() == "true"):
    sys.stderr.write(
        "Background commands are switched off in this headless run: the session "
        "ends with your answer, so nothing started in the background is ever "
        "reported. Run the command in the foreground and wait for it (raise the "
        "Bash timeout parameter if it is long), then report its result.\\n"
    )
    sys.exit(2)
sys.exit(0)
"""


def _write_private(path: Path, text: str) -> None:
    """Write `path` afresh, mode 0600, never through a link left in its place.

    `work/` travels in checkpoints, so whatever is at this name may have been
    put there by an earlier attempt's agent; it is replaced, not followed.
    """
    if path.is_symlink() or path.exists():
        path.unlink()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)


#: The most of the worker's resume summary a prompt carries. The worker
#: bounds what it writes well under this; a larger file is not its.
MAX_RESUME_BYTES = 16 * 1024


def _spool_text(spool: str, name: str) -> str | None:
    if not spool:
        return None
    path = Path(spool) / name
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_RESUME_BYTES:
            return None
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text or None


def related_tests_note(repo_dir: Path | str | None) -> str | None:
    """RELATED_TESTS_NOTE when the checkout carries its script, else None."""
    if repo_dir is None or not (Path(repo_dir) / RELATED_TESTS_SCRIPT).is_file():
        return None
    return RELATED_TESTS_NOTE


def scratch_note_for(environ: Mapping[str, str]) -> str | None:
    """`cachedirs.scratch_note` for this attempt, or None without the worker's TMPDIR.

    On the GKE cache volume exactly when TMPDIR is outside the attempt tree
    (`Workspace.cache_on_own_volume`, read off the two paths the worker set).
    """
    tmpdir = environ.get("TMPDIR", "").strip()
    workspace = environ.get("SWARM_WORKSPACE", "").strip()
    if not tmpdir or not workspace:
        return None
    return scratch_note(own_volume=not Path(tmpdir).is_relative_to(workspace))


def exploration_note(*, graph: bool, children: str,
                     shape: str = GRAPH_SHAPE_TOOLS) -> str | None:
    """The one exploration line, naming only what this attempt has, or None."""
    clauses = []
    if graph:
        clauses.append({GRAPH_SHAPE_SKILL: EXPLORATION_SKILL_CLAUSE,
                        GRAPH_SHAPE_TERSE: EXPLORATION_TERSE_CLAUSE}.get(
                            shape, EXPLORATION_GRAPH_CLAUSE))
    if children:
        clauses.append(EXPLORATION_CHILDREN_CLAUSE)
    if not clauses:
        return None
    return f"Explore cheaply: {'; and '.join(clauses)}."


#: A tool result too big for the session is saved to a file and the agent is
#: handed its path and a preview (Claude Code's persisted output). Measured in
#: batches one and two: 37 such files read back whole, about 175,000 tokens --
#: the size the CLI had just kept out of the context. Once, after the prompt,
#: on every claude-code start with a repository.
SAVED_OUTPUT_NOTE = (
    "A tool result too large to show is saved to a file whose path you are "
    "given: read that file by window (`grep -n` it, then Read with an offset "
    "and a limit), never whole."
)

#: SERVERS ONLY FOR THE STEPS THAT USE THEM (ONE-PLACE, the owner's ask of
#: 2026-11-03). Measured in batches one and two: swarm-git and swarm-state, 22
#: tools, were registered in 91 steps and never called, and Lightpanda's 29
#: tools on build steps that never rendered a page; every registered server
#: costs its tool names and its instructions in every turn. Which steps get
#: swarm-git and swarm-state is the worker's list (`stepservers`). The spools
#: stay exported either way: the runner's own pre-publish rebase and the
#: `swarm-git` CLI in the Bash tool read `$SWARM_GIT`, not the MCP config.
_RENDERS = re.compile(
    r"https?://|\brender|\bbrows(?:er|ers|e|ing)\b|\bscreenshot|\bnavigat|"
    r"\blightpanda\b|\bweb ?pages?\b|\bpages\b|\bweb ?sites?\b|\bscrap(?:e|es|ing)\b|\bcrawl",
    re.IGNORECASE)


def step_renders(payload: Mapping[str, Any]) -> bool:
    """Whether the step renders pages: its brief names a URL, a browser, a
    page, a screenshot or a render, or the task named a browser tool. Read
    wide on purpose: a step read as rendering keeps every tool it had."""
    if payload.get("browser_tool"):
        return True
    prompt = payload.get("prompt")
    return isinstance(prompt, str) and bool(_RENDERS.search(prompt))


def egress_notice(spool: str) -> str | None:
    """EGRESS-GATE: the worker's notice that this attempt's proxied browser has
    no egress (`handoff.EGRESS_NOTICE_NAME`, written by `HandoffPath.prepare`
    before this runner starts, and absent otherwise), or None."""
    return _spool_text(spool, EGRESS_NOTICE_NAME)


def qa_tool_refusal() -> str | None:
    """Why the venv's Python cannot run the capture tool, or None when it can.

    A visual-check brief runs `swarm_rollup.agentimage.QA_TOOL` (the venv's
    interpreter by its full path, `-m swarm_qa`). On 3 November 2026 a capture
    leg's agent found "No module named swarm_qa" mid-run; this asks the same
    interpreter to import the module before the agent starts, so the step
    fails at once with a message naming both. `-I` (isolated): no PYTHONPATH,
    no user site and no working directory on the path, so only the venv's own
    site-packages can satisfy it, as the image installs it. The environment is
    the PATH alone: nothing of the worker's reaches the child.
    """
    argv = [VENV_PYTHON, "-I", "-c", f"import {QA_TOOL_MODULE}"]
    try:
        done = subprocess.run(argv, env={"PATH": f"{VENV_BIN}:/usr/local/bin:/usr/bin:/bin"},
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=QA_TOOL_CHECK_SECONDS, check=False)
    except FileNotFoundError:
        return f"{VENV_PYTHON} does not exist, so it cannot import {QA_TOOL_MODULE}"
    except subprocess.TimeoutExpired:
        return f"{VENV_PYTHON} did not import {QA_TOOL_MODULE} within {QA_TOOL_CHECK_SECONDS} s"
    except OSError as exc:
        return f"{VENV_PYTHON} could not be started to import {QA_TOOL_MODULE} ({type(exc).__name__})"
    if done.returncode == 0:
        return None
    lines = (done.stderr or "").strip().splitlines()
    why = f": {lines[-1].strip()[:200]}" if lines else ""
    return f"{VENV_PYTHON} cannot import {QA_TOOL_MODULE} (exit {done.returncode}){why}"


def qa_target_notice(spool: str) -> str | None:
    """VQ4-WIRE: why the gate did not sign the agent in to its QA target (a
    pending host, a challenge; `qa_target.NOTICE_NAME`, written by
    `QaTargetSignIn` before this runner starts, and absent otherwise), or
    None. A cause and what to do, never the credential: the runner reads
    this file and not the secret."""
    return _spool_text(spool, QA_TARGET_NOTICE_NAME)


def resume_summary(spool: str) -> str | None:
    """The worker's summary for a resumed live-browser attempt, or None.

    RESUME-PROGRESS (QA12-14, part of archived issue 1030): the CLI has no conversation to
    continue across a hand-off park, so the next attempt's agent learns which
    hand-offs were done, and reads its own notes, from its prompt.
    `handoff.HandoffPath.prepare` writes the file on every attempt that has an
    earlier one's hand-offs to tell and removes it on every other, before this
    runner starts, so a file here is this attempt's.
    """
    if not spool:
        return None
    path = Path(spool) / RESUME_NAME
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_RESUME_BYTES:
            return None
        text = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text or None


def write_headless_settings(directory: Path, *, graph_hint: bool = False,
                            graph_hint_mode: str | None = None,
                            graph_lookup_hooks: bool = False,
                            earlier_attachments: int = 0) -> Path:
    """Write the CLI's `--settings` file and its hook into `directory`; return the file.

    On a live-browser attempt -- the one kind the lifecycle sets SWARM_HANDOFF
    for, read here from the same environment `body` passes it on from -- the
    file also registers `gate_wait_hook.py` after every tool, so the agent's
    next tool result says when the gate has asked a person to solve a CAPTCHA
    (CAPTCHA-HANDOFF-2, the owner 2026-10-23; part of archived issue 2058). Any other attempt has
    no spool for it to read, and gets no hook.

    With `graph_hint` (a step whose graph takes the `skill` shape), it also
    registers `graph_hint_hook.py` before a search and a subagent's launch:
    the grep nudge and the subagent line (SKILL-ON-DEMAND); `graph_hint_mode`
    (`graph_hint_hook.MODE_TERSE` in the `terse` shape) is its second argument.

    With `graph_lookup_hooks` (the `terse-hooks` shape, beside the terse hint),
    it registers `graph_lookup_hook.py` before Bash, Grep and Read: the code
    index's answer attached to a search or a large file's read, never a
    block. Its state is reset here, a blank one written when it is on, so a
    runner process's counts and once-per-name rule start from nothing;
    `earlier_attachments` (the attempt's earlier runner processes', from the
    ceiling state) still count against the per-step cap.
    """
    if directory.is_symlink():
        directory.unlink()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    hook = directory / "refuse-background.py"
    _write_private(hook, _HOOK)
    # A new settings file is a new attempt: an earlier attempt's guard run
    # is not this one's to compare with.
    guards_state = directory / GUARDS_STATE_NAME
    if guards_state.is_symlink() or guards_state.exists():
        guards_state.unlink()
    settings: dict[str, Any] = {
        "env": {
            NO_BACKGROUND_ENV: "1",
            # Observer P21, owner decision 2026-10-06: the CLI's 2-minute
            # default Bash timeout killed a foreground command in 3 of 19
            # chunk-2 steps, while the lane briefs allow any command up to 10
            # minutes. Both at 10 minutes, so the default and the most a call
            # may ask for match the briefs. Strings: the settings' env is.
            "BASH_DEFAULT_TIMEOUT_MS": "600000",
            "BASH_MAX_TIMEOUT_MS": "600000",
            # LANE CAPS (archived issue 2524 item 6): a whole test transcript in one Bash
            # result is re-read on every later turn; past this the CLI keeps
            # the head and tail. related-tests.sh and changed-guards.sh print
            # a tail and keep the full output in a log.
            "BASH_MAX_OUTPUT_LENGTH": BASH_MAX_OUTPUT,
        },
        # LANE CAPS (archived issue 2524 item 6): the repository's `.mcp.json` server is the
        # operator's console; no lane in the measured week called it, and its
        # ~100 tool schemas sat in every turn's prefix. The platform's own
        # servers come from `--mcp-config`, which this does not touch.
        "disabledMcpjsonServers": list(REPO_MCP_SERVERS_OFF),
        # archived issue 735, owner decision 2026-10-06: no attribution written at all, so
        # no "Generated with" footer reaches a pr-body.md and no
        # Co-Authored-By trailer a commit. The object form is the pinned
        # CLI's (2.1.283) documented spelling of "hide all attribution";
        # `includeCoAuthoredBy` is its deprecated predecessor, for a CLI that
        # predates `attribution`. The worker still strips what gets through
        # (`lifecycle.strip_attribution`).
        "attribution": {"commit": "", "pr": "", "sessionUrl": False},
        "includeCoAuthoredBy": False,
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": _BACKGROUND_TOOLS,
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"{shlex.quote(sys.executable)} -I {shlex.quote(str(hook))}",
                            "timeout": 30,
                        }
                    ],
                },
                {
                    # Its own entry, so it runs beside the refusal above. It
                    # sets no permission decision, only `updatedInput`, and
                    # fails open: an error lets the command run unchanged.
                    "matcher": "Bash",
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"{shlex.quote(sys.executable)} -I {shlex.quote(str(STDIN_HOOK))}",
                            "timeout": 30,
                        }
                    ],
                },
                {
                    # Warns, never blocks: no permission decision, exit 0,
                    # and fails open (guards_repeat_hook.py).
                    "matcher": "Bash",
                    "hooks": [
                        {
                            "type": "command",
                            "command": f"{shlex.quote(sys.executable)} -I {shlex.quote(str(GUARDS_REPEAT_HOOK))} "
                                       f"{shlex.quote(str(guards_state))}",
                            "timeout": 30,
                        }
                    ],
                },
            ]
        },
    }
    hint_state = directory / GRAPH_HINT_STATE_NAME
    if hint_state.is_symlink() or hint_state.exists():
        hint_state.unlink()
    if graph_hint:
        # Hints, never blocks: additionalContext or updatedInput, exit 0,
        # and fails open (graph_hint_hook.py).
        settings["hooks"]["PreToolUse"].append({
            "matcher": "Bash|Grep|Task|Agent",
            "hooks": [
                {
                    "type": "command",
                    "command": f"{shlex.quote(sys.executable)} -I {shlex.quote(str(GRAPH_HINT_HOOK))} "
                               f"{shlex.quote(str(hint_state))}"
                               + (f" {shlex.quote(graph_hint_mode)}" if graph_hint_mode else ""),
                    "timeout": 10,
                }
            ],
        })
    lookup_state = directory / graph_hooks.STATE_NAME
    for stale in (lookup_state, lookup_state.with_name(f".{lookup_state.name}.lock")):
        if stale.is_symlink() or stale.exists():
            stale.unlink()
    if graph_lookup_hooks:
        graph_hooks.write_state(lookup_state, earlier=earlier_attachments)
        # Attaches, never blocks: additionalContext only, exit 0, fails open,
        # and drops any answer slower than its own limit (lookup_hooks.py).
        settings["hooks"]["PreToolUse"].append({
            "matcher": "Bash|Grep|Read",
            "hooks": [
                {
                    "type": "command",
                    "command": f"{shlex.quote(sys.executable)} -I "
                               f"{shlex.quote(str(GRAPH_LOOKUP_HOOK))} "
                               f"{shlex.quote(str(lookup_state))}",
                    "timeout": GRAPH_LOOKUP_HOOK_TIMEOUT,
                }
            ],
        })
    post_tool_use: list[dict[str, Any]] = []
    spool = os.environ.get(HANDOFF_ENV, "").strip()
    if spool:
        post_tool_use += [
            {
                # Every tool: the call the pause blocks is a browser_* tool,
                # a Bash `swarm_browser` script or anything else. Two small
                # reads, so a short timeout; it fails open on any error.
                "matcher": "*",
                "hooks": [
                    {
                        "type": "command",
                        "command": f"{shlex.quote(sys.executable)} -I {shlex.quote(str(GATE_WAIT_HOOK))} "
                                   f"{shlex.quote(spool)}",
                        "timeout": 10,
                    }
                ],
            }
        ]
    # A budgeted attempt (archived issue 2459) and a pod with scratch volumes
    # (issue #26), each with its own note: after every tool, one rename and
    # at most one small read per note; fails open, and tells each note once.
    for note_env in (BUDGET_NOTE_ENV, SCRATCH_NOTE_ENV):
        note = os.environ.get(note_env, "").strip()
        if not note:
            continue
        post_tool_use.append({
            "matcher": "*",
            "hooks": [
                {
                    "type": "command",
                    "command": f"{shlex.quote(sys.executable)} -I {shlex.quote(str(BUDGET_NOTE_HOOK))} "
                               f"{shlex.quote(note)}",
                    "timeout": 10,
                }
            ],
        })
    managed = managed_plugins()
    if managed:
        # The managed plugins (managed-plugins.md section 4.3, spike sections
        # 2 and 5): their `userConfig` from this file, the only place the CLI
        # takes it without a keychain (a sensitive field is a placeholder; the
        # launcher supplies the value), and each skill the step turned off as
        # a deny rule. A plugin hook runs in addition to these settings' own
        # hooks, never instead.
        settings["pluginConfigs"] = {f"{p['name']}@inline": {"options": dict(p["options"])}
                                     for p in managed if p["options"]}
        denied = [f"Skill({p['name']}:{skill})" for p in managed for skill in p["disabled_skills"]]
        if denied:
            settings.setdefault("permissions", {}).setdefault("deny", []).extend(denied)
    replaced = replaced_gates(managed)
    gates = jev_gates_config()
    if gates:
        # JEV-LANES: the workspace turned `quality_gates.jev` on and the worker
        # read its key. Both Stop hooks in one entry, so both run on every
        # stop; jev-enforce's edit hook only records the edit (`end` mode).
        # A managed jev-belay or jev-enforce of this step replaces its gate
        # (the owner's answer to Q14): the managed copy runs, the baked one
        # does not -- only when the managed copy's adapter has the key; a
        # keyless one fails open, so the baked gate stays.
        settings["env"][JEV_ENFORCE_MODE_ENV] = "end"
        stop_hooks = [hook for mode, hook in (
            ("belay", _jev_gate_hook(gates, "belay", JEV_BELAY_TIMEOUT)),
            ("enforce-stop", _jev_gate_hook(gates, "enforce-stop", JEV_ENFORCE_TIMEOUT)),
        ) if mode not in replaced]
        if stop_hooks:
            settings["hooks"]["Stop"] = [{"hooks": stop_hooks}]
        if "enforce-edit" not in replaced:
            post_tool_use.append({
                "matcher": JEV_ENFORCE_EDIT_MATCHER,
                "hooks": [_jev_gate_hook(gates, "enforce-edit", JEV_ENFORCE_TIMEOUT)],
            })
    if question_bridge.enabled(os.environ):
        # The question bridge, behind its switch, which the worker sets for
        # a plugin step alone (`question_bridge`;
        # docs/design/agent-plugins-question-bridge.md): a question tool
        # call is recorded beside these settings and stops the turn, and the
        # worker parks the step on it. A new settings file is a new run: an
        # earlier one's question is not this one's.
        question_bridge.clear_pending(directory / question_bridge.PENDING_NAME)
        settings["hooks"]["PreToolUse"].append(
            question_bridge.hook_entry(directory / question_bridge.PENDING_NAME))
    if post_tool_use:
        settings["hooks"]["PostToolUse"] = post_tool_use
    path = directory / "settings.json"
    _write_private(path, json.dumps(settings, indent=2) + "\n")
    return path


#: The relay file is the worker's (`mcp_attach.McpAttachment.start`): a token,
#: at most MAX_MCP_SERVERS servers and their descriptions. Anything larger is
#: not its.
MAX_RELAY_FILE_BYTES = 16 * 1024
#: `secrets.token_urlsafe(32)` (`mcp_relay.Relay`), with room either side.
_RELAY_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,128}")
_RELAY_URL = re.compile(
    re.escape(f"http://{MCP_RELAY_HOST}:") + r"[1-9][0-9]{0,4}" + re.escape(MCP_RELAY_PATH)
    + r"(?P<name>[a-z][a-z0-9-]{0,30})")
#: The header the relay checks the local token in, bearer scheme (§4.8).
MCP_RELAY_HEADER = "Authorization"


@dataclasses.dataclass(frozen=True)
class RelayServer:
    """One attached server as a runner is handed it: never a credential."""

    name: str
    url: str
    description: str = ""


def relay_servers(environ: Any = None) -> tuple[str, list[RelayServer]]:
    """`(local token, servers)` from the worker's relay file, or `("", [])`
    when the attempt was attached none (`SWARM_MCP_RELAY` unset).

    The file is the worker's, in `private/`, but it is read like anything a
    runner is pointed at: no link followed, bounded, every field checked. A
    URL that is not the relay's loopback path for that name, a name a
    platform server owns, or a file that cannot be read is a RunnerFailure:
    the worker attached these servers because the caller named them, and an
    agent run without one would build on knowledge it was told it had (§4.7
    step 2), so it does not start.
    """
    env = os.environ if environ is None else environ
    raw_path = str(env.get(MCP_RELAY_ENV, "") or "").strip()
    if not raw_path:
        return "", []
    path = Path(raw_path)
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_RELAY_FILE_BYTES:
            raise RunnerFailure("mcp_relay_unreadable: not the worker's relay file")
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        raise RunnerFailure("mcp_relay_unreadable: the relay file did not parse") from None
    token = data.get("token") if isinstance(data, dict) else None
    items = data.get("servers") if isinstance(data, dict) else None
    if not isinstance(token, str) or not _RELAY_TOKEN.fullmatch(token):
        raise RunnerFailure("mcp_relay_unreadable: no local token")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_MCP_SERVERS:
        raise RunnerFailure("mcp_relay_unreadable: no servers")
    servers: list[RelayServer] = []
    for item in items:
        name = item.get("name") if isinstance(item, dict) else None
        url = item.get("url") if isinstance(item, dict) else None
        match = _RELAY_URL.fullmatch(url) if isinstance(url, str) else None
        if (not isinstance(name, str) or not REGISTERED_MCP_SERVER_NAME.fullmatch(name)
                or name in RESERVED_MCP_SERVER_NAMES
                or name.startswith(RESERVED_MCP_SERVER_PREFIX)
                or not isinstance(url, str) or match is None or match.group("name") != name
                or any(s.name == name for s in servers)):
            raise RunnerFailure("mcp_relay_unreadable: a server is not the relay's")
        description = item.get("description")
        description = " ".join(description.split()) if isinstance(description, str) else ""
        servers.append(RelayServer(name=name, url=url, description=description))
    return token, servers


def mcp_servers_note(servers: list[RelayServer]) -> str:
    """The prompt's line per attached server (§4.7 step 4): its name, its
    registered description, and where its tools are listed."""
    lines = []
    for server in servers:
        about = f" ({server.description.rstrip('.')})" if server.description else ""
        lines.append(
            f"The MCP server `{server.name}`{about} is connected for this task: its "
            f"tools are listed under the MCP server `{server.name}`.")
    return "\n".join(lines)


def write_mcp_config(
    directory: Path,
    endpoint: str | None = None,
    *,
    git_spool: str | None = None,
    search_spool: str | None = None,
    state_spool: str | None = None,
    jev: bool = False,
    jev_key_file: str | None = None,
    graph_snapshot: str | None = None,
    graph_workdir: str | None = None,
    graph_served: tuple[str, str, str] | None = None,
    relay: tuple[str, list[RelayServer]] | None = None,
    screenshots_dir: str | None = None,
    lightpanda_server: dict[str, Any] | None = None,
    judge_config: str | None = None,
    graph_shape: str | None = None,
) -> Path:
    """Write the CLI's `--mcp-config` and return it: Playwright MCP on the live
    browser when `endpoint` is given (writing what it names itself into
    `screenshots_dir` when that is given, `SCREENSHOTS_DIR_NAME`), and jev-browser beside it when `jev` is
    (BSTATUS-API; with `jev_key_file`, the TypeSafe backend's key file PATH, never
    the key: `jev_launch.py` reads it into the server's own environment; without
    it, an internal backend: the wrapper started directly, no key), the `swarm-git` shim when `git_spool` is, the
    `swarm-search` shim when `search_spool` is, the `swarm-state` shim when
    `state_spool` is (docs/design/agent-autonomy.md §3.4), `swarm-graph` when
    `graph_snapshot` (the staged directory) is, or the graph shim when
    `graph_served` (`graphstage.served_env`: pin, ticket file, URL) is, and
    each of the caller's registered servers when `relay` (`relay_servers`) is:
    an `http` entry at the relay's loopback URL whose one header carries the
    LOCAL token, never the caller's credential (module docstring), and
    `lightpanda_server` (`lightpanda.mcp_server`) as the `lightpanda` server
    when it is given: claude-code-lightpanda's, which has no `endpoint` and so
    no `playwright` server (docs/design/lightpanda-runtime.md §6.2), and
    `swarm-jev`, the agent's `jev_decide`, when `judge_config` (the worker's
    `judge/config.json`, `judge.register.server_entry`) is.

    swarm-graph, jev and swarm-jev carry `ALWAYS_LOAD`: their tools are in
    the prompt from the session's start, never behind tool search, because
    the agent is told to use them first (AGENTS-USE-TOOLS). Playwright and
    the rest load as the CLI chooses. In the `skill` `graph_shape`, swarm-graph
    lists the slice alone and does not carry it: the code-graph skill says
    when to load it (SKILL-ON-DEMAND).

    Playwright MCP runs behind `PLAYWRIGHT_MCP_GUARD`, which restarts it once
    its browser backend is poisoned (images/agent-runtime-browser/
    playwright-mcp-guard.mjs), and connects with its client tag on the endpoint
    (`browser_tools.tag_endpoint`), so the gate can say which tool drove the
    browser last; jev's wrapper adds its own tag.

    Beside the settings file, in `work/` (never the checkout), mode 0600 and
    replaced rather than followed, for the same reasons (`_write_private`).
    The endpoint is the dispatcher's loopback address and the spool the
    worker's path, never caller input.
    """
    if directory.is_symlink():
        directory.unlink()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    servers: dict[str, Any] = {}
    if endpoint:
        playwright_args = ["--cdp-endpoint", browser_tools.tag_endpoint(endpoint, "playwright"),
                           *IMAGE_RESPONSES]
        if screenshots_dir:
            playwright_args += ["--output-dir", screenshots_dir]
        servers[MCP_SERVER_NAME] = {
            "type": "stdio",
            "command": PLAYWRIGHT_MCP_NODE,
            "args": [PLAYWRIGHT_MCP_GUARD, PLAYWRIGHT_MCP_BIN, *playwright_args],
        }
        if jev:
            # No `env`: the wrapper reads SWARM_CDP_ENDPOINT and the key from
            # the CLI's environment, so no key is ever written to this file.
            if jev_key_file:
                servers[JEV_MCP_SERVER_NAME] = {
                    "type": "stdio",
                    "command": sys.executable,
                    "args": ["-I", str(JEV_LAUNCH), jev_key_file, JEV_MCP_BIN],
                    "env": {CDP_ENDPOINT_ENV: endpoint, JEV_NO_INSTALL_ENV: "1"},
                    ALWAYS_LOAD: True,
                }
            else:
                servers[JEV_MCP_SERVER_NAME] = {"type": "stdio", "command": JEV_MCP_BIN, "args": [],
                                                ALWAYS_LOAD: True}
    if lightpanda_server:
        servers[lightpanda.MCP_SERVER_NAME] = lightpanda_server
    if git_spool:
        command, *args = git_shim_argv(git_spool)
        servers[GIT_MCP_SERVER_NAME] = {"type": "stdio", "command": command, "args": args}
    if search_spool:
        command, *args = search_shim_argv(search_spool)
        servers[SEARCH_MCP_SERVER_NAME] = {"type": "stdio", "command": command, "args": args}
    if state_spool:
        command, *args = state_shim_argv(state_spool)
        servers[STATE_MCP_SERVER_NAME] = {"type": "stdio", "command": command, "args": args}
    skill = graph_shape == GRAPH_SHAPE_SKILL
    graph_load = {} if skill else {ALWAYS_LOAD: True}
    if graph_served:
        pin, ticket_file, url = graph_served
        command, *args = graphstage.shim_argv(pin, ticket_file, graph_workdir,
                                              GRAPH_SHAPE_SKILL if skill else None)
        servers[graphstage.SERVER_NAME] = {"type": "stdio", "command": command, "args": args,
                                           "env": {graphstage.URL_ENV: url}, **graph_load}
    elif graph_snapshot:
        command, *args = graphstage.server_argv(graph_snapshot, graph_workdir,
                                                GRAPH_SHAPE_SKILL if skill else None)
        servers[graphstage.SERVER_NAME] = {"type": "stdio", "command": command, "args": args,
                                           **graph_load}
    if judge_config:
        servers[JEV_DECIDE_SERVER_NAME] = jev_decide_entry(Path(judge_config))
    if relay:
        token, attached = relay
        for server in attached:
            servers[server.name] = {"type": "http", "url": server.url,
                                    "headers": {MCP_RELAY_HEADER: f"Bearer {token}"}}
    config = {"mcpServers": servers}
    path = directory / MCP_CONFIG_NAME
    _write_private(path, json.dumps(config, indent=2) + "\n")
    return path


def trust_workspace(home: Path, workspace: Path) -> Path:
    """Mark `workspace` trusted in `home/.claude.json`, the config the CLI reads; return it.

    WK-TRUST (part of archived issue 1194, owner-approved 2026-10-12). An untrusted
    workspace makes the CLI ignore the repository's `.claude/settings.json`
    allow list, and it said so at the top of every claude-code attempt's
    stderr. The CLI's own remedy is `projects[<path>].hasTrustDialogAccepted`,
    keyed by the exact directory it starts in -- `work/repo` of THIS attempt,
    so a resumed attempt on a new directory writes its own entry.

    MERGED, not overwritten: the CLI keeps its state in this file and `work/`
    travels in checkpoints. Only the flag is added -- trust lets the
    repository's own settings apply, its deny rules with them, and grants
    nothing they do not. A file that is not a JSON object is the CLI's broken
    state, not something to keep, and is replaced. A link at the name is
    replaced, never followed (see `_write_private`).
    """
    path = home / ".claude.json"
    config: Any = None
    if path.is_file() and not path.is_symlink():
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            config = None
    if not isinstance(config, dict):
        config = {}
    projects = config.get("projects")
    if not isinstance(projects, dict):
        projects = config["projects"] = {}
    entry = projects.get(str(workspace))
    if not isinstance(entry, dict):
        entry = projects[str(workspace)] = {}
    entry["hasTrustDialogAccepted"] = True
    _write_private(path, json.dumps(config, indent=2) + "\n")
    return path

SPEC = CliAgentSpec(
    name="claude-code",
    provider="anthropic",
    binary_env="CLAUDE_CODE_BIN",
    binary_default="claude",
    args_env="CLAUDE_CODE_ARGS",
    args_default=(
        "--print",
        "--output-format",
        "stream-json",
        "--verbose",
        "--dangerously-skip-permissions",
    ),
    key_env="ANTHROPIC_API_KEY",
    # A Claude subscription has no API key. `claude setup-token` mints a
    # long-lived OAuth token for exactly this headless case, and the CLI reads it
    # from CLAUDE_CODE_OAUTH_TOKEN. Supporting both means a tenant can bring
    # whichever they actually pay for instead of buying metered API access to
    # run agents they already have a plan for.
    alt_key_envs=("CLAUDE_CODE_OAUTH_TOKEN",),
    model_flag="--model",
    transcript_name="claude-transcript.json",
    # A pool-account attempt that must change account mid-run is stopped at a
    # turn boundary and continued under the next account with
    # `--resume <session_id>` (S13/S14, `cliagent.AccountStreamWatcher`).
    resume_flag="--resume",
    # The standing paragraphs ride the system prompt (finding 1 of the
    # owner's "Shorter sessions" plan, 2026-11-23; `body`).
    system_prompt_flag=APPEND_SYSTEM_PROMPT_FLAG,
    # An answer that announces pending work is resumed once to finish it
    # (owner decision 2026-10-05; `cliagent.pending_work`).
    finish_on_pending=True,
    # After the turn ends, the expected-outputs check and the publish
    # credential scan run against the tree, and a failure is resumed for up
    # to two repair turns naming what failed (archived issue 624; `cliagent.REPAIR_MAX_TURNS`).
    repair_checks=True,
    # Then the pre-publish gate (SPEED-D1, owner decision 2026-10-14): a
    # rebase onto the current base, with one conflict turn, and the
    # repository's own checks on what the diff touches, with one fix turn
    # (`agent_worker.prepublish`).
    prepublish=True,
    # The context ceiling (TOKEN-CEILING, the owner 2026-10-27, archived issue 2524): a session
    # past 200k tokens of context or 150 tool calls is stopped at a turn
    # boundary and the task carried on in a fresh session from a handoff,
    # never `--resume` (`ceiling`).
    context_ceiling=True,
    # The CLI warns on EVERY headless run that it ignores the settings' allow
    # list because the workspace is untrusted ("Ignoring 23 permissions.allow
    # entries from .claude/settings.json: this workspace has not been trusted.
    # Run Claude Code interactively ..."). It is benign -- the platform runs
    # with --dangerously-skip-permissions -- and was recorded as the error of a
    # run SIGTERM killed (owner decision 2026-10-06). Matched by its stable
    # prefix, with the entry count as a number, plus the advice should the CLI
    # wrap it onto a line of its own. Since WK-TRUST (2026-10-12) the checkout
    # IS marked trusted before launch (`trust_workspace`), so the warning
    # should no longer appear; the filter stays for a run with no checkout and
    # for a CLI release that keys trust differently.
    benign_stderr=(
        re.compile(
            r"\s*Ignoring \d+ permissions\.allow entries from \S*: "
            r"this workspace has not been trusted"
        ),
        re.compile(r"\s*Run Claude Code interactively"),
    ),
)


def live_browser_note(choice: browser_tools.Choice, *, search: bool,
                      jev_internal: bool = False, qa_identity: str | None = None) -> str:
    """The note an agent with the live browser is given: the selected tool
    first (jev under `auto` when it is ready), then the live browser's rules, the QA identity's when the task
    named one, then each tool's strength."""
    jev_first = choice.selected == browser_tools.AUTO and choice.jev_enabled
    lead = BROWSER_TOOL_LEAD_JEV_FIRST if jev_first else BROWSER_TOOL_LEAD[choice.selected]
    parts = [lead, LIVE_BROWSER_NOTE]
    if qa_identity:
        parts.append(QA_IDENTITY_NOTE)
    # jev's strength first when it is first (AGENTS-USE-TOOLS).
    tools = (("jev", *(t for t in choice.tools if t != "jev")) if jev_first else choice.tools)
    for tool in tools:
        if tool == "jev" and jev_internal:
            parts.append(BROWSER_TOOL_STRENGTH_JEV_INTERNAL)
        else:
            parts.append(LIVE_BROWSER_DEV_BROWSER_NOTE if tool == "dev-browser" else BROWSER_TOOL_STRENGTH[tool])
    if choice.selected == "jev" and not choice.jev_enabled and choice.jev_reason in JEV_UNAVAILABLE_NOTE:
        parts.append(JEV_UNAVAILABLE_NOTE[choice.jev_reason])
    if search:
        parts.append(LIVE_BROWSER_SEARCH_NOTE)
    return " ".join(parts)


def _blocks(event: Any) -> list[dict[str, Any]]:
    message = event.get("message") if isinstance(event, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def screenshot_images(events: Any) -> dict[str, int]:
    """How many `browser_take_screenshot` calls the stream carries, and how many
    came back to the model with an image block in their tool_result (QA-KIT).

    `events` is the CLI's stream-json, one decoded event each: a call is a
    `tool_use` block of `SCREENSHOT_TOOL` in an assistant message, its result a
    `tool_result` block with the same id in a later user message, whose
    `content` is a list of blocks. An `image` block there is what the model
    was given. Counts only, never the image.
    """
    calls: set[str] = set()
    seen: set[str] = set()
    for event in events if isinstance(events, list) else []:
        for block in _blocks(event):
            if block.get("type") == "tool_use" and block.get("name") == SCREENSHOT_TOOL:
                calls.add(str(block.get("id")))
            elif block.get("type") == "tool_result" and str(block.get("tool_use_id")) in calls:
                content = block.get("content")
                if isinstance(content, list) and any(
                        isinstance(c, dict) and c.get("type") == "image" for c in content):
                    seen.add(str(block.get("tool_use_id")))
    return {"taken": len(calls), "seen_as_image": len(seen)}


def _stream_events(path: Path) -> list[Any] | None:
    """The CLI's captured stdout, decoded, a line at a time: only the lines
    that can hold a tool call or its result, since with screenshots in it the
    capture is mostly base64. None when the file cannot be read -- which is
    not a stream with no calls in it (`browser_use`)."""
    events: list[Any] = []
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"tool_use"' not in line and '"tool_result"' not in line:
                    continue
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        return None
    return events


def _stream_screenshots(path: Path) -> dict[str, int]:
    """`screenshot_images` over the CLI's captured stdout (`_stream_events`)."""
    return screenshot_images(_stream_events(path) or [])


#: BROWSER-USE-FLAG (part of archived issue 2322): what counts as the agent using its
#: browser. The 2026-10-25 audit found 49 browser tasks that never touched the
#: browser, and only by reading agent logs by hand: nothing but screenshots
#: was counted. A call is a `tool_use` of a browser MCP server this runner
#: registers (Playwright, jev), or a Bash command that drives the browser or
#: the gate: `swarm-handoff serve|device|theme|record`, `dev-browser`, or a
#: script through `swarm_browser` (LIVE_BROWSER_NOTE names each).
BROWSER_TOOL_PREFIXES = (f"mcp__{MCP_SERVER_NAME}__", f"mcp__{JEV_MCP_SERVER_NAME}__")
BROWSER_COMMAND = re.compile(
    r"\bswarm-handoff\s+(?:serve|device|theme|record)\b|\bdev-browser\b|\bswarm_browser\b"
)
#: The CLI's shell tool, whose `input.command` is read for `BROWSER_COMMAND`.
BASH_TOOL = "Bash"
#: An image the agent produced, by suffix: some agents render through a
#: script with no tool call at all, and the image is all that shows it.
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp"})


def browser_calls(events: Any) -> dict[str, int]:
    """How many browser calls the CLI's stream-json carries (`BROWSER_TOOL_PREFIXES`,
    `BROWSER_COMMAND`): `tool` the browser MCP tools' calls, `command` the
    Bash commands that drive the browser. Counts only, never the input."""
    tool = command = 0
    for event in events if isinstance(events, list) else []:
        for block in _blocks(event):
            if block.get("type") != "tool_use":
                continue
            name = str(block.get("name") or "")
            if name.startswith(BROWSER_TOOL_PREFIXES):
                tool += 1
            elif name == BASH_TOOL:
                tool_input = block.get("input")
                text = tool_input.get("command") if isinstance(tool_input, dict) else None
                if isinstance(text, str) and BROWSER_COMMAND.search(text):
                    command += 1
    return {"tool": tool, "command": command}


#: AGENTS-USE-TOOLS (part of archived issue 2688): the families a session's tool calls are
#: counted by, so an experiment reads whether the agent used the tools
#: switched on for it without parsing transcripts. A `tool_use` name is
#: `mcp__<server>__<tool>` for an MCP tool; anything else is the CLI's own.
TOOL_FAMILIES = ("code_graph", "jev_browser", "playwright", "jev_decision", "built_in", "other_mcp")
_FAMILY_OF_SERVER = {
    graphstage.SERVER_NAME: "code_graph",
    JEV_MCP_SERVER_NAME: "jev_browser",
    MCP_SERVER_NAME: "playwright",
    JEV_DECIDE_SERVER_NAME: "jev_decision",
}
#: Where the runner reports them: the CLI's `metrics`, which the worker
#: copies whole into the attempt's `result_summary.runner.metrics`.
TOOL_CALLS_METRIC = "tool_calls"


def tool_family(name: str) -> str:
    """The `TOOL_FAMILIES` member a `tool_use` named `name` counts under."""
    if not name.startswith("mcp__"):
        return "built_in"
    server = name[len("mcp__"):].split("__", 1)[0]
    return _FAMILY_OF_SERVER.get(server, "other_mcp")


def tool_calls_by_family(events: Any) -> dict[str, int]:
    """How many `tool_use` blocks the CLI's stream-json carries per family.
    Counts only, never a name's input."""
    counts: dict[str, int] = dict.fromkeys(TOOL_FAMILIES, 0)
    for event in events if isinstance(events, list) else []:
        for block in _blocks(event):
            if block.get("type") == "tool_use":
                counts[tool_family(str(block.get("name") or ""))] += 1
    return counts


#: The `terse` shape's command calls, by subcommand, beside the families in
#: `TOOL_CALLS_METRIC` (a Bash call, so also one `built_in` call): whether
#: an agent given `swarm-lookup` ran it, and which questions it asked.
LOOKUP_CALLS_KEY = "lookup"
#: The ceiling state key the attempt's earlier runner processes' lookup
#: counts are carried under, as `ceiling.EARLIER_TOOL_CALLS_KEY` for families.
EARLIER_LOOKUP_CALLS_KEY = "earlier_lookup_calls"
#: The `terse-hooks` shape's attachments by hook and its skips by reason
#: (`graph_hooks.COUNT_KEYS`), beside `LOOKUP_CALLS_KEY`; None when the
#: step had no hooks. Carried across runner processes as the lookups are.
LOOKUP_HOOKS_KEY = "lookup_hooks"
EARLIER_LOOKUP_HOOKS_KEY = "earlier_lookup_hooks"
_SHELL_SEPARATORS = re.compile(r"&&|\|\||[;|&\n()]")


def lookup_calls(events: Any) -> dict[str, int]:
    """How many times a Bash call ran `swarm-lookup <subcommand>`, per
    subcommand (`tools.LOOKUP_OPS`). Only a word in command position counts
    (`grep swarm-lookup` does not), and only a known subcommand."""
    counts: dict[str, int] = dict.fromkeys(LOOKUP_OPS, 0)
    for event in events if isinstance(events, list) else []:
        for block in _blocks(event):
            if block.get("type") != "tool_use" or block.get("name") != BASH_TOOL:
                continue
            tool_input = block.get("input")
            text = tool_input.get("command") if isinstance(tool_input, dict) else None
            if not isinstance(text, str) or graph_lookup.COMMAND not in text:
                continue
            for part in _SHELL_SEPARATORS.split(text):
                try:
                    words = shlex.split(part)
                except ValueError:
                    words = part.split()
                while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
                    words = words[1:]
                if (len(words) >= 2 and words[0].rsplit("/", 1)[-1] == graph_lookup.COMMAND
                        and words[1] in counts):
                    counts[words[1]] += 1
    return counts


def tool_use(stream: Path, *, complete: bool = True) -> dict[str, Any]:
    """The session's calls per family, as the runner reports them
    (`TOOL_CALLS_METRIC`). `families` is None when the stream could not be
    read -- not a session with no calls -- and a lower bound when `complete`
    is false (the capture was cut). `LOOKUP_CALLS_KEY` counts the terse
    shape's command by subcommand, None likewise."""
    events = _stream_events(stream)
    return {"read": events is not None, "complete": complete,
            "families": tool_calls_by_family(events) if events is not None else None,
            LOOKUP_CALLS_KEY: lookup_calls(events) if events is not None else None}


def attempt_tool_use(stream: Path, state: Path | None, *, complete: bool = True,
                     hook_state: Path | None = None) -> dict[str, Any]:
    """`tool_use` over every session of the attempt (COST-ACROSS-SESSIONS):
    this runner process's capture holds the sessions it ran, and the counts of
    the attempt's earlier runner processes come from its ceiling state
    (`ceiling.carry_tool_calls`), which this adds to and writes back. Only
    the last runner's metrics reach the summary, so without the carry a
    runner restarted inside the attempt reported its own sessions alone."""
    mine = tool_use(stream, complete=complete)
    total = ceiling.carry_tool_calls(state, mine["families"])
    lookups = _carry_lookup_calls(state, mine[LOOKUP_CALLS_KEY])
    if lookups is not None:
        mine = {**mine, LOOKUP_CALLS_KEY: lookups}
    mine = {**mine, LOOKUP_HOOKS_KEY: _carry_lookup_hooks(
        state, graph_hooks.counts(hook_state) if hook_state is not None else None)}
    return {**mine, "families": total} if total is not None else mine


def earlier_hook_attachments(path: Path | None) -> int:
    """The attachments the attempt's earlier runner processes made (their
    carried `EARLIER_LOOKUP_HOOKS_KEY`), so the per-step cap spans them."""
    earlier = ceiling.family_counts((ceiling.read_state(path) or {}).get(
        EARLIER_LOOKUP_HOOKS_KEY)) or {}
    return earlier.get(graph_hooks.HOOK_SEARCH, 0) + earlier.get(graph_hooks.HOOK_READ, 0)


def _carry_lookup_hooks(path: Path | None, counts: Mapping[str, int] | None) -> dict[str, int] | None:
    """This runner process's hook counts (its settings reset them) plus the
    earlier ones', written back (`EARLIER_LOOKUP_HOOKS_KEY`); None when the
    step had no lookup hooks."""
    if counts is None:
        return None
    state = ceiling.read_state(path) or {}
    earlier = ceiling.family_counts(state.get(EARLIER_LOOKUP_HOOKS_KEY)) or {}
    keys = graph_hooks.COUNT_KEYS
    total = {key: earlier.get(key, 0) + int(counts.get(key, 0)) for key in keys}
    if path is not None:
        ceiling.write_state(path, {**state, EARLIER_LOOKUP_HOOKS_KEY: total})
    return total


def _carry_lookup_calls(path: Path | None, calls: Mapping[str, int] | None) -> dict[str, int] | None:
    """This runner process's lookup calls plus the earlier ones', written
    back (`EARLIER_LOOKUP_CALLS_KEY`); None when the capture was unreadable."""
    state = ceiling.read_state(path) or {}
    earlier = ceiling.family_counts(state.get(EARLIER_LOOKUP_CALLS_KEY)) or {}
    if calls is None:
        return None
    total = {op: earlier.get(op, 0) + int(calls.get(op, 0)) for op in LOOKUP_OPS}
    if path is not None:
        ceiling.write_state(path, {**state, EARLIER_LOOKUP_CALLS_KEY: total})
    return total


def produced_images(directory: Path) -> int:
    """How many image files (`IMAGE_SUFFIXES`) are under `directory`, the
    task's artifacts: screenshots, flow GIFs and anything a script rendered.
    Links are not followed; a directory that cannot be read counts 0."""
    count = 0
    try:
        for path in directory.rglob("*"):
            if path.suffix.lower() in IMAGE_SUFFIXES and not path.is_symlink() and path.is_file():
                count += 1
    except OSError:
        pass
    return count


def browser_use(stream: Path, artifacts: Path, *, complete: bool = True) -> dict[str, Any]:
    """The counts a live-browser attempt reports as `browser_use` (BROWSER-USE-FLAG).

    `read` is false when the stream could not be read, and the call counts are
    then None, never 0: an unread stream is not one with no calls. `complete`
    is false when the capture was cut, and the counts are then a lower bound.
    The verdict is the worker's (`lifecycle.browser_use_record`), which also
    knows whether the attempt had a browser at all.
    """
    events = _stream_events(stream)
    calls = browser_calls(events) if events is not None else None
    return {
        "read": events is not None,
        "complete": complete,
        "tool_calls": None if calls is None else calls["tool"] + calls["command"],
        "mcp_calls": None if calls is None else calls["tool"],
        "command_calls": None if calls is None else calls["command"],
        "images": produced_images(artifacts),
    }


def prepare_test_browsers(image_browsers: Path, cache_home: Path) -> Path | None:
    """The writable browsers directory for test processes, seeded; None if it cannot be.

    `cache_home/TEST_BROWSERS_DIR_NAME`, with a link to each of the image's
    revisions (`image_browsers`, read-only) so the image's build is found
    without a copy. Dot entries (Playwright's `.links`) are not linked: an
    install writes its own here. An entry already present -- a link from an
    earlier call, a revision a test run installed -- is kept. Never raises:
    an attempt without the directory runs as it did before PW-TESTRUNNER.
    """
    target = cache_home / TEST_BROWSERS_DIR_NAME
    try:
        entries = sorted(image_browsers.iterdir())
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        for entry in entries:
            if entry.name.startswith((".", "__")) or not entry.is_dir():
                continue
            link = target / entry.name
            if not link.exists() and not link.is_symlink():
                link.symlink_to(entry, target_is_directory=True)
    except OSError as exc:
        StructuredLogger(stream=sys.stderr, component="claude-code-runner").warning(
            "test_browsers_unavailable", error_type=type(exc).__name__)
        return None
    return target


def live_browser_refusal(env: dict[str, str], browsers: str, endpoint: str) -> str | None:
    """Why a live-browser attempt's agent must not start, or None (BROWSER-START).

    Not a live-browser attempt (no SWARM_HANDOFF): None, whatever else is
    missing. Checked before the CLI starts, so the agent never runs with the
    image's own headless Chromium where the live browser was promised.
    """
    if not env.get(HANDOFF_ENV):
        return None
    if not endpoint:
        return f"{LIVE_BROWSER_UNAVAILABLE}: {CDP_ENDPOINT_ENV} is empty on a live-browser attempt"
    if not browsers:
        return f"{LIVE_BROWSER_UNAVAILABLE}: {BROWSERS_PATH_ENV} is unset, so no browser tool is registered"
    return None


#: The verified task's resolved turn cap (contract request 133), exported by
#: the worker from `Task.max_turns` (`lifecycle.MAX_TURNS_ENV`, held equal to
#: it). Never `input.max_turns`: a caller writes the input, and swarm-api
#: refuses that key at every door.
MAX_TURNS_ENV = "SWARM_MAX_TURNS"


def step_max_turns(env: Mapping[str, str]) -> int | None:
    """The cap from `MAX_TURNS_ENV`, or None: unset or unusable, no cap."""
    raw = str(env.get(MAX_TURNS_ENV, "")).strip()
    return int(raw) if raw.isdigit() and int(raw) > 0 else None


def body(ctx: RunnerContext) -> dict[str, Any]:
    extra: list[str] = []
    max_turns = step_max_turns(os.environ)
    if max_turns is not None:
        extra += ["--max-turns", str(max_turns)]
    # claude-code-lightpanda (docs/design/lightpanda-runtime.md §6.2): the
    # profile the worker named, never input. Its three denied tools go before
    # `--settings`, because the CLI's flag is variadic.
    # Only on a step that renders a page (`step_renders`): a build step on
    # this profile is a plain claude-code step, with no `serve` child, no
    # 29 Lightpanda tools and no note about them.
    on_lightpanda = lightpanda.is_lightpanda(os.environ) and step_renders(ctx.payload)
    if on_lightpanda:
        extra += lightpanda.disallowed_tools_args()
    # After the platform's flags, so a deployment's CLAUDE_CODE_ARGS cannot
    # leave background commands switched on by replacing the flag set.
    # The graph's shape (SKILL-ON-DEMAND): the skill and its hook only on a
    # step whose graph is staged or served below.
    graph_on = bool(os.environ.get(graphstage.SNAPSHOT_ENV, "").strip()
                    or graphstage.served_env(os.environ))
    shape = graph_shape(os.environ)
    # `terse-hooks` is `terse` with the lookup hooks: from here on its every
    # other word (notes, hint, launcher, no graph server) is `terse`'s.
    lookup_hooks_on = graph_on and shape == GRAPH_SHAPE_TERSE_HOOKS
    if shape == GRAPH_SHAPE_TERSE_HOOKS:
        shape = GRAPH_SHAPE_TERSE
    write_graph_skill(Path(ctx.work_dir), on=graph_on and shape == GRAPH_SHAPE_SKILL)
    terse = graph_on and shape == GRAPH_SHAPE_TERSE
    settings = write_headless_settings(
        Path(ctx.work_dir) / SETTINGS_DIR_NAME,
        graph_hint=graph_on and shape in (GRAPH_SHAPE_SKILL, GRAPH_SHAPE_TERSE),
        graph_hint_mode=graph_hint_hook.MODE_TERSE if terse else None,
        graph_lookup_hooks=lookup_hooks_on,
        earlier_attachments=earlier_hook_attachments(ceiling_state_file()) if lookup_hooks_on else 0)
    extra += ["--settings", str(settings)]
    # The question bridge spike's flags, only while its switch is on: print
    # mode offers the question tool only with a permission prompt tool.
    extra += question_bridge.cli_args(os.environ)
    # HOME is `work/` (cliagent), so `work/.claude.json` is the config the CLI
    # reads. Only a checkout is trusted: with none the agent starts in HOME,
    # where there are no repository settings to apply.
    if ctx.repo_dir is not None:
        trust_workspace(Path(ctx.work_dir), agent_working_directory(ctx))
    env = {NO_BACKGROUND_ENV: "1", ACCOUNT_SWITCH_ENV: "1"}
    # The hand-off's variables, which the lifecycle sets only for an attempt
    # with a spool (`handoff.prepare`): what `swarm-handoff` and the agent's
    # Playwright read in the Bash tool (module docstring).
    for name in (HANDOFF_ENV, *AGENT_PASSTHROUGH_ENV):
        value = os.environ.get(name, "").strip()
        if value:
            env[name] = value
    # The git tools' spool, which the worker sets only for an attempt offered
    # them (`children.ChildPath.prepare`). Passed on as well as named in the
    # config, so the CLI form of the shim works from the agent's Bash tool.
    git_spool = os.environ.get(GIT_SPOOL_ENV, "").strip()
    if git_spool:
        env[GIT_SPOOL_ENV] = git_spool
    # The child path's spool, likewise: the worker sets it only for an attempt
    # with the child path (`children.ChildPath.prepare`), never for a child,
    # which may not submit children. Without it the agent's shell had no
    # $SWARM_CHILDREN while the notes below named it (measured 2026-10-31).
    children_spool = os.environ.get(CHILDREN_ENV, "").strip()
    if children_spool:
        env[CHILDREN_ENV] = children_spool
    # The search tool's spool, likewise: set only for an attempt offered it.
    search_spool = os.environ.get(SEARCH_SPOOL_ENV, "").strip()
    if search_spool:
        env[SEARCH_SPOOL_ENV] = search_spool
    # The state reads' spool (AU-4), likewise: set only for an attempt offered them.
    state_spool = os.environ.get(STATE_SPOOL_ENV, "").strip()
    if state_spool:
        env[STATE_SPOOL_ENV] = state_spool
    # The staged graph (`graphstage.prepare`): its directory goes to the agent
    # for CONTEXT.md, the snapshot only to the server's argv.
    graph_snapshot = os.environ.get(graphstage.SNAPSHOT_ENV, "").strip()
    # Or the served graph's pin and ticket file (GS-WORKER): to the shim's
    # argv and env only; the agent gets the context directory, as above.
    graph_served = graphstage.served_env(os.environ)
    if (graph_snapshot or graph_served) and os.environ.get(graphstage.CONTEXT_ENV, "").strip():
        env[graphstage.CONTEXT_ENV] = os.environ[graphstage.CONTEXT_ENV].strip()
    # The `terse` shape: `swarm-lookup` over THIS step's delivery, written by
    # the runner beside the settings file (never the checkout) and read only
    # from there; the command takes no path, URL or repository from the agent.
    # Any other shape removes what an earlier attempt left (`work/` travels).
    lookup_bin: str | None = None
    if terse and (graph_snapshot or graph_served):
        workdir = str(ctx.repo_dir) if ctx.repo_dir else None
        if graph_served:
            pin, ticket_file, url = graph_served
            delivery = {"pin": pin, "ticket_file": ticket_file, "url": url, "workdir": workdir}
        else:
            delivery = {"snapshot": graph_snapshot, "workdir": workdir}
        lookup_bin = str(graph_lookup.write_launcher(
            Path(ctx.work_dir) / SETTINGS_DIR_NAME, delivery).parent)
    else:
        graph_lookup.remove_launcher(Path(ctx.work_dir) / SETTINGS_DIR_NAME)
    live_endpoint = ""
    jev = False
    jev_key_file = ""
    jev_internal = False
    # The image's browser only: the cache's PLAYWRIGHT_BROWSERS_PATH
    # (`cachedirs.cache_env`, archived issue 2436) holds none, and is handed on below.
    browsers = image_browsers_path(os.environ)
    cache_browsers = "" if browsers else os.environ.get(BROWSERS_PATH_ENV, "").strip()
    if cache_browsers:
        env[BROWSERS_PATH_ENV] = cache_browsers
    endpoint = os.environ.get(CDP_ENDPOINT_ENV, "").strip()
    lightpanda_env: dict[str, str] = {}
    lightpanda_refused: list[int] = []
    if on_lightpanda:
        # Lightpanda, never Chromium and never the live browser: no
        # SWARM_CDP_ENDPOINT, no browser note, no `browser.json`
        # (`browser_tools.write_state` is in the endpoint branch below), and
        # the agent's CDP is the `serve` child's, on 9223.
        endpoint = ""
        browsers = ""
        env.pop(CDP_ENDPOINT_ENV, None)
        env[lightpanda.CDP_ENV] = lightpanda.CDP_URL
        cache_home = os.environ.get(CACHE_HOME_ENV, "").strip()
        lightpanda_env = lightpanda.child_env(
            os.environ, Path(cache_home) if cache_home else Path(ctx.work_dir) / ".cache")
        # What listens on loopback now is the platform's (the TypeSafe shim,
        # the MCP relay): the CLI has not started. Both commands refuse it.
        lightpanda_refused = lightpanda.loopback_listeners()
    prompt = ctx.payload.get("prompt")
    spec = SPEC
    unstaged = graphstage.unstaged_note(os.environ)
    if unstaged and isinstance(prompt, str) and prompt.strip():
        prompt = f"{prompt.rstrip()}\n\n{unstaged}"
        ctx.payload = {**ctx.payload, "prompt": prompt}
    # STANDING PARAGRAPHS RIDE THE SYSTEM PROMPT (the owner's "Shorter
    # sessions" plan, finding 1, 2026-11-23). 30 days of task records: a
    # median of 54,000 cached tokens re-read per turn, 27 turns a task. The
    # paragraphs below never vary per task, so they go in the one
    # `--append-system-prompt` (`system_note` below, `cliagent.run_cli_agent`
    # adds its own), word for word and in this order: one cached system
    # prefix for every session of the attempt -- a resumed one and a fresh one
    # after a handoff included -- never restated by a fresh session's first
    # message. The user prompt keeps what varies per task.
    standing: list[str] = []
    # The standing test rule, where the checkout has its helper (RELATED-TESTS).
    narrow = related_tests_note(ctx.repo_dir)
    if narrow:
        standing.append(narrow)
    # Where big scratch data goes (archived issue 2436): every repository step, after the
    # test rule.
    scratch = scratch_note_for(os.environ) if ctx.repo_dir is not None else None
    if scratch:
        standing.append(scratch)
    # Saved oversized outputs, by window: every repository step, after the
    # scratch note.
    if ctx.repo_dir is not None:
        standing.append(SAVED_OUTPUT_NOTE)
    # When a sub-agent is worth starting: every repository step, after the
    # saved-output note (SUBAGENT_NOTE).
    if ctx.repo_dir is not None:
        standing.append(SUBAGENT_NOTE)
    # The graph, loaded up front, and what to ask it first (AGENTS-USE-TOOLS):
    # only when it is registered below.
    if (graph_snapshot or graph_served) and shape == GRAPH_SHAPE_TOOLS:
        standing.append(GRAPH_FIRST_NOTE)
    # The agent's own `jev_decide` (AGENTS-USE-TOOLS): the worker writes this
    # config only for a workspace opted in to Jev judgments, under the signed
    # setting and the step's switch (`judge.attempt.setup`). Registered over
    # the SAME config, so its calls and the worker's share one ledger.
    judge_config = os.environ.get(JUDGE_CONFIG_ENV, "").strip()
    if judge_config and not Path(judge_config).is_file():
        judge_config = ""
    if judge_config:
        standing.append(JEV_DECIDE_NOTE)
    # Where to look a symbol up (the owner, 2026-11-06): an implement, review or fix
    # step with the graph gets the one line naming the tool, and the
    # exploration line then leaves its graph clause out, so it is named once.
    has_graph = bool(graph_snapshot or graph_served)
    lookup = graph_lookup_line(ctx.payload, Path(ctx.work_dir), shape=shape) \
        if has_graph else None
    if lookup and isinstance(prompt, str) and prompt.strip():
        prompt = f"{prompt.rstrip()}\n\n{lookup}"
        ctx.payload = {**ctx.payload, "prompt": prompt}
    # Where to explore first, naming only the tools this attempt has (LANE CAPS).
    explore = exploration_note(graph=has_graph and not lookup,
                               children=env.get(CHILDREN_ENV, ""), shape=shape)
    if explore and isinstance(prompt, str) and prompt.strip():
        prompt = f"{prompt.rstrip()}\n\n{explore}"
        ctx.payload = {**ctx.payload, "prompt": prompt}
    # The caller's registered MCP servers, through the worker's relay
    # (MCP-RUNNERS): the local token and loopback URLs only, and a line each
    # in the prompt. None unless the worker attached one.
    relay = relay_servers()
    if relay[1] and isinstance(prompt, str) and prompt.strip():
        prompt = f"{prompt.rstrip()}\n\n{mcp_servers_note(relay[1])}"
        ctx.payload = {**ctx.payload, "prompt": prompt}
    # A resumed live-browser attempt: what the earlier one did, after the
    # caller's prompt (RESUME-PROGRESS; `resume_summary`). A new dict, as below.
    resumed = resume_summary(env.get(HANDOFF_ENV, ""))
    if resumed and isinstance(prompt, str) and prompt.strip():
        prompt = f"{prompt.rstrip()}\n\n{resumed}"
        ctx.payload = {**ctx.payload, "prompt": prompt}
    # A proxied browser with no egress (EGRESS-GATE): the agent is told before
    # it tries, rather than reading connection errors.
    stopped = egress_notice(env.get(HANDOFF_ENV, ""))
    if stopped and isinstance(prompt, str) and prompt.strip():
        prompt = f"{prompt.rstrip()}\n\n{stopped}"
        ctx.payload = {**ctx.payload, "prompt": prompt}
    # A QA target the gate could not sign in to (VQ4-WIRE): the agent learns
    # it at start, and checks the public screens rather than the login page.
    signed_out = qa_target_notice(env.get(HANDOFF_ENV, ""))
    if signed_out and isinstance(prompt, str) and prompt.strip():
        prompt = f"{prompt.rstrip()}\n\n{signed_out}"
        ctx.payload = {**ctx.payload, "prompt": prompt}
    refusal = live_browser_refusal(env, browsers, endpoint)
    if refusal:
        raise RunnerFailure(f"{refusal}; the agent was not started")
    # A visual-check step on the browser image: its brief runs the capture or
    # discovery tool with the venv's Python, so that Python must import it
    # before the agent spends a turn (`qa_tool_refusal`).
    if browsers and runs_qa_tool(prompt):
        missing = qa_tool_refusal()
        if missing:
            raise RunnerFailure(f"{missing}; the visual-check step's agent was not started")
    if on_lightpanda and isinstance(prompt, str) and prompt.strip():
        # A child has no child path: it lists failing pages for its parent.
        lp_note = lightpanda.lightpanda_note(children=bool(env.get(CHILDREN_ENV)))
        prompt = f"{prompt.rstrip()}\n\n{lp_note}"
        ctx.payload = {**ctx.payload, "prompt": prompt}
    if browsers:
        spec = dataclasses.replace(SPEC, path_prefix=(VENV_BIN,))
        note = BROWSER_NOTE
        if endpoint:
            # The live browser exists: the agent's own launch finds only the
            # stub, and its browser tools are the live browser's (docstring).
            env[BROWSERS_PATH_ENV] = AGENT_BROWSERS_PATH
            env[DEV_BROWSER_HOME_ENV] = str(Path(ctx.work_dir) / DEV_BROWSER_HOME_NAME)
            env[DEV_BROWSER_CHROME_ENV] = DEV_BROWSER_CHROME
            env[DEV_BROWSER_SKIP_DOWNLOAD_ENV] = "1"
            live_endpoint = endpoint
            # The browser tool the task named (contract request 77), and what
            # this attempt registers for it; the gate is told through the spool.
            jev_key_file, jev_internal = _jev_backend_key()
            choice = browser_tools.choose(
                ctx.payload.get("browser_tool"),
                jev_installed=Path(JEV_MCP_BIN).is_file(),
                # ONE gate: an internal backend needs no key but needs its
                # route; typesafe/unset needs the worker's key file (module
                # docstring, THE JEV GATE).
                jev_key=jev_internal or bool(jev_key_file),
                jev_route=not jev_internal or bool(os.environ.get(JEV_URL_ENV, "").strip()),
            )
            jev = choice.jev_enabled
            if choice.jev_reason == browser_tools.NO_ROUTE:
                StructuredLogger(stream=sys.stderr, component="claude-code-runner").warning(
                    "jev_unavailable", reason="no route to the decision API (JEV_API_URL unset)")
            if not jev:
                jev_key_file, jev_internal = "", False
            browser_tools.write_state(env.get(HANDOFF_ENV, ""), choice)
            # The QA identity (QI-INSTRUCT): read as the worker reads it, so
            # the agent is told the console is signed in exactly when the
            # worker asks the gate to sign it in.
            note = live_browser_note(
                choice, search=bool(search_spool), jev_internal=jev_internal,
                qa_identity=qa_identity_requested({"input": ctx.payload}))
        else:
            env[BROWSERS_PATH_ENV] = browsers
        # PW-TESTRUNNER: a test process's own browsers directory, named to the
        # agent but never its default (module docstring).
        cache_home = os.environ.get(CACHE_HOME_ENV, "").strip()
        test_browsers = prepare_test_browsers(
            Path(browsers), Path(cache_home) if cache_home else Path(ctx.work_dir) / ".cache")
        if test_browsers is not None:
            env[TEST_BROWSERS_ENV] = str(test_browsers)
            note = f"{note} {TEST_RUNNER_NOTE}"
        # A new dict on the same context: `run_runner` holds this object.
        if isinstance(prompt, str) and prompt.strip():
            ctx.payload = {**ctx.payload, "prompt": f"{prompt.rstrip()}\n\n{note}"}
    # swarm-git and swarm-state only where the step uses them: the worker's
    # per-step list names them (`stepservers`), or (swarm-git) the step renders
    # with the live browser, whose screen review pushes the branch first
    # (`children` SCREEN_REVIEW guide). No list -- a worker that predates it --
    # keeps every server the attempt was offered.
    handed = stepservers.parse(os.environ)
    if handed is not None:
        if not (live_endpoint or GIT_MCP_SERVER_NAME in handed):
            git_spool = ""
        if STATE_MCP_SERVER_NAME not in handed:
            state_spool = ""
    # ONE `--mcp-config` for every server this attempt has (module docstring).
    # The `terse` shape registers no swarm-graph server: no schema, no skill.
    if lookup_bin:
        graph_snapshot, graph_served = "", None
    if (live_endpoint or git_spool or search_spool or state_spool or graph_snapshot
            or graph_served or relay[1] or lightpanda_env or judge_config):
        mcp = write_mcp_config(
            Path(ctx.work_dir) / SETTINGS_DIR_NAME, live_endpoint or None,
            git_spool=git_spool or None, search_spool=search_spool or None,
            state_spool=state_spool or None,
            jev=jev, jev_key_file=jev_key_file or None,
            graph_snapshot=graph_snapshot or None,
            graph_workdir=(str(ctx.repo_dir) if (graph_snapshot or graph_served) and ctx.repo_dir
                           else None),
            graph_served=graph_served, relay=relay if relay[1] else None,
            screenshots_dir=(str(Path(ctx.artifacts_dir) / SCREENSHOTS_DIR_NAME)
                             if live_endpoint else None),
            lightpanda_server=(lightpanda.mcp_server(lightpanda_env, refused_ports=lightpanda_refused)
                               if lightpanda_env else None),
            judge_config=judge_config or None, graph_shape=shape)
        # BROWSER-START: the live browser's tool is in the config the CLI
        # reads, or the agent does not start.
        if env.get(HANDOFF_ENV) and MCP_SERVER_NAME not in json.loads(mcp.read_text())["mcpServers"]:
            raise RunnerFailure(f"{LIVE_BROWSER_UNAVAILABLE}: Playwright MCP is not registered; "
                                "the agent was not started")
        extra += ["--mcp-config", str(mcp)]
    # The managed plugins, after the runner's own `--settings` and
    # `--mcp-config` (managed-plugins.md section 4.2 step 5).
    managed = managed_plugins()
    extra += plugin_dir_args(managed)
    env_dir = os.environ.get(PLUGIN_ENV_DIR_ENV, "").strip()
    if managed and env_dir:
        env[PLUGIN_ENV_DIR_ENV] = env_dir
    # When each switched-on tool helps, at the system prompt's weight and in
    # every session of the attempt (AGENTS-USE-TOOLS-WHEN; `system_note`).
    moments = system_note(graph=bool(graph_snapshot or graph_served or lookup_bin),
                          jev=bool(judge_config),
                          shape=shape)
    if lookup_bin:
        # After the browser image's own prefix, which replaces `spec` above.
        spec = dataclasses.replace(spec, path_prefix=(*spec.path_prefix, lookup_bin))
    # Then the standing paragraphs, in the SAME flag: a second one would
    # replace the first. `run_cli_agent` appends the publishing paragraph and
    # the ceiling's handoff note to this value (`SPEC.system_prompt_flag`).
    system = "\n\n".join([*([moments] if moments else []), *standing])
    if system:
        extra += [APPEND_SYSTEM_PROMPT_FLAG, system]
    supervisor: lightpanda.Supervisor | None = None
    agent_stream = Path(ctx.artifacts_dir) / cli_stream_files(spec).stdout
    cli_started: float | None = None
    calls_carried = False
    try:
        if lightpanda_env:
            # Started here, in the runner the worker starts only after its
            # fencing check, and in the runner's process group, so it ends with
            # the attempt; stopped below whatever the CLI did.
            supervisor = lightpanda.Supervisor(
                lightpanda.serve_argv(lightpanda_env, refused_ports=lightpanda_refused),
                lightpanda_env,
                log=StructuredLogger(stream=sys.stderr, component="claude-code-runner").warning)
            supervisor.start()
        cli_started = time.time()
        result = run_cli_agent(ctx, spec, extra_args=extra, extra_env=env)
        if question_bridge.enabled(os.environ):
            # A run that stopped on a recorded question ends cleanly, and the
            # worker parks the step on it (`question_bridge`); `cliagent`
            # took no turn after the stop. A question the stream and the
            # record disagree on is missing evidence, never a normal end.
            events = question_bridge.read_stream(agent_stream)
            pending_path = settings.parent / question_bridge.PENDING_NAME
            outcome, _ = question_bridge.classify(events, pending_path)
            if outcome == question_bridge.BRIDGE_FAILED:
                raise RunnerFailure(question_bridge.unanswered(events, pending_path)
                                    or "question_bridge_failed: the run and its record disagree")
            if outcome == question_bridge.PARKED and isinstance(result, dict):
                result["question_parked"] = True
        if isinstance(result, dict):
            # AGENTS-USE-TOOLS: the calls per tool family of every session of
            # the attempt, in the metrics the worker copies whole into the
            # summary.
            metrics = result.get("metrics")
            calls_carried = True
            result["metrics"] = {**(metrics if isinstance(metrics, dict) else {}),
                                 TOOL_CALLS_METRIC: attempt_tool_use(
                                     agent_stream, ceiling_state_file(),
                                     complete=not result.get("stdout_truncated"),
                                     hook_state=settings.parent / graph_hooks.STATE_NAME)}
        if live_endpoint and isinstance(result, dict):
            # QA-KIT: what the model was given of its screenshots, read off the
            # stream, so a report can say what it saw. `complete` is false when
            # the capture was cut, and the counts are then a lower bound.
            stream = Path(ctx.artifacts_dir) / cli_stream_files(spec).stdout
            seen = _stream_screenshots(stream)
            result["browser_screenshots"] = {**seen, "complete": not result.get("stdout_truncated")}
            # BROWSER-USE-FLAG: every browser call and every image, beside
            # the screenshots, for the worker's `browser_used` verdict.
            result["browser_use"] = browser_use(
                stream, Path(ctx.artifacts_dir), complete=not result.get("stdout_truncated"))
        return result
    finally:
        if supervisor is not None:
            supervisor.stop()
        if not calls_carried and cli_started is not None:
            _carry_unreported_calls(agent_stream, cli_started,
                                    settings.parent / graph_hooks.STATE_NAME)
        # The worker's key file, whether or not jev was registered: the agent
        # is done, so nothing reads it again (`jev_launch.py`).
        _remove_jev_key_file()


def _carry_unreported_calls(stream: Path, cli_started: float,
                            hook_state: Path | None = None) -> None:
    """A runner that ended without a result -- a swap, a park, a failure --
    still carries its sessions' tool calls to the next runner of the attempt,
    which reports them. Only a capture this runner wrote: one older than its
    start is an earlier runner's, already carried. Never raises."""
    try:
        if stream.stat().st_mtime < cli_started:
            return
    except OSError:
        return
    attempt_tool_use(stream, ceiling_state_file(), hook_state=hook_state)


def _jev_backend_key() -> tuple[str, bool]:
    """`(key file, internal)` from the workspace's judgment backend, before the
    task's `browser_tool` is applied (`browser_tools.choose`).

    `internal-jev` / `internal-laya`: ("", True), no key and no file. Otherwise
    (`typesafe`, or unset on an old pod) the worker's key file path, or "" when
    the task has no key. A missing wrapper is logged `jev_unavailable` when
    jev would otherwise be possible; `choose` reports `not_installed`.
    """
    internal = os.environ.get(JEV_BACKEND_ENV, "").strip() in JEV_INTERNAL_BACKENDS
    path = "" if internal else os.environ.get(JEV_KEY_FILE_ENV, "").strip()
    if (internal or path) and not Path(JEV_MCP_BIN).is_file():
        StructuredLogger(stream=sys.stderr, component="claude-code-runner").warning(
            "jev_unavailable", binary=JEV_MCP_BIN, reason="not installed in this image")
    return path, internal


def _remove_jev_key_file() -> None:
    path = os.environ.get(JEV_KEY_FILE_ENV, "").strip()
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


def main() -> int:
    return run_runner(body, name="claude-code")


if __name__ == "__main__":
    raise SystemExit(main())
