"""A new head's `ready` label that is already gone is removed (issue 390).

The `disable` job of `.github/workflows/auto-merge.yml` drops `ready` when a
pull request's head moves. It removed it with `gh pr edit --remove-label
ready`, which exits 1 when there is nothing to remove (and fails on this
repository's classic Projects GraphQL field, as scripts/merge-train.sh
records), with no line saying what failed. The job's `if` reads the labels
from the event payload, so the label can be gone by the time the step runs; the
red job then held the pull request off the merge train at that head until a
person re-ran it.

The `strip` step now removes the label over REST, reads the labels back when
that fails, ends green when `ready` is not there, and otherwise fails naming
the command and GitHub's answer. Every case here RUNS the step's own shell
against a fake `gh` that logs its argv. Nothing touches the network.
"""

from __future__ import annotations

import os
import secrets
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[3]
AUTO_MERGE = REPO / ".github" / "workflows" / "auto-merge.yml"

GH_REPO = "example-org/example-repo"
PR = "4242"
DELETE_CALL = f"api -X DELETE repos/{GH_REPO}/issues/{PR}/labels/ready"
READ_CALL = f"api repos/{GH_REPO}/issues/{PR}/labels --paginate"

NOT_FOUND_STDOUT = '{"message":"Label does not exist","status":"404"}'
NOT_FOUND_STDERR = "gh: Label does not exist (HTTP 404)"
FORBIDDEN_STDOUT = '{"message":"Resource not accessible by integration","status":"403"}'
FORBIDDEN_STDERR = "gh: Resource not accessible by integration (HTTP 403)"
READ_FAILED_STDERR = "gh: Server Error (HTTP 502)"

pytestmark = pytest.mark.skipif(
    shutil.which("bash") is None or shutil.which("jq") is None,
    reason="bash and jq are required",
)

# DELETE answers with FAKE_DELETE_RC and FAKE_DELETE_STDOUT/STDERR; the labels
# read with FAKE_READ_RC and FAKE_READ_BODY; a comment's body is appended to
# FAKE_GH_COMMENTS. Anything else is an unexpected call and fails the step.
FAKE_GH = r"""#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >> "${FAKE_GH_LOG}"
if [[ "$*" == "api -X DELETE repos/${GH_REPO}/issues/${PR_NUMBER}/labels/ready" ]]; then
  printf '%s' "${FAKE_DELETE_STDOUT:-}"
  [[ -n "${FAKE_DELETE_STDERR:-}" ]] && printf '%s\n' "${FAKE_DELETE_STDERR}" >&2
  exit "${FAKE_DELETE_RC}"
fi
if [[ "$*" == "api repos/${GH_REPO}/issues/${PR_NUMBER}/labels --paginate" ]]; then
  if [[ "${FAKE_READ_RC}" != "0" ]]; then
    printf '%s\n' "${FAKE_READ_STDERR:-}" >&2
    exit "${FAKE_READ_RC}"
  fi
  printf '%s' "${FAKE_READ_BODY}"
  exit 0
fi
if [[ "${1:-} ${2:-}" == "pr comment" ]]; then
  shift 2
  while [[ $# -gt 0 ]]; do
    case "$1" in --body-file) cat "$2" >> "${FAKE_GH_COMMENTS}"; shift 2 ;; *) shift ;; esac
  done
  exit 0
fi
echo "fake gh: unexpected call: $*" >&2
exit 3
"""


def _workflow() -> dict:
    data = yaml.safe_load(AUTO_MERGE.read_text())
    if True in data:
        data["on"] = data.pop(True)
    return data


def _strip_step() -> dict:
    steps = _workflow()["jobs"]["disable"].get("steps") or []
    matches = [step for step in steps if step.get("id") == "strip"]
    assert len(matches) == 1, f"expected one strip step, found {len(matches)}"
    return matches[0]


def _run(tmp_path: Path, *, disarm: str = "success", delete_rc: int = 0, delete_stdout: str = "",
         delete_stderr: str = "", read_rc: int = 0, read_body: str = "[]", read_stderr: str = ""):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "gh"
    fake.write_text(FAKE_GH)
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "gh.log"
    comments = tmp_path / "comments.md"
    summary = tmp_path / "summary.md"
    for path in (log, comments, summary):
        path.write_text("")
    # A token-shaped value, built at runtime: the step must never print it.
    token = "ghs_" + secrets.token_hex(18)
    env = {
        "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "TMPDIR": str(tmp_path),
        "GH_REPO": GH_REPO,
        "PR_NUMBER": PR,
        "GH_TOKEN": token,
        "DISARM_OUTCOME": disarm,
        "GITHUB_STEP_SUMMARY": str(summary),
        "FAKE_GH_LOG": str(log),
        "FAKE_GH_COMMENTS": str(comments),
        "FAKE_DELETE_RC": str(delete_rc),
        "FAKE_DELETE_STDOUT": delete_stdout,
        "FAKE_DELETE_STDERR": delete_stderr,
        "FAKE_READ_RC": str(read_rc),
        "FAKE_READ_BODY": read_body,
        "FAKE_READ_STDERR": read_stderr,
    }
    proc = subprocess.run(["bash", "-c", _strip_step()["run"]], env=env, capture_output=True, text=True,
                          timeout=30, check=False)
    assert token not in proc.stdout + proc.stderr, "the step printed the token"
    return proc, log.read_text(), comments.read_text(), summary.read_text()


@pytest.mark.parametrize("disarm, said", [("success", "turned off auto-merge"),
                                          ("skipped", "turned off auto-merge"),
                                          ("failure", "could not be turned off")])
def test_a_present_label_is_removed_over_rest_and_the_comment_says_so(tmp_path: Path, disarm: str, said: str):
    """MUTATION: remove the label with `gh pr edit`, or drop the comment."""
    proc, calls, comments, _ = _run(tmp_path, disarm=disarm)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert DELETE_CALL in calls.splitlines(), calls
    assert "pr edit" not in calls, calls
    assert "Removed `ready`" in comments, comments
    assert said in comments, comments
    assert f"removed ready from #{PR}." in proc.stdout, proc.stdout


def test_an_absent_label_is_nothing_to_remove_and_ends_green(tmp_path: Path):
    """The issue-390 case. MUTATION: fail on the DELETE's 404, or comment `Removed` anyway."""
    proc, calls, comments, summary = _run(tmp_path, delete_rc=1, delete_stdout=NOT_FOUND_STDOUT,
                                          delete_stderr=NOT_FOUND_STDERR, read_body="[]")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert DELETE_CALL in calls.splitlines(), calls
    assert READ_CALL in calls.splitlines(), calls
    assert f"#{PR} carries no ready label: nothing to remove." in proc.stdout, proc.stdout
    assert "nothing to remove" in summary, summary
    assert "Removed" not in comments, comments
    assert "pr comment" not in calls, calls


def test_an_absent_label_after_a_failed_disarm_still_says_auto_merge_is_on(tmp_path: Path):
    """MUTATION: say nothing when the disarm failed, or claim a label was removed."""
    other_labels = '[{"name":"bug"},{"name":"area:ci"}]'
    proc, calls, comments, _ = _run(tmp_path, disarm="failure", delete_rc=1, delete_stdout=NOT_FOUND_STDOUT,
                                    delete_stderr=NOT_FOUND_STDERR, read_body=other_labels)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "auto-merge could not be turned off" in comments.lower(), comments
    assert "Removed" not in comments, comments


def test_a_failed_delete_with_ready_still_listed_fails_naming_the_command(tmp_path: Path):
    """MUTATION: end green whenever the DELETE fails, or fail without naming it."""
    proc, calls, comments, _ = _run(tmp_path, delete_rc=1, delete_stdout=FORBIDDEN_STDOUT,
                                    delete_stderr=FORBIDDEN_STDERR,
                                    read_body='[{"name":"bug"},{"name":"ready"}]')
    assert proc.returncode != 0, proc.stdout
    output = proc.stdout + proc.stderr
    assert DELETE_CALL in output, output
    assert FORBIDDEN_STDERR in output, output
    assert FORBIDDEN_STDOUT in output, output
    assert "::error::" in output, output
    error = [line for line in output.splitlines() if line.startswith("::error::")]
    assert any(DELETE_CALL in line and f"#{PR}" in line for line in error), error
    assert comments == "", comments


def test_a_failed_delete_and_a_failed_read_back_fail_with_both_answers(tmp_path: Path):
    """MUTATION: treat an unreadable label list as `ready` gone."""
    proc, calls, comments, _ = _run(tmp_path, delete_rc=1, delete_stdout=FORBIDDEN_STDOUT,
                                    delete_stderr=FORBIDDEN_STDERR, read_rc=1, read_stderr=READ_FAILED_STDERR)
    assert proc.returncode != 0, proc.stdout
    output = proc.stdout + proc.stderr
    assert DELETE_CALL in output, output
    assert FORBIDDEN_STDERR in output, output
    assert READ_FAILED_STDERR in output, output
    assert READ_CALL in output, output
    assert "::error::" in output, output
    assert comments == "", comments


def test_the_strip_step_holds_no_gh_pr_edit():
    """`gh pr edit` fails on this repository's classic Projects GraphQL field."""
    script = _strip_step()["run"]
    assert "gh pr edit" not in script, script
    assert 'gh api -X DELETE "repos/${GH_REPO}/issues/${PR_NUMBER}/labels/ready"' in script, script
