#!/usr/bin/env python3
"""List the tests it can see reading docs prose, CI YAML, a root *.md or the
Makefile (part of issue 71).

    check_test_reads.py [--root DIR] [--list-files] [FILE ...]

WHY. A unit test that opens docs/ci.md, a workflow under .github/, CLAUDE.md
or the Makefile turns red on an edit to a tree it does not test: a docs pull
request breaks the unit tests of code nobody touched, and a code pull request
inherits a red it did not cause. Issue 71 deletes those pins; this scanner is
its guard against accidental reads: it holds the whole tree with no
baseline, so a read it can see anywhere under tests/ or in a JS/TS test is
red (the rule:
docs/ci.md#a-test-reads-only-its-own-tree).

THE ONE EXCEPTION is SECURITY_GUARDS, below: a short named list of the tests
that hold CI security decisions, kept by the owner's decision of 2026-11-25
(and every test the issue 71 pull request deleted that holds a workflow's
permissions, secrets, triggers, gates, redaction or supply chain, restored
under one rule the same day).
A listed file may read CI YAML (.github/) and nothing else: its reads of
docs prose, a root *.md or the Makefile are reported as anywhere else; every
other file is held exactly as before.
A listed path that no longer exists, or that no longer reads anything out of
its tree, is red too, so the list cannot outlive what it excuses.

AN OUT-OF-TREE READ is an expression in a .py file under tests/ (test
modules, conftest.py, helper modules) that builds a path of THIS repository,
anchored on the repository root, to

  * anything under docs/ but a .json data file (prose: .md, .html, .txt,
    images; the docs/ directory itself, listed or globbed);
  * anything under .github/;
  * a root-level *.md (CLAUDE.md, CONTRACT.md, README.md, SECURITY.md, ...);
  * the Makefile.

The root is an expression that resolves from `__file__`: Path(__file__) (or
os.path.abspath/dirname of it), .resolve(), .absolute(), .parent,
.parents[n]; ".." parts of a joined path or a glob pattern are resolved
against it by ONE helper, resolve_parts, whatever call joins them (a path
that climbs above the root, or an absolute string, is dropped; Path("../x")
and os.path.join("..", "x") are relative strings resolved where they are
joined); the depth is worked out from the file's own place, so parents[3]
is the root in tests/unit/scripts/ and parents[2] is tests/ there. Paths are
built with `/`, Path(X, ...), X.joinpath(...), os.path.join(X, ...),
X.glob/rglob(pattern), an f-string that starts with X and a '+' chain (str(X)
+ "/" + ...); every placeholder of the f-string and every operand of the
chain is evaluated, so a constant among them is text like the literal parts,
and a starred argument whose value is a tuple or list constant is its items
(PARTS = ("docs", "ci.md"); ROOT.joinpath(*PARTS)).
A name is followed
through simple assignments at module, class and function level (DOCS = ROOT /
"docs"; DOCS / "ci.md"), through a string constant (CI = "docs/ci.md"; ROOT /
CI) and a constant built of constants (an f-string, a '+' chain, a Path or
os.path.join of strings: TAIL = f"{UP}/docs/ci.md"), through `from helper
import NAME` and `import helper` of a module under
tests/ (a sibling such as tests/unit/scripts/ci_run_blocks.py, found
beside the file or in a directory above it, or by its dotted path), and
through a function that takes a relative path and joins it to a path (def
read(rel): return (ROOT / rel).read_text(); read("docs/ci.md"), or one that
hands its parameter on to such a function), and through a call of a function
whose own body reads (def changes_job(): ... APPLICATION.read_text()); a
lambda bound to a name (read = lambda rel: (ROOT / rel).read_text()) is read
like the def it stands for. A loop, comprehension or @pytest.mark.parametrize
over a tuple or list of at most MAX_ITEMS constants is read once per constant;
a for loop's passes run in order in the enclosing scope, so a name its body
rebinds carries into the next pass and past the loop (p = ROOT; for part in
("docs", "ci.md"): p = p / part; p.read_text()). `.name` and `.stem` of a
known path are its strings, and a path used only for its name (DOC.name in
a message) reads nothing.

MODULE NAMES AS A FUNCTION SEES THEM. A function body runs when pytest calls
it, after the module is imported, so it sees each module-level name's LAST
value: a constant or a helper defined after the function is resolved, and a
name reassigned at module level is its last value inside a function (the file
is read a second time when that differs from what the first pass saw).
Module-level code sees the value current at its own line; a module-level use
before the assignment is a NameError at import and reads nothing.

A HALF-VISIBLE READ IS REPORTED. A path that cannot be fully resolved (a placeholder,
a name or a base it cannot evaluate) is reported where it is READ (read_text,
read_bytes, .open, iterdir, glob, rglob, open(), os.listdir/scandir/walk,
glob.glob, shutil.copy*) when the text visible after the unresolved part
climbs above it with '..' or starts with a guarded root (docs, .github,
Makefile, a *.md): f"{HERE}/{UNKNOWN}/docs/ci.md" is reported. It is not
reported when it shows neither, nor when it is built from a function's
parameter (tmp_path, a fixture, tmp_path_factory.mktemp(...), a helper called
with one) or a tempfile directory, nor when it is written rather than read.

THE WORKING DIRECTORY is such an unresolved base: Path.cwd() and os.getcwd()
(CWD_CALLS), and a relative string read where it stands (open("../docs/x.md"),
Path("../../docs/ci.md").read_text(), os.path.join of only strings, a string
constant, glob.glob or Path("..").glob of one). A relative string is reported
only when its text climbs with '..' and then names a guarded root right below
the climb: one that does not climb (open("docs/x.md") after
monkeypatch.chdir(tmp_path)) is the test's own directory's, and is quiet. A
file that never names __file__ (nor imports a helper under tests/ that does)
is parsed too when it shows a cwd call or a quoted '..' part (CWD_TOKENS); in
it the working directory is the only unresolved base followed, so an object's
attribute or an environment value there reads nothing.

The finding is reported where the path is used, not where a name is assigned
it: `CI = ROOT / "docs/ci.md"` alone reads nothing, `CI.read_text()` does.

WHAT THIS DOES NOT SEE. It guards against ACCIDENTAL reads written by our own
lanes; review catches deliberate ones, and a clean run means no read it can
see, not no read at all. It does not see:

  * a path computed across functions or modules: a root handed in by a
    pytest fixture or a parameter, a read through a function of another
    module whose body builds the path, a helper module outside tests/, a path
    held in a container (dict, list) and read later;
  * a value from the environment or a subprocess, unless the text after it
    shows '..' or a guarded root as above, and in a file that never names
    __file__ (nor imports a helper that does) not even then, unless it is
    the working directory (Path.cwd(), os.getcwd()): a root from `git
    rev-parse --show-toplevel` or os.environ, a subprocess (`grep`, `git
    show`) that reads the file;
  * a relative path read from the working directory that does not climb
    with '..' to a guarded root ("docs/x.md" opened after os.chdir to the
    root), and, in a file that never names __file__ (nor imports a helper
    that does), the working directory reached through any other name (an
    alias of Path.cwd, os.environ["PWD"], os.path.abspath("."));
  * a loop, comprehension or parametrize over more than MAX_ITEMS constants
    or over anything that is not a tuple or list constant (read once, its
    variable unknown, and unknown after the loop); a while loop (its body read
    once); a starred argument that is no such constant; a lambda that is not
    bound straight to one name (passed inline, held in a container);
  * dynamic attribute access: getattr, an attribute of an object (self.root),
    a path built by a string-method call, str.join or %-format
    ("{}/docs".format(ROOT), "/".join(...), "%s" % ROOT);
  * importlib resources (importlib.resources.files(...), pkgutil.get_data);
  * a name rebound by `global` inside a function, or bound under a branch
    the file takes differently at run time (the last binding in the text wins);
  * a file whose text (and its helpers') names no guarded root and no '..'
    part, or one that never names __file__, nor imports a helper under
    tests/ that does, and shows no cwd call and no quoted '..' part
    (CWD_TOKENS): it is not parsed.

A JS/TS TEST (a .js/.mjs/.cjs/.jsx/.ts/.mts/.cts/.tsx file under a tests/,
test/ or __tests__/ directory, or named *.test.* or *.spec.*, anywhere but
node_modules: apps/swarm-ui's vitest and node:test files, tests/browser)
is held to the same trees. Its paths are evaluated from __dirname,
import.meta.dirname/url, dirname(fileURLToPath(...)), new URL(rel, ...),
join/resolve with string parts, a `${NAME}/...` template and a name bound by
const/let/var to one of those, and a path is reported where it is built
(JsScan, below, says what it does not follow).

NOT A READ: a file the test writes under tmp_path; "docs/x.md" as data; a
read of apps/, scripts/, terraform/, kubernetes/, plugin/, install/ or
tests/; running `make` as a subprocess from the root.

  --list-files        print the distinct offending files instead of the reads.

  exit 0  no read
  exit 1  a read, each printed as `path:line: text`
  exit 2  usage error
"""

from __future__ import annotations

import argparse
import ast
import posixpath
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath


# ---------------------------------------------------------------------------
# The named exceptions. THE OWNER'S DECISION OF 2026-11-25: the tests that
# hold CI SECURITY decisions stay, as this list; every other docs or CI pin is
# deleted (issue 71). One clause per file: the security decision it holds.
# Added the same day on the security review's recommendation: the hotfix
# lane's gates and the merge workflows' token-scope and script-injection
# tests (who may merge or release, least-privilege tokens, attacker-controlled
# text reaching a shell only through env).

SECURITY_GUARDS: dict[str, str] = {
    "tests/unit/scripts/test_fork_prs_off_self_hosted.py":
        "a fork's pull request never reaches the self-hosted runners or their secrets",
    "tests/unit/scripts/test_release_prod_gate.py":
        "the release reaches production only through its approval gate",
    "tests/unit/scripts/test_release_dev_iam_gate.py":
        "the release's IAM apply waits for its own gate",
    "tests/unit/scripts/test_release_id_token_scope.py":
        "the release's Google identity token is held to the jobs that authenticate",
    "tests/unit/scripts/test_repo_secrets_environment.py":
        "the repository's secrets sit behind their environment",
    "tests/unit/scripts/test_accept_tenant_isolation_job.py":
        "the tenant-isolation acceptance job runs and gates as decided",
    "tests/unit/scripts/test_trivy_new_findings.py":
        "the security scan gates on new findings, uploads its report, keeps no "
        "checkout credential, fetches the merge base's history and scans the branch a PR targets",
    "tests/unit/scripts/test_ci_early.py":
        "the scan gate step's environment, and a lane push never releases, builds, plans "
        "or starts the CI fixer",
    "tests/unit/scripts/test_release_reuses_ci_images.py":
        "the release ships only images CI built and scans them before the approval "
        "(the release guards' helper, a release gate itself)",
    "tests/unit/scripts/test_workflow_id_token_scope.py":
        "the Google identity token is held to the jobs that authenticate, and the "
        "deployer trusts exactly the workflows that authenticate as it",
    "tests/unit/scripts/test_hotfix_release.py":
        "the hotfix lane's gates: main only, the label gate first, dev only, CI's images "
        "only, an IAM plan refused, and release.yml's prod and dev-iam gates kept",
    "tests/unit/scripts/test_auto_merge_workflow.py":
        "who may merge, least-privilege tokens, and attacker-controlled text reaching a "
        "shell only through env",
    "tests/unit/scripts/test_auto_merge_ready_on_green.py":
        "the ready-on-green job's least-privilege token and credential-free checkout",
    "tests/unit/scripts/test_auto_merge_base_merge.py":
        "the disable job's App token scope, least privilege and event read through env",
    "tests/unit/scripts/test_merge_train.py":
        "the train merges with the App token, never a PAT, with least privilege and "
        "event text through env",
    "tests/unit/scripts/test_acceptance_target.py":
        "the acceptance run cannot write to or name the public repository and uses the "
        "sandbox token",
    "tests/unit/scripts/test_ci_gate.py":
        "ci-gate waits for every job, holds read permissions only and gates every "
        "path-filtered workflow",
    "tests/unit/scripts/test_deployment_values_workflow.py":
        "the deployment-values check keeps its required name and holds no credential",
    "tests/unit/scripts/test_coverage_workflow.py":
        "coverage.yml's permissions are explicit and only its report job writes",
    "tests/unit/install/test_addons.py":
        "the CI add-on action declares the App token inputs it mints with",
    "tests/unit/scripts/test_acceptance_roles.py":
        "the roles probe runs only in accept.yml's existing smoke job",
    "tests/unit/scripts/test_build_images_incremental.py":
        "the application workflow's incremental build keeps its permissions and its "
        "full-build dispatch",
    "tests/unit/scripts/test_build_images_local.py":
        "the pull request's local image build holds read permissions, no cloud identity and "
        "no checkout credential, and pins its actions",
    "tests/unit/scripts/test_build_images_pr_check.py":
        "a pull request builds without pushing or a cloud identity, and main's build and "
        "push keep their conditions",
    "tests/unit/scripts/test_check_action_pins.py":
        "quick-checks runs the action-pin check",
    "tests/unit/scripts/test_check_closing_references.py":
        "the enable job runs the closing-reference check from the default branch and the "
        "gate refuses on it",
    "tests/unit/scripts/test_check_pr_dependencies.py":
        "the enable job runs the dependency check from the default branch and the gate "
        "fails on its finding",
    "tests/unit/scripts/test_ci_built_images.py":
        "main builds even when a needed check was skipped, and the release is gated on "
        "every job ci-gate needs",
    "tests/unit/scripts/test_ci_fix.py":
        "the CI fixer never checks out or interpolates the pull request it fixes, and runs "
        "only on a red run",
    "tests/unit/scripts/test_ci_fold.py":
        "every required check name still reports from the folded jobs, and a name keeper "
        "reads only its own verdict",
    "tests/unit/scripts/test_ci_once_per_head.py":
        "every required check runs on every pull request, main keeps its push runs and no "
        "lane head runs twice",
    "tests/unit/scripts/test_ci_reuse.py":
        "ci-gate runs the reuse verdict, the reuse lookup's permissions and triggers, and "
        "the release still waits for what was not reused",
    "tests/unit/scripts/test_ci_select.py":
        "the selector's triggers and permissions, and the required check names the ruleset "
        "reads",
    "tests/unit/scripts/test_ci_tfvars_workflow.py":
        "the state bucket is a secret and the plan reads only the fetched tfvars, never the "
        "checkout's",
    "tests/unit/scripts/test_ci_tool_versions.py":
        "every setup-kubectl and setup-uv installs a pinned version",
    "tests/unit/scripts/test_egress_rollout.py":
        "the release rolls swarm-egress only after the relay and gates on it",
    "tests/unit/scripts/test_fast_checks_on_lane_prs.py":
        "the lane rule: which events run which jobs, main-only heavy jobs, and ci-gate's "
        "judgement",
    "tests/unit/scripts/test_flaky_quarantine.py":
        "the gating run deselects the quarantine and cannot be skipped by it",
    "tests/unit/scripts/test_hotfix_superseded.py":
        "a superseded hotfix promotes, applies and deploys nothing",
    "tests/unit/scripts/test_iam_refusal_probe.py":
        "the IAM refusal probe's identity, token scope, by-hand trigger and always-run "
        "revert",
    "tests/unit/scripts/test_image_streaming.py":
        "the image-streaming gate holds the release before anything is promoted",
    "tests/unit/scripts/test_install_trivy.py":
        "trivy is installed through the checksummed script, never its own installer",
    "tests/unit/scripts/test_issue_forms.py":
        "the hotfix label is declared and gated on",
    "tests/unit/scripts/test_join_acceptance_probe.py":
        "the join probe's account settings come from secrets and run only in the smoke job",
    "tests/unit/scripts/test_merge_app_permissions_doc.py":
        "the workflows mint the merge App token",
    "tests/unit/scripts/test_merge_queue_workflows.py":
        "merge-group triggers: required contexts produced once and never skipped, and "
        "nothing that mints a cloud identity, releases or auto-merges runs there",
    "tests/unit/scripts/test_live_relay_rollout.py":
        "the step that rolls the live relay to the release's image runs only behind the "
        "release's gate",
    "tests/unit/scripts/test_plan_text_never_public.py":
        "plan text is never printed beyond its summary line, teed, uploaded or left on "
        "stderr, and the summary masks addresses",
    "tests/unit/scripts/test_plugin_tag.py":
        "only the tag job writes contents, on a push to main only, and the gate waits for "
        "it",
    "tests/unit/scripts/test_pr_image_scan.py":
        "main fills the tool mirror first, ruff is a gated job, and the pull request scans "
        "at the release's trivy pin",
    "tests/unit/scripts/test_private_tfvars.py":
        "every deploying plan passes the private values it wrote",
    "tests/unit/scripts/test_refresh_weights_workflow.py":
        "refresh-weights' triggers, read permissions, App key scope and credential-free "
        "checkout",
    "tests/unit/scripts/test_release_acceptance_job.py":
        "acceptance's triggers, main-only and prod conditions, no environment, and the "
        "sandbox token kept from the suite",
    "tests/unit/scripts/test_release_held_plan_workflow.py":
        "no condition or job output reads a secret, and the CI fixer is gated on its mapped "
        "account",
    "tests/unit/scripts/test_release_newest_only.py":
        "a running release is never cancelled, and a superseded one approves and promotes "
        "nothing",
    "tests/unit/scripts/test_release_size_record.py":
        "the size record writes the job summary and names no token",
    "tests/unit/scripts/test_runner_fallback_workflow.py":
        "the runner fallback's triggers, token scopes and which job reaches the pool",
    "tests/unit/scripts/test_unit_shards.py":
        "every unit-test check name still reports and gates the release",
    "tests/unit/scripts/test_warm_jobs.py":
        "the release warms only after verifying the digests and never fails on it",
    "tests/unit/scripts/test_workflow_needs_result_status.py":
        "a job reading another job's result names a status function, so it cannot be "
        "skipped",
}


# ---------------------------------------------------------------------------
# Values. A Rel is a path relative to the repository root: its known parts
# and whether unknown parts follow (`open`). A Str is a string constant. A
# Param is a function's parameter while its body is read. A Joiner is a
# function that joins one of its parameters onto a path. A Module is an
# imported helper module's names. Anything else is None.


class Rel:
    # depth: of an open path, the parts appended below its unknown part.
    __slots__ = ("parts", "open", "param", "depth")

    def __init__(self, parts: tuple[str, ...], open_: bool = False, param: str | None = None,
                 depth: int = 0):
        self.parts = parts
        self.open = open_
        self.param = param
        self.depth = depth


class Str:
    __slots__ = ("value",)

    def __init__(self, value: str):
        self.value = value


class Param:
    __slots__ = ("name",)

    def __init__(self, name: str):
        self.name = name


class Joiner:
    __slots__ = ("params", "param", "base")

    def __init__(self, params: list[str], param: str, base: tuple[str, ...]):
        self.params = params
        self.param = param
        self.base = base


class Items:
    """A tuple, list or set of constants (strings, paths or tuples of them)."""
    __slots__ = ("items",)

    def __init__(self, items: list):
        self.items = items


class Reader:
    """A function whose body reads one of the trees (head: what it reads)."""
    __slots__ = ("head",)

    def __init__(self, head: str):
        self.head = head


class Module:
    __slots__ = ("env",)

    def __init__(self, env: dict):
        self.env = env


class Partial:
    """A path that cannot be fully resolved but whose visible text shows it
    leaving the test tree: a '..' part, or a guarded root's name (docs,
    .github, Makefile, a *.md) right after the unresolved part. Reported where
    it is READ (READ_METHODS, READ_CALLS, a glob), failing closed; head is the
    root it names, else '..'."""
    __slots__ = ("head",)

    def __init__(self, head: str):
        self.head = head


class Foreign:
    """A path known to be no path of this tree: built from a function's
    parameter (tmp_path, a fixture) or a tempfile directory."""
    __slots__ = ()


FOREIGN = Foreign()
GUARDED_ROOTS = frozenset({"docs", ".github", "Makefile"})


class Opaque:
    """A path whose base is unresolved (no path of the tree, no parameter),
    `depth` parts already appended below it, and nothing visible yet that
    leaves the test tree."""
    __slots__ = ("depth",)

    def __init__(self, depth: int = 0):
        self.depth = depth


def hint(text: str, depth: int = 0) -> tuple[str | None, int]:
    """What the visible text that follows an unresolved part shows, `depth`
    parts already below that part: a guarded root's name right below it, or
    a '..' that climbs above it (its head, else None); and the new depth."""
    for part in PurePosixPath(text).parts:
        if part in ("/", ".", ""):
            continue
        if part == "..":
            depth -= 1
            if depth < 0:
                return "..", depth
            continue
        if depth == 0 and (part in GUARDED_ROOTS or part.endswith(".md")):
            return part, depth
        depth += 1
    return None, depth


def climbs_to_guarded(text: str) -> Partial | None:
    """A relative string read from the working directory, which is no path
    of the tree the scanner knows (an unresolved base): reported when its
    visible text climbs above that directory with '..' and then names a
    guarded root (docs, .github, Makefile, a *.md) right below the climb,
    '../../docs/ci.md'. A relative path that does not climb is the test's own
    working directory's (after monkeypatch.chdir(tmp_path), say): quiet."""
    if text.startswith("/"):
        return None
    parts = PurePosixPath(posixpath.normpath(text)).parts
    if not parts or parts[0] != "..":
        return None
    rest = [part for part in parts if part != ".."]
    if rest and (rest[0] in GUARDED_ROOTS or rest[0].endswith(".md")):
        return Partial(rest[0])
    return None


class FileRel(Rel):
    """A path derived from __file__ that is not yet known to be a directory
    above the repository root (parents beyond the root are None)."""


def wildcard(part: str) -> bool:
    return any(c in part for c in "*?[")


def resolve_parts(base: tuple[str, ...], text: str, pattern: bool = False) -> Rel | None:
    """THE one place a path string is joined to a known path of the tree:
    every call shape (/, joinpath, Path(X, ...), os.path.join, an f-string,
    str + "/...", a joining helper, with_name, glob and rglob) comes through
    here, so a ".." part is resolved the same way whatever call makes it.

    Each ".." drops the part before it, lexically, as os.path.normpath does;
    one that climbs above the repository root, or an absolute text (the
    filesystem's, not the repository's), is no path of the tree: None.

    pattern: text is a glob pattern. A wildcard part names one unknown entry,
    so a ".." after it drops it ("*/../docs" is docs). A wildcard left in the
    last part names files of a known directory (docs/*.md); one left earlier
    leaves the rest unknown: the path is open below its literal prefix.
    Iterative and linear in the text, so a hostile path cannot loop or
    recurse."""
    if text.startswith("/"):
        return None
    resolved = list(base)
    for part in PurePosixPath(text).parts:
        if part == "..":
            if not resolved:
                return None  # climbs above the repository root
            resolved.pop()
        elif part not in (".", ""):
            resolved.append(part)
    if pattern:
        for index, part in enumerate(resolved[:-1]):
            if wildcard(part):
                return Rel(tuple(resolved[:index]), True)
    return Rel(tuple(resolved))


def in_scope(value) -> bool:
    if not isinstance(value, Rel):
        return False
    parts = value.parts
    if not parts:
        return False
    head = parts[0]
    if head == ".github":
        return True
    if head == "docs":
        if len(parts) == 1 or value.open:
            return True
        return not parts[-1].endswith(".json")
    if len(parts) == 1 and not value.open:
        return head == "Makefile" or head.endswith(".md")
    return False


def append(base, extra):
    """base / extra, extra a Str, a Param, an unresolved value or a glob.
    Below an unresolved part the visible text decides (hint): a '..' that
    climbs above it or a guarded root right below it fails closed (Partial)."""
    if isinstance(base, (Param, Foreign)) or isinstance(extra, Foreign):
        return FOREIGN
    if isinstance(base, Partial):
        return base
    if isinstance(extra, Partial):
        return extra
    if not isinstance(base, Rel):
        depth = base.depth if isinstance(base, Opaque) else 0
        if not isinstance(extra, Str):
            return Opaque(0)
        found, depth = hint(extra.value, depth)
        return Partial(found) if found else Opaque(depth)
    if base.open:
        if in_scope(base):
            return Rel(base.parts, True, base.param)
        if not isinstance(extra, Str):
            return Rel(base.parts, True, extra.name if isinstance(extra, Param) else base.param)
        found, depth = hint(extra.value, base.depth)
        return Partial(found) if found else Rel(base.parts, True, base.param, depth)
    if isinstance(extra, Str):
        resolved = resolve_parts(base.parts, extra.value)
        # Above the repository root, or absolute: the filesystem's, not the tree's.
        return resolved if resolved is not None else FOREIGN
    if isinstance(extra, Param):
        return Rel(base.parts, True, extra.name)
    return Rel(base.parts, True)


# ---------------------------------------------------------------------------

PATH_CTORS = {"Path", "PurePath", "PosixPath", "PurePosixPath", "pathlib.Path",
              "pathlib.PurePath", "pathlib.PosixPath", "pathlib.PurePosixPath"}
SAME_VALUE_CALLS = {"str", "os.fspath", "os.path.abspath", "os.path.realpath",
                    "os.path.normpath", "fspath", "abspath", "realpath", "normpath"}
DIRNAME_CALLS = {"os.path.dirname", "dirname"}
JOIN_CALLS = {"os.path.join", "join", "posixpath.join"}
SAME_VALUE_METHODS = {"resolve", "absolute", "expanduser"}
GLOB_METHODS = {"glob", "rglob"}
# Where a half-visible path (Partial) is read: a method of the path, or a call
# whose first argument it is. Elsewhere (a write, a mkdir, data) it is not.
READ_METHODS = frozenset({"read_text", "read_bytes", "open", "iterdir", "walk"})
READ_CALLS = frozenset({"open", "io.open", "builtins.open", "codecs.open", "os.listdir", "listdir",
                        "os.scandir", "scandir", "os.walk", "walk", "glob.glob", "glob.iglob",
                        "shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree"})
# The working directory: a root the scanner cannot resolve (an Opaque base),
# held under the half-visible rule in every file.
CWD_CALLS = frozenset({"Path.cwd", "pathlib.Path.cwd", "os.getcwd", "getcwd"})
# A temporary directory is no path of the tree (besides any tempfile.*).
TEMP_CALLS = frozenset({"mkdtemp", "mkstemp", "gettempdir", "TemporaryDirectory", "NamedTemporaryFile"})
# A loop, comprehension or parametrize over more constants than this is read
# once, its variable unknown: it bounds the work on a long table of data.
MAX_ITEMS = 64
# A path's name, stem or suffix, or its place relative to another, reads
# nothing (a message that names the doc it checked).
NAME_ONLY = frozenset({"name", "stem", "suffix", "suffixes", "relative_to", "parts"})
# The expressions that can hold a path; the rest are only walked through.
PATH_NODES = (ast.Name, ast.Attribute, ast.Subscript, ast.BinOp, ast.Call, ast.JoinedStr,
              ast.Constant)
# A file whose text holds no string that starts with a tree's name or ends in
# .md, and that imports no helper under tests/ that does, builds no path to
# the trees: it is not parsed.
TOKENS = re.compile(r"""["'/](?:docs|\.github|Makefile)\b|\.md["']|["'/]\.\.(?:["'/]|$)""", re.M)
ANCHOR = re.compile(r"__file__")
# What a file that never names __file__ needs to read through the working
# directory: a cwd call (CWD_CALLS) or a quoted '..' part.
CWD_TOKENS = re.compile(r"""\bcwd\(|getcwd\(|["'/]\.\.(?:["'/]|$)""", re.M)
IMPORT_LINE = re.compile(r"^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import[ \t]+\(?([^)\n]*)|import[ \t]+([\w.]+))",
                         re.M)


def dotted(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = dotted(node.value)
        return f"{inner}.{node.attr}" if inner else None
    return None


class Scanner:
    def __init__(self, root: Path):
        self.root = root
        self.modules: dict[str, dict] = {}
        self.busy: set[str] = set()
        self.found_modules: dict = {}
        self.heads: dict[str, frozenset[str]] = {}
        # Per file, the heads read on each reported line.
        self.line_heads: dict[str, dict[int, frozenset[str]]] = {}
        self.tainted: dict[tuple, bool] = {}

    def may_read(self, rel: str, text: str) -> bool:
        """Whether a file can hold a read at all: it (or a helper module
        under tests/ it imports, transitively) names one of the trees or a
        '..' part. Most test files do not, and are not parsed: it keeps the
        whole-tree run in a guard's budget. A file that never names
        `__file__` is parsed too when it (or such a helper) also shows a
        working-directory root, Path.cwd(), os.getcwd() or a quoted '..'
        part: the only bases it can read through (CWD_TOKENS)."""
        return self.reaches(rel, text, TOKENS) and (
            self.reaches(rel, text, ANCHOR) or self.reaches(rel, text, CWD_TOKENS))

    def reaches(self, rel: str, text: str, tokens: re.Pattern) -> bool:
        key = (rel, tokens.pattern)
        if key in self.tainted:
            return self.tainted[key]
        self.tainted[key] = False
        result = bool(tokens.search(text))
        if not result:
            for found in self.helpers(rel, text):
                try:
                    other = (self.root / found).read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    continue
                if self.reaches(found, other, tokens):
                    result = True
                    break
        self.tainted[key] = result
        return result

    def helpers(self, rel: str, text: str) -> list[str]:
        """The modules under tests/ a file imports, read from its import lines."""
        found: list[str] = []
        for match in IMPORT_LINE.finditer(text):
            module = match.group(1) or match.group(3)
            level = len(module) - len(module.lstrip("."))
            names = [module.lstrip(".")]
            if match.group(2):
                names += [f"{names[0]}.{n.strip().split()[0]}".lstrip(".")
                          for n in match.group(2).split(",") if n.strip().split()]
            for name in names:
                if not name and not level:
                    continue
                module_rel = self.find_module(rel, name, level)
                if module_rel and module_rel != rel:
                    found.append(module_rel)
        return found

    # -- module resolution ------------------------------------------------
    def find_module(self, rel: str, name: str, level: int) -> str | None:
        key = (str(PurePosixPath(rel).parent), name, level)
        if key not in self.found_modules:
            self.found_modules[key] = self._find_module(rel, name, level)
        return self.found_modules[key]

    def _find_module(self, rel: str, name: str, level: int) -> str | None:
        here = PurePosixPath(rel).parent
        dotted_path = PurePosixPath(*name.split(".")) if name else None
        candidates: list[PurePosixPath] = []
        if level:
            base = here
            for _ in range(level - 1):
                base = base.parent
            candidates.append(base / dotted_path if dotted_path else base)
        elif dotted_path:
            directory = here
            while True:
                candidates.append(directory / dotted_path)
                if str(directory) in (".", ""):
                    break
                directory = directory.parent
        for cand in candidates:
            for file in (f"{cand}.py", f"{cand}/__init__.py"):
                if file.startswith("tests/") and (self.root / file).is_file():
                    return file
        return None

    def module_env(self, rel: str) -> dict:
        if rel in self.modules:
            return self.modules[rel]
        try:
            text = (self.root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        if not (self.reaches(rel, text, ANCHOR) or self.reaches(rel, text, TOKENS)):
            # A helper that neither reaches __file__ nor names a tree or a
            # '..' part holds no path this scanner can see.
            self.modules[rel] = {}
            return {}
        if rel in self.busy:
            return {}
        self.busy.add(rel)
        try:
            tree = ast.parse((self.root / rel).read_text(encoding="utf-8"))
        # RecursionError: nesting too deep for CPython to parse; it cannot
        # compile the file either, so the file runs and reads nothing.
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError, RecursionError):
            tree = None
        env: dict = {}
        if tree is not None:
            env = self.run_module(rel, tree, report=False, text=text)[1]
        self.busy.discard(rel)
        self.modules[rel] = env
        return env

    def run_module(self, rel: str, tree: ast.Module, report: bool,
                   text: str) -> tuple[FileScan, dict]:
        """Two passes: the first binds the module's names to their last
        values, the second reads the file with function bodies seeing them."""
        first: dict = {}
        anchored = self.reaches(rel, text, ANCHOR)
        scan = FileScan(self, rel, tree, report=report, anchored=anchored)
        scan.run(first)
        # Most files bind nothing a function uses after the function: the
        # first pass is the answer, and the whole-tree run stays in budget.
        if not any(scan.stale(node, before, first) for node, before in scan.seen.items()):
            return scan, first
        scan = FileScan(self, rel, tree, report=report, final=first, anchored=anchored)
        env: dict = {}
        scan.run(env)
        return scan, env

    # -- a file -------------------------------------------------------------
    def scan(self, rel: str) -> list[tuple[int, str]]:
        try:
            text = (self.root / rel).read_text(encoding="utf-8")
            if not self.may_read(rel, text):
                return []
            tree = ast.parse(text)
        # RecursionError: nesting too deep for CPython to parse; it cannot
        # compile the file either, so the file runs and reads nothing.
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError, RecursionError):
            return []
        scan, env = self.run_module(rel, tree, report=True, text=text)
        self.heads[rel] = frozenset(scan.heads)
        self.line_heads[rel] = {n: frozenset(h) for n, h in scan.line_heads.items()}
        self.modules.setdefault(rel, env)
        lines = text.splitlines()
        return sorted({(n, lines[n - 1].strip() if n <= len(lines) else "") for n in scan.found})


class FileScan:
    def __init__(self, scanner: Scanner, rel: str, tree: ast.Module, report: bool,
                 final: dict | None = None, anchored: bool = True):
        self.scanner = scanner
        # Whether the file (or a helper under tests/ it imports) names
        # __file__. One that does not holds no path of the tree but the
        # working directory's: only a working-directory root (CWD_CALLS, a
        # relative string) is an unresolved base there; any other unknown
        # value (an object's attribute, a fixture's path) reads nothing.
        self.anchored = anchored
        # The module's names as they stand once it is imported (a first pass):
        # what a function body sees when pytest calls it, so a constant or a
        # helper defined after the function, or reassigned, is its last value.
        self.final = final or {}
        self.depth = 0
        # Per module-level function, the names its body loads as they stood
        # where it was defined: run_module compares them with their last values.
        self.seen: dict[ast.AST, dict] = {}
        self.rel = rel
        self.tree = tree
        self.report = report
        self.found: set[int] = set()
        # The first part of each path found: docs, .github, a root file.
        self.heads: set[str] = set()
        # The heads read on each line found: a listed guard may read .github only.
        self.line_heads: dict[int, set[str]] = {}
        # The head of every finding in order, so a function knows its own.
        self.reads: list[str] = []
        # Built on the first finding: most files parsed have none.
        self._parents: dict[ast.AST, ast.AST] | None = None
        # Expressions whose value is assigned to a single name: reported where used.
        self.assigned: set[ast.AST] = set()
        self.joiner_hits: list[tuple[str, tuple[str, ...]]] = []
        # Values of expressions, per environment, while one statement is read.
        self.cache: dict = {}
        self.alive: list[dict] = []

    @staticmethod
    def stale(node: ast.AST, before: dict, last: dict) -> bool:
        """Whether a module-level function loads a name whose last value is
        not the one it had where the function was defined."""
        changed = {k for k, v in last.items() if before.get(k) is not v}
        if not changed:
            return False
        return any(isinstance(n, ast.Name) and n.id in changed and isinstance(n.ctx, ast.Load)
                   for n in ast.walk(node))

    @property
    def parents(self) -> dict[ast.AST, ast.AST]:
        if self._parents is None:
            self._parents = {}
            for node in ast.walk(self.tree):
                for child in ast.iter_child_nodes(node):
                    self._parents[child] = node
        return self._parents

    def run(self, env: dict) -> None:
        self.block(self.tree.body, env)

    # -- statements ---------------------------------------------------------
    def block(self, body: list[ast.stmt], env: dict) -> None:
        for stmt in body:
            self.stmt(stmt, env)

    def stmt(self, stmt: ast.stmt, env: dict) -> None:
        self.cache.clear()
        self.alive.clear()
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            self.imports(stmt, env)
            return
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for deco in stmt.decorator_list:
                self.expressions(deco, env)
            env[stmt.name] = self.function(stmt, stmt.args, stmt.body, env)
            return
        if (isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Lambda)
                and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)):
            # NAME = lambda params: body is read like the def it stands for.
            value = stmt.value
            env[stmt.targets[0].id] = self.function(value, value.args, [ast.Return(value=value.body)], env)
            return
        if isinstance(stmt, ast.ClassDef):
            for deco in stmt.decorator_list:
                self.expressions(deco, env)
            self.block(stmt.body, dict(env))
            env[stmt.name] = None
            return
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            value = stmt.value
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            if value is None:
                return
            if len(targets) == 1 and isinstance(targets[0], ast.Name):
                self.assigned.add(value)
            self.expressions(value, env)
            resolved = self.eval(value, env)
            for target in targets:
                self.bind(target, resolved, env)
            return
        if isinstance(stmt, (ast.For, ast.AsyncFor)):
            self.expressions(stmt.iter, env)
            items = self.constant_items(stmt.iter, env)
            if isinstance(stmt.target, ast.Name):
                env[stmt.target.id] = items[0] if len(items) == 1 else None
                if len(items) > 1:
                    # Read the body once per constant, in order, in the
                    # enclosing scope as Python runs it: a name the body
                    # rebinds (p = p / part) carries into the next pass and
                    # past the loop.
                    for item in items:
                        env[stmt.target.id] = item
                        self.block(stmt.body, env)
                    env[stmt.target.id] = None
                    self.block(stmt.orelse, env)
                    return
            else:
                self.bind(stmt.target, None, env)
            self.block(stmt.body, env)
            self.block(stmt.orelse, env)
            return
        if isinstance(stmt, (ast.With, ast.AsyncWith)):
            for item in stmt.items:
                self.expressions(item.context_expr, env)
                if item.optional_vars is not None:
                    # with tempfile.TemporaryDirectory() as d: d is no path of the tree.
                    foreign = isinstance(self.eval(item.context_expr, env), Foreign)
                    self.bind(item.optional_vars, FOREIGN if foreign else None, env)
            self.block(stmt.body, env)
            return
        if isinstance(stmt, ast.Try) or type(stmt).__name__ == "TryStar":
            self.block(stmt.body, env)
            for handler in stmt.handlers:
                if handler.name:
                    env[handler.name] = None
                self.block(handler.body, env)
            self.block(stmt.orelse, env)
            self.block(stmt.finalbody, env)
            return
        if isinstance(stmt, (ast.If, ast.While)):
            self.expressions(stmt.test, env)
            self.block(stmt.body, env)
            self.block(stmt.orelse, env)
            return
        if type(stmt).__name__ == "Match":
            self.expressions(stmt.subject, env)
            for case in stmt.cases:
                self.block(case.body, env)
            return
        for child in ast.iter_child_nodes(stmt):
            if isinstance(child, ast.expr):
                self.expressions(child, env)
            elif isinstance(child, ast.stmt):
                self.stmt(child, env)
        if isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
            env[stmt.target.id] = None

    def function(self, node: ast.AST, args: ast.arguments, body: list[ast.stmt], env: dict):
        """A def (or a lambda bound to a name): its body read once with each
        parameter a Param, and once per @pytest.mark.parametrize case. What
        calling it gives: a Joiner when it joins a parameter onto a path, a
        Reader when its body reads, else None."""
        for default in args.defaults + [d for d in args.kw_defaults if d is not None]:
            self.expressions(default, env)
        params = [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs]
        local = dict(env)
        if self.depth == 0:
            local.update(self.final)
            self.seen.setdefault(node, dict(env))
        for name in params:
            local[name] = Param(name)
        before = len(self.joiner_hits)
        reads_before = len(self.reads)
        self.depth += 1
        try:
            self.block(body, local)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for case in self.parametrized(node, env):
                    self.block(body, {**local, **case})
        finally:
            self.depth -= 1
        hits = self.joiner_hits[before:]
        del self.joiner_hits[before:]
        for param, base in hits:
            if param in params:
                return Joiner(params, param, base)
        if len(self.reads) > reads_before:
            # A function whose body reads: calling it reads too.
            # Its head is one it reads past CI YAML if there is one, so a
            # listed guard calling it is still held to CI YAML only.
            read = self.reads[reads_before:]
            return Reader(next((h for h in read if h != ".github"), read[0]))
        return None

    def bind(self, target: ast.AST, value, env: dict) -> None:
        if isinstance(target, ast.Name):
            env[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self.bind(elt, None, env)
        elif isinstance(target, ast.Starred):
            self.bind(target.value, None, env)

    def imports(self, stmt: ast.stmt, env: dict) -> None:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                found = self.scanner.find_module(self.rel, alias.name, 0)
                if alias.asname:
                    env[alias.asname] = Module(self.scanner.module_env(found)) if found else None
                else:
                    head = alias.name.split(".")[0]
                    if found and "." not in alias.name:
                        env[head] = Module(self.scanner.module_env(found))
                    else:
                        env.setdefault(head, None)
            return
        assert isinstance(stmt, ast.ImportFrom)
        found = self.scanner.find_module(self.rel, stmt.module or "", stmt.level)
        source = self.scanner.module_env(found) if found else {}
        for alias in stmt.names:
            if alias.name == "*":
                env.update(source)
                continue
            name = alias.asname or alias.name
            if alias.name in source:
                env[name] = source[alias.name]
                continue
            sub = None
            if found:
                prefix = (stmt.module + ".") if stmt.module else ""
                sub = self.scanner.find_module(self.rel, prefix + alias.name, stmt.level)
            env[name] = Module(self.scanner.module_env(sub)) if sub else None

    def constant_items(self, node: ast.AST, env: dict) -> list:
        value = self.eval(node, env)
        if isinstance(value, Items) and len(value.items) <= MAX_ITEMS:
            return value.items
        return []

    def parametrized(self, stmt: ast.FunctionDef | ast.AsyncFunctionDef, env: dict) -> list[dict]:
        """One binding of the parameters per case of each
        @pytest.mark.parametrize whose names and constant values resolve."""
        cases: list[dict] = [{}]
        for deco in stmt.decorator_list:
            if not (isinstance(deco, ast.Call) and (dotted(deco.func) or "").endswith("parametrize")
                    and len(deco.args) >= 2):
                continue
            names = self.eval(deco.args[0], env)
            if isinstance(names, Str):
                names_list = [n.strip() for n in names.value.split(",") if n.strip()]
            elif isinstance(names, Items) and all(isinstance(n, Str) for n in names.items):
                names_list = [n.value for n in names.items]
            else:
                continue
            bindings: list[dict] = []
            for item in self.constant_items(deco.args[1], env):
                if len(names_list) == 1:
                    bindings.append({names_list[0]: item})
                elif isinstance(item, Items) and len(item.items) == len(names_list):
                    bindings.append(dict(zip(names_list, item.items)))
            if bindings and len(cases) * len(bindings) <= MAX_ITEMS:
                cases = [{**case, **b} for case in cases for b in bindings]
        return cases if cases != [{}] else []

    # -- expressions --------------------------------------------------------
    def expressions(self, node: ast.AST, env: dict) -> None:
        """Report every maximal in-scope path expression under node."""
        self.cache.clear()
        self.alive.clear()
        self.visit(node, env)

    def visit(self, node: ast.AST, env: dict) -> None:
        # Depth-first, pre-order, with an explicit stack: a long `/` chain
        # (ROOT / ".." / ".." / ... thousands deep) is no recursion limit.
        stack = [(node, env)]
        while stack:
            node, env = stack.pop()
            if isinstance(node, ast.Lambda):
                local = dict(env)
                for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
                    local[arg.arg] = None
                self.alive.append(local)
                stack.append((node.body, local))
                continue
            if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                self.comprehension(node, env)
                continue
            if isinstance(node, PATH_NODES) and not (
                    isinstance(node, ast.Constant)
                    and not (isinstance(node.value, str) and ".." in node.value)):
                # A constant is checked only as a relative string that climbs.
                self.check(node, env)
            stack.extend((child, env) for child in reversed(list(ast.iter_child_nodes(node))))

    def comprehension(self, node, env: dict) -> None:
        local = dict(env)
        cases: list[dict] = []
        for number, gen in enumerate(node.generators):
            self.visit(gen.iter, local)
            items = self.constant_items(gen.iter, local) if number == 0 else []
            if items and isinstance(gen.target, ast.Name):
                cases = [{gen.target.id: item} for item in items]
            self.bind(gen.target, None, local)
        parts = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        parts += [cond for gen in node.generators for cond in gen.ifs]
        for case in [{}] + cases:
            scope = {**local, **case}
            # Held while the cache is: a freed dict's id could name the next.
            self.alive.append(scope)
            for part in parts:
                self.visit(part, scope)

    def check(self, node: ast.expr, env: dict) -> None:
        value = self.eval(node, env)
        if isinstance(value, Rel) and value.param is not None:
            self.joiner_hits.append((value.param, value.parts))
        if node in self.assigned:
            return
        if isinstance(value, Str):
            # A relative string read where it stands: from the working directory.
            climb = climbs_to_guarded(value.value) if ".." in value.value else None
            if climb is not None and self.read_site(node):
                self.hit(node, climb.head)
            return
        if isinstance(value, Partial):
            # Half visible: fail closed, but only where it is read.
            if self.read_site(node):
                self.hit(node, value.head)
            return
        if in_scope(value) and not self.absorbed(node, env):
            parent = self.parents.get(node)
            if isinstance(parent, ast.Attribute) and parent.attr in NAME_ONLY:
                return
            self.hit(node, value.parts[0])

    def hit(self, node: ast.expr, head: str) -> None:
        self.found.add(node.lineno)
        self.heads.add(head)
        self.line_heads.setdefault(node.lineno, set()).add(head)
        self.reads.append(head)

    def read_site(self, node: ast.expr) -> bool:
        """Whether node is read where it stands: the receiver of a read
        method, the first argument of a read call, or a glob."""
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in GLOB_METHODS):
            return True
        parent = self.parents.get(node)
        if isinstance(parent, ast.Attribute) and parent.value is node and parent.attr in READ_METHODS:
            return isinstance(self.parents.get(parent), ast.Call)
        if isinstance(parent, ast.Call) and parent.args and parent.args[0] is node:
            return dotted(parent.func) in READ_CALLS
        return False

    def absorbed(self, node: ast.AST, env: dict) -> bool:
        """Whether an enclosing expression carries this path further: only
        the outermost path expression is reported."""
        child = node
        parent = self.parents.get(child)
        while isinstance(parent, (ast.expr, ast.keyword)):
            # A path carried into a longer path is judged there (ROOT / "docs"
            # inside ROOT / "docs" / "data.json" reads no prose).
            if isinstance(parent, ast.expr) and isinstance(self.eval(parent, env), Rel):
                return True
            if isinstance(parent, ast.Call) and child is not parent.func:
                # An argument of a call that is no path: the read is here.
                return False
            child, parent = parent, self.parents.get(parent)
        return False

    def eval(self, node: ast.AST, env: dict):
        key = (node, id(env))
        if key in self.cache:
            return self.cache[key]
        try:
            value = self._eval(node, env)
        except RecursionError:
            value = None
        self.cache[key] = value
        return value

    def _eval(self, node: ast.AST, env: dict):
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            items = [self.eval(elt, env) for elt in node.elts]
            if items and all(isinstance(i, (Str, Rel, Items)) for i in items):
                return Items(items)
            return None
        if isinstance(node, ast.Constant):
            return Str(node.value) if isinstance(node.value, str) else None
        if isinstance(node, ast.Name):
            if node.id == "__file__":
                return FileRel(tuple(PurePosixPath(self.rel).parts))
            return env.get(node.id)
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and isinstance(env.get(node.value.id), Module):
                return env[node.value.id].env.get(node.attr)
            if node.attr == "parent":
                return self.up(self.eval(node.value, env), 1)
            if isinstance(self.eval(node.value, env), (Param, Foreign)):
                return FOREIGN  # request.path, a fixture's attribute
            if node.attr in ("name", "stem"):
                value = self.eval(node.value, env)
                if isinstance(value, Rel) and value.parts and not value.open:
                    name = value.parts[-1]
                    return Str(name if node.attr == "name" or "." not in name else name.rsplit(".", 1)[0])
            return None
        if isinstance(node, ast.Subscript):
            if isinstance(node.value, ast.Attribute) and node.value.attr == "parents":
                index = node.slice
                if isinstance(self.eval(node.value.value, env), (Param, Foreign, Partial)):
                    return self.up(self.eval(node.value.value, env), 1)
                if isinstance(index, ast.Constant) and isinstance(index.value, int):
                    return self.up(self.eval(node.value.value, env), index.value + 1)
            return None
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Div):
                return self.div_chain(node, env)
            if isinstance(node.op, ast.Add):
                return self.plus_chain(node, env)
            return None
        if isinstance(node, ast.JoinedStr):
            return self.fstring(node, env)
        if isinstance(node, ast.Call):
            return self.call(node, env)
        return None

    def div_chain(self, node: ast.BinOp, env: dict):
        """A / B / C ... evaluated along its left spine without recursion, each
        step cached, so a chain thousands of parts long neither overflows the
        stack nor costs more than one pass."""
        spine = []
        while (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)
               and (node, id(env)) not in self.cache):
            spine.append(node)
            node = node.left
        value = self.eval(node, env)
        for step in reversed(spine):
            value = self.join(value, self.eval(step.right, env))
            self.cache[(step, id(env))] = value
        return value

    def up(self, value, levels: int):
        if isinstance(value, (Param, Foreign)):
            return FOREIGN
        if isinstance(value, Partial):
            return value
        if isinstance(value, Opaque):
            # Climbing above the unknown part leaves what can be seen: fail closed.
            return Opaque(value.depth - levels) if levels <= value.depth else Partial("..")
        if not isinstance(value, Rel) or value.open:
            return None
        if levels > len(value.parts):
            return FOREIGN  # above the repository root
        parts = value.parts[: len(value.parts) - levels]
        return Rel(parts)

    def join(self, base, extra):
        if base is None and not self.anchored:
            return None  # an unknown value in a file with no tree path: no base
        if isinstance(base, Str):
            # A join of constants is a constant: Path(UP) / "docs".
            return Str(posixpath.join(base.value, extra.value)) if isinstance(extra, Str) else None
        if isinstance(base, Rel) and isinstance(extra, Rel):
            return None
        if isinstance(base, (Items, Joiner, Reader, Module)):
            return None
        return append(base, extra)

    def fstring(self, node: ast.JoinedStr, env: dict):
        """Every placeholder is evaluated: a constant one (a module-level
        string, Path or f-string constant) is text like the literal parts."""
        pieces = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                pieces.append(Str(str(value.value)))
            elif value.format_spec is None and value.conversion in (-1, ord("s")):
                pieces.append(self.eval(value.value, env))
            else:
                pieces.append(None)
        return self.concat(pieces)

    def plus_chain(self, node: ast.BinOp, env: dict):
        """A + B + C ... as string concatenation, along its left spine
        without recursion."""
        operands = []
        while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            operands.append(node.right)
            node = node.left
        operands.append(node)
        values = [self.eval(o, env) for o in reversed(operands)]
        if all(isinstance(v, Items) for v in values):
            return Items([i for v in values for i in v.items])
        return self.concat(values)

    def concat(self, pieces: list):
        """The text of pieces joined as strings (an f-string, a + chain).
        A path of the tree first, then text that starts with "/": the path
        joined to it. Each unresolved piece is an unknown part; the text after
        it is appended below it (append decides, failing closed)."""
        if all(isinstance(v, Str) for v in pieces):
            return Str("".join(v.value for v in pieces))
        first = pieces[0]
        if isinstance(first, (Param, Foreign)):
            return FOREIGN
        if isinstance(first, Partial):
            return first
        if isinstance(first, Str):
            return None  # a relative string: no path of the tree
        if first is None and not self.anchored:
            return None  # an unknown value in a file with no tree path: no base
        text = ""
        rest: list = []
        for index, value in enumerate(pieces[1:], 1):
            if not isinstance(value, Str):
                rest = pieces[index:]
                break
            text += value.value
        if isinstance(first, Rel):
            if text and not text.startswith("/"):
                return None  # f"{ROOT}x": glued to the root's own name
            text = text.lstrip("/")
            if not rest:
                return append(first, Str(text))
            # The last part is cut by a placeholder: keep only the whole parts.
            value = append(first, Str(text.rsplit("/", 1)[0])) if "/" in text else first
        else:
            # An unresolved first piece: everything after it is below it.
            value = first if isinstance(first, Opaque) else Opaque(0)
            rest = pieces[1:]
        glued = True
        for piece in rest:
            if isinstance(piece, Str):
                tail = piece.value
                if glued and not tail.startswith("/"):
                    # The first part is glued to the unknown before it.
                    tail = tail.split("/", 1)[1] if "/" in tail else ""
                value = append(value, Str(tail))
                glued = False
            else:
                value = append(value, piece if isinstance(piece, (Foreign, Partial)) else None)
                glued = True
        return value

    def call(self, node: ast.Call, env: dict):
        name = dotted(node.func)
        args: list = []
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                # f(*PARTS): a tuple or list of constants is its items.
                spread = self.eval(arg.value, env)
                if isinstance(spread, Items) and len(spread.items) <= MAX_ITEMS:
                    args.extend(spread.items)
                else:
                    args.append(None)
            else:
                args.append(self.eval(arg, env))
        if name in PATH_CTORS or name in JOIN_CALLS:
            if not args:
                return None
            value = args[0]
            if isinstance(value, Str):
                # Path("../../docs") or os.path.join("..", "docs"): a relative
                # string, resolved where it is joined to a known path.
                if all(isinstance(a, Str) for a in args):
                    return Str(posixpath.join(*(a.value for a in args)))
                return None
            for extra in args[1:]:
                value = self.join(value, extra)
            return value
        if name in CWD_CALLS and not args:
            return Opaque(0)
        if name in SAME_VALUE_CALLS and len(args) == 1:
            if isinstance(args[0], Param):
                return FOREIGN
            return args[0] if isinstance(args[0], (Rel, Partial, Foreign, Opaque)) else None
        if name in DIRNAME_CALLS and len(args) == 1:
            return self.up(args[0], 1)
        if name is not None and (name.startswith("tempfile.") or name in TEMP_CALLS):
            return FOREIGN
        if isinstance(node.func, ast.Attribute):
            method = node.func.attr
            if method in SAME_VALUE_METHODS:
                return self.eval(node.func.value, env)
            if method == "joinpath":
                value = self.eval(node.func.value, env)
                for extra in args:
                    value = self.join(value, extra)
                return value
            if method in GLOB_METHODS and len(args) == 1:
                if name in READ_CALLS:
                    # glob.glob("../docs/*.md"): relative to the working directory.
                    return climbs_to_guarded(args[0].value) if isinstance(args[0], Str) else None
                base = self.eval(node.func.value, env)
                if isinstance(base, Str):
                    # Path("../..").glob("docs/*.md"): from the working directory.
                    if not isinstance(args[0], Str):
                        return None
                    return climbs_to_guarded(posixpath.join(base.value, args[0].value))
                if base is None and not self.anchored:
                    return None  # an unknown value in a file with no tree path
                if not isinstance(base, Rel) or base.open:
                    return append(base, args[0]) if isinstance(args[0], Str) else None
                if isinstance(args[0], Str):
                    if not PurePosixPath(args[0].value).parts:
                        return None  # an empty pattern globs nothing
                    return resolve_parts(base.parts, args[0].value, pattern=True)
                return None
            if method == "with_name" and args and isinstance(args[0], Str):
                value = self.up(self.eval(node.func.value, env), 1)
                return append(value, args[0]) if value is not None else None
            if isinstance(self.eval(node.func.value, env), (Param, Foreign)):
                return FOREIGN  # tmp_path_factory.mktemp(...), a fixture's method
        target = self.eval(node.func, env)
        if isinstance(target, Reader):
            return Rel((target.head,), target.head in ("docs", ".github"))
        if isinstance(target, Joiner):
            arg = None
            index = target.params.index(target.param)
            if index < len(args):
                arg = args[index]
            for kw in node.keywords:
                if kw.arg == target.param:
                    arg = self.eval(kw.value, env)
            if isinstance(arg, Str):
                return append(Rel(target.base), arg)
            if isinstance(arg, Param):
                # A helper that hands its own parameter on is a joiner too.
                return Rel(target.base, True, arg.name)
            if isinstance(arg, Rel) and not arg.parts:
                return None
        # Anything else made from a parameter or a temporary directory
        # (_sandbox(tmp_path)) is that value's: no path of the tree.
        if any(isinstance(a, (Param, Foreign)) for a in args) or any(
                isinstance(self.eval(kw.value, env), (Param, Foreign)) for kw in node.keywords):
            return FOREIGN
        return None


# ---------------------------------------------------------------------------
# JavaScript and TypeScript tests. The same rule holds a console test
# (apps/swarm-ui's vitest and node:test files, tests/**/*.mjs): it may not
# build a path of this repository to docs prose, .github/, a root *.md or the
# Makefile. A JS/TS file is tokenized (strings, templates, regex literals and
# comments told apart) and its path expressions are evaluated from the file's
# own place: __dirname, import.meta.dirname, import.meta.url (and
# dirname(fileURLToPath(import.meta.url)), new URL(rel, import.meta.url)),
# join/resolve (bare, path. or posix.) of those with string parts, a template
# that starts with ${NAME}, and a name bound once by const/let/var to such an
# expression. A JS/TS path is reported where it is BUILT, not where it is read:
# a test that names a doc's path in a message spells it as a string instead.
# It is a lower bound too: an imported name, process.cwd() or a path handed
# in by a fixture is not followed.

JS_SUFFIXES = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx")
JS_TEST_DIRS = frozenset({"tests", "test", "__tests__"})
JS_PATH_CALLS = {"join", "resolve", "path.join", "path.resolve", "posix.join", "posix.resolve",
                 "path.posix.join", "path.posix.resolve", "pathJoin", "pathResolve"}
JS_DIRNAME_CALLS = {"dirname", "path.dirname", "posix.dirname", "path.posix.dirname"}
JS_SAME_CALLS = {"fileURLToPath", "url.fileURLToPath", "normalize", "path.normalize", "String"}
JS_SAME_ATTRS = {"pathname", "href"}
# A '/' after one of these starts a regex literal, not a division.
JS_REGEX_AFTER_WORDS = frozenset({"return", "typeof", "case", "do", "else", "in", "of", "new",
                                  "delete", "void", "throw", "instanceof", "yield", "await"})
# A JS/TS file that names none of the trees and no root anchor is not tokenized.
JS_TOKENS = re.compile(r"""docs|\.github|Makefile|\.md\b""")
JS_ANCHOR = re.compile(r"__dirname|__filename|import\.meta")
JS_ID_START = re.compile(r"[A-Za-z_$]")
JS_ID = re.compile(r"[A-Za-z0-9_$]*")


def is_js_test(rel: str) -> bool:
    """A JS/TS test file: under a tests/, test/ or __tests__/ directory, or
    named *.test.* / *.spec.*, and not under node_modules."""
    if not rel.endswith(JS_SUFFIXES):
        return False
    parts = PurePosixPath(rel).parts
    if "node_modules" in parts:
        return False
    name = parts[-1]
    return bool(JS_TEST_DIRS.intersection(parts[:-1])) or ".test." in name or ".spec." in name


class JsPath:
    """A path of the repository: its parts from the root, whether unknown
    parts follow (`open`) and whether it names a directory (`dir`, for a URL
    that a further `new URL(rel, it)` resolves against)."""
    __slots__ = ("parts", "open", "dir")

    def __init__(self, parts: tuple[str, ...], open_: bool = False, dir_: bool = True):
        self.parts = parts
        self.open = open_
        self.dir = dir_


def js_tokens(text: str) -> list[tuple[str, str, int]]:
    """(kind, value, line) for each token: id, str (its text, escapes kept),
    tpl (its raw text between the backticks), num, re and p (punctuation)."""
    out: list[tuple[str, str, int]] = []
    i, n, line = 0, len(text), 1

    def regex_ok() -> bool:
        if not out:
            return True
        kind, value, _ = out[-1]
        if kind in ("str", "tpl", "num", "re"):
            return False
        if kind == "id":
            return value in JS_REGEX_AFTER_WORDS
        return value not in (")", "]", "}")

    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
        elif c in " \t\r\f\v":
            i += 1
        elif text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end < 0 else end
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            end = n if end < 0 else end + 2
            line += text.count("\n", i, end)
            i = end
        elif c in "'\"":
            start, j = line, i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            out.append(("str", text[i + 1:j], start))
            i = j + 1
        elif c == "`":
            start, j, depth = line, i + 1, 0
            while j < n:
                ch = text[j]
                if ch == "\\":
                    j += 2
                    continue
                if depth == 0 and ch == "`":
                    break
                if text.startswith("${", j):
                    depth += 1
                    j += 2
                    continue
                if depth and ch == "}":
                    depth -= 1
                elif depth and ch == "{":
                    depth += 1
                j += 1
            raw = text[i + 1:j]
            line += raw.count("\n")
            out.append(("tpl", raw, start))
            i = j + 1
        elif c == "/" and regex_ok():
            j, in_class = i + 1, False
            while j < n and text[j] != "\n":
                ch = text[j]
                if ch == "\\":
                    j += 2
                    continue
                if ch == "[":
                    in_class = True
                elif ch == "]":
                    in_class = False
                elif ch == "/" and not in_class:
                    break
                j += 1
            j += 1
            while j < n and text[j].isalpha():
                j += 1
            out.append(("re", text[i:j], line))
            i = j
        elif JS_ID_START.match(c):
            m = JS_ID.match(text, i + 1)
            end = m.end() if m else i + 1
            out.append(("id", text[i:end], line))
            i = end
        elif c.isdigit():
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] in "._"):
                j += 1
            out.append(("num", text[i:j], line))
            i = j
        elif text.startswith("?.", i) and not text[i + 2:i + 3].isdigit():
            out.append(("p", ".", line))
            i += 2
        elif text.startswith("...", i):
            out.append(("p", "...", line))
            i += 3
        else:
            out.append(("p", c, line))
            i += 1
    return out


class JsScan:
    def __init__(self, rel: str, text: str):
        self.toks = js_tokens(text)
        here = PurePosixPath(rel)
        self.file = JsPath(tuple(here.parts), dir_=False)
        self.dir = JsPath(tuple(here.parent.parts))
        self.env: dict[str, object] = {}
        self.found: set[int] = set()

    # -- values ---------------------------------------------------------------
    @staticmethod
    def walk(base, text: str):
        """base joined with the relative path text; None above the root."""
        if not isinstance(base, JsPath) or text.startswith("/"):
            return None
        if base.open:
            return JsPath(base.parts, True)
        parts = list(base.parts)
        for part in text.split("/"):
            if part in ("", "."):
                continue
            if part == "..":
                if not parts:
                    return None
                parts.pop()
            else:
                parts.append(part)
        return JsPath(tuple(parts), dir_=text.endswith("/") or text in ("", ".", ".."))

    def dotted(self, i: int) -> tuple[str, int]:
        """The dotted name starting at token i, and the index after it."""
        names = [self.toks[i][1]]
        j = i + 1
        while (j + 1 < len(self.toks) and self.toks[j] == ("p", ".", self.toks[j][2])
               and self.toks[j + 1][0] == "id"):
            names.append(self.toks[j + 1][1])
            j += 2
        return ".".join(names), j

    def args(self, i: int) -> tuple[list[list[int]], int]:
        """Token index ranges of the call's top-level arguments, the '(' at
        i; and the index after the ')'."""
        depth, j, start, ranges = 0, i, i + 1, []
        while j < len(self.toks):
            kind, value, _ = self.toks[j]
            if kind == "p" and value in "([{":
                depth += 1
            elif kind == "p" and value in ")]}":
                depth -= 1
                if depth == 0:
                    if j > start:
                        ranges.append([start, j])
                    return ranges, j + 1
            elif kind == "p" and value == "," and depth == 1:
                ranges.append([start, j])
                start = j + 1
            j += 1
        return ranges, j

    def arg_value(self, span: list[int]):
        value, end = self.primary(span[0])
        return value if end == span[1] else None

    def template(self, raw: str):
        if "${" not in raw:
            return raw
        if not raw.startswith("${"):
            return None
        close = raw.find("}")
        name = raw[2:close].strip()
        rest = raw[close + 1:].lstrip("/")
        base = self.env.get(name) if re.fullmatch(r"[A-Za-z_$][\w$]*", name) else None
        if not isinstance(base, JsPath):
            return None
        if "${" in rest:
            tail = rest[:rest.find("${")]
            known = self.walk(base, tail.rsplit("/", 1)[0]) if "/" in tail else base
            return JsPath(known.parts, True) if isinstance(known, JsPath) else None
        return self.walk(base, rest)

    def call(self, name: str, values: list):
        if name in JS_PATH_CALLS:
            if not values or not isinstance(values[0], JsPath):
                return None
            path = values[0]
            for value in values[1:]:
                if isinstance(value, JsPath) and name.endswith("resolve"):
                    path = value
                elif isinstance(value, str):
                    path = self.walk(path, value)
                    if path is None:
                        return None
                    path = JsPath(path.parts, path.open)
                else:
                    return JsPath(path.parts, True)
            return path
        if name in JS_DIRNAME_CALLS:
            value = values[0] if values else None
            if isinstance(value, JsPath) and value.parts and not value.open:
                return JsPath(value.parts[:-1])
            return None
        if name in JS_SAME_CALLS:
            return values[0] if values else None
        return None

    def primary(self, i: int):
        """The value of the expression starting at token i, and the index
        after it (i + 1 for anything it does not know)."""
        if i >= len(self.toks):
            return None, i + 1
        kind, value, _ = self.toks[i]
        if kind == "str":
            return value, i + 1
        if kind == "tpl":
            return self.template(value), i + 1
        if kind != "id":
            return None, i + 1
        if value == "new" and i + 1 < len(self.toks) and self.toks[i + 1][1] in ("URL", "url.URL"):
            name, j = self.dotted(i + 1)
            if name == "URL" and j < len(self.toks) and self.toks[j][1] == "(":
                spans, end = self.args(j)
                values = [self.arg_value(s) for s in spans]
                result = None
                if len(values) == 2 and isinstance(values[0], str) and isinstance(values[1], JsPath):
                    base = values[1] if values[1].dir else JsPath(values[1].parts[:-1])
                    result = self.walk(base, values[0])
                return self.suffix(result, end)
        name, j = self.dotted(i)
        if j < len(self.toks) and self.toks[j][1] == "(":
            spans, end = self.args(j)
            values = [self.arg_value(s) for s in spans]
            return self.suffix(self.call(name, values), end)
        if name in ("__dirname", "import.meta.dirname"):
            return self.dir, j
        if name in ("__filename", "import.meta.url", "import.meta.filename"):
            return self.file, j
        head, _, attr = name.rpartition(".")
        if head and attr in JS_SAME_ATTRS:
            value = self.env.get(head)
            return (value if isinstance(value, JsPath) else None), j
        return self.env.get(name), j

    def suffix(self, value, j: int):
        """A trailing .pathname or .href keeps a URL's path."""
        while (j + 1 < len(self.toks) and self.toks[j][1] == "." and self.toks[j + 1][1] in JS_SAME_ATTRS):
            j += 2
        return value, j

    # -- a file ---------------------------------------------------------------
    def run(self) -> set[int]:
        toks = self.toks
        for i, (kind, value, line) in enumerate(toks):
            if kind == "id" and value in ("const", "let", "var") and i + 3 < len(toks) \
                    and toks[i + 1][0] == "id" and toks[i + 2][1] == "=":
                bound, end = self.primary(i + 3)
                follows = toks[end][1] if end < len(toks) else ";"
                if follows in (";", ")", "}", ",") or (end < len(toks) and toks[end][0] == "id"):
                    self.env[toks[i + 1][1]] = bound
                else:
                    self.env.pop(toks[i + 1][1], None)
            if kind == "tpl" or (kind == "id" and (value == "new" or (
                    i + 1 < len(toks) and toks[i + 1][1] in ("(", ".")))):
                built, _ = self.primary(i)
                if isinstance(built, JsPath) and in_scope(Rel(built.parts, built.open)):
                    self.found.add(line)
        return self.found


def js_scan(root: Path, rel: str) -> list[tuple[int, str]]:
    try:
        text = (root / rel).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    if not (JS_TOKENS.search(text) and JS_ANCHOR.search(text)):
        return []
    lines = text.splitlines()
    return sorted({(n, lines[n - 1].strip() if n <= len(lines) else "") for n in JsScan(rel, text).run()})


# ---------------------------------------------------------------------------


def wanted(rel: str) -> bool:
    """A .py file under tests/, or a JS/TS test file anywhere."""
    return (rel.startswith("tests/") and rel.endswith(".py")) or is_js_test(rel)


def test_files(root: Path) -> list[str]:
    """Tracked and untracked-but-not-ignored .py files under tests/ and JS/TS
    test files anywhere (the gate runs before the publish's `git add --all`);
    outside a git work tree, the same files found by walking the tree."""
    names: list[str] = []
    try:
        for extra in ((), ("--others", "--exclude-standard")):
            out = subprocess.run(["git", "-C", str(root), "ls-files", "-z", *extra],
                                 check=True, capture_output=True).stdout.decode()
            names.extend(p for p in out.split("\0") if p)
    except (OSError, subprocess.CalledProcessError):
        names = [p.relative_to(root).as_posix() for p in root.rglob("*")
                 if ".git" not in p.relative_to(root).parts]
    return sorted({n for n in names if wanted(n) and (root / n).is_file()})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--root", default=".", help="repository root (default: .)")
    parser.add_argument("--list-files", action="store_true", help="print the distinct offending files")
    parser.add_argument("files", nargs="*",
                        help="repo-relative .py files under tests/ or JS/TS test files (default: all)")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    files = sorted(f for f in args.files if wanted(f)) if args.files else test_files(root)
    scanner = Scanner(root)
    bad = 0
    for rel in sorted(SECURITY_GUARDS):
        # The list cannot rot: a listed guard that is gone or reads nothing
        # out of its tree is red, whichever files this run was handed.
        if not (root / rel).is_file():
            bad += 1
            print(f"{rel}: listed in SECURITY_GUARDS but no such file; drop it from the list")
            continue
        found = scanner.scan(rel)
        if not found:
            bad += 1
            print(f"{rel}: listed in SECURITY_GUARDS but reads nothing out of its tree; drop it from the list")
            continue
        # A listed file may read CI YAML only: its reads of docs prose, a
        # root *.md or the Makefile are held exactly as anywhere else.
        heads = scanner.line_heads.get(rel, {})
        prose = [(line, text) for line, text in found if heads.get(line, frozenset()) - {".github"}]
        if prose:
            bad += 1
            if args.list_files:
                print(rel)
            else:
                for line, text in prose:
                    print(f"{rel}:{line}: {text} (SECURITY_GUARDS excuses CI YAML only)")
    for rel in files:
        if rel in SECURITY_GUARDS:
            continue
        found = scanner.scan(rel) if rel.endswith(".py") else js_scan(root, rel)
        if not found:
            continue
        bad += 1
        if args.list_files:
            print(rel)
        else:
            for line, text in found:
                print(f"{rel}:{line}: {text}")
    if bad:
        print(f"{bad} test file(s) read docs prose, CI YAML, a root *.md or the "
              "Makefile: test the code, not the prose (issue 71; scripts/check_test_reads.py)",
              file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
