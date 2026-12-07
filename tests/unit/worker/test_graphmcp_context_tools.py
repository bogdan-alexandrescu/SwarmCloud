# source-text: fixture - edits a module of the sample repository the test built, so a history row on it turns stale
"""swarm-graph's `similar_changes` and `rules_for` (docs/design/context-quality.md
§4.2 layers H and R, §4.4; lane CTXQ-T).

The snapshot is the KG2 one `graphmcp_fixtures` builds from a small extracted
repository, with the context layers handed to the indexer's own writer
(`repo_graph_shards.build(..., context=...)`) in the rows
`repo_index_history.build_context` returns, so the manifest carries them under
`context_shards`, sharded by `context_key`, exactly where and how the indexer
stores them (docs/design/document-layer.md, the "Reader fix" lane: the
fixtures used to sit under `index_shards` in a shape the writer never wrote).

What the lane's row says these prove: the schema stays under 2k tokens
(test_graphmcp_budgets.py holds the total; the two new tools are checked here
too), answers stay under 4 KiB with paging, and zero rows is `UNKNOWN`.
"""

from __future__ import annotations

import json
from pathlib import Path

import graphmcp_fixtures as gf
import pytest
import repo_index_fixtures as fx

from agent_worker.graphmcp import server, tools
from agent_worker.graphmcp.freshness import Freshness
from agent_worker.graphmcp.snapshot import Snapshot

FILES = {**fx.PYTHON_APP, "src/pkg/orphan.py": "def never_called():\n    return 0\n"}
USERS = "src/pkg/users.py"
STORE = "src/pkg/store.py"
ORPHAN = "src/pkg/orphan.py"
LOAD_USER = "src/pkg/users.py#load_user"

TEST_USERS = "tests/test_users.py"
GUARD = "tests/test_guard.py"


def _change(pr: int, sha: str, title: str, date: str, fix_round: bool | None,
            files: list[str], files_total: int | None = None) -> dict:
    """One merged PR as `repo_index_history._history_layers` lists it under a file."""
    return {"pr": pr, "sha": sha, "title": title, "date": date,
            "fix": bool(fix_round), "fix_round": fix_round, "fix_subjects": [],
            "files": files, "files_total": len(files) if files_total is None else files_total}


CHANGE_1181 = _change(1181, "a" * 40, "users sort by name", "2026-10-12T10:00:00Z", True,
                      [USERS, TEST_USERS])
CHANGE_1090 = _change(1090, "b" * 40, "load_user normalises", "2026-10-01T10:00:00Z", False,
                      [STORE, USERS])
#: The context layers, each in the rows `repo_index_history.build_context` returns.
LAYERS: dict[str, list[dict]] = {
    "history": [{"path": STORE, "changes": [CHANGE_1090]},
                {"path": USERS, "changes": [CHANGE_1181, CHANGE_1090]},
                {"path": TEST_USERS, "changes": [CHANGE_1181]}],
    "co_change": [
        {"path": USERS, "partner": TEST_USERS, "partner_kind": "test", "commits": 6,
         "support": 0.8, "confidence": 0.8},
        {"path": USERS, "partner": GUARD, "partner_kind": "guard", "commits": 3,
         "support": 0.3, "confidence": 0.3},
    ],
    "test_fixes": [
        {"test": TEST_USERS, "sha": "c" * 40, "pr": 1200,
         "subject": "test_users no longer pins today's date", "date": "2026-10-13T10:00:00Z",
         "why": "fix subject", "fix_subjects": [], "files": [TEST_USERS]},
    ],
    "rules": [
        {"path": "src/pkg", "target": "dir", "kind": "doc", "source": "docs/pkg.md",
         "line": 3, "section": "Users", "evidence": "path-ref", "confidence": 0.7,
         "commits": None},
        {"path": USERS, "target": "file", "kind": "guard", "source": GUARD, "line": None,
         "section": None, "evidence": "co-change", "confidence": 0.7, "commits": 3},
        {"path": "README.md", "target": "file", "kind": "doc", "source": "docs/style.md",
         "line": 1, "section": "Style", "evidence": "path-ref", "confidence": 0.9,
         "commits": None},
    ],
    "cannot_push": [
        {"pattern": ".github/workflows/**", "source": None, "line": None,
         "why": "the forge credential cannot push workflow files"},
        {"pattern": "src/vendor/**", "source": "CLAUDE.md", "line": 5,
         "why": "`src/vendor/` is FROZEN"},
    ],
}


def with_context(document: dict, dest: Path, layers: dict[str, list[dict]]) -> Path:
    """`dest` staged with `layers` stored by the indexer's writer, as `context_shards`."""
    return gf.write_snapshot(document, dest, context={"layers": layers, "meta": {}})


@pytest.fixture(scope="module")
def document(tmp_path_factory) -> tuple[Path, dict]:
    root = tmp_path_factory.mktemp("graphmcp-ctx")
    repo = fx.build_repo(root / "repo", FILES)
    return repo, gf.graph_of(repo)


@pytest.fixture
def bare(document, tmp_path) -> Path:
    """A snapshot as the indexer writes it today: no history, no rules."""
    return gf.write_snapshot(document[1], tmp_path / "snapshot")


@pytest.fixture
def snapshot(document, tmp_path) -> Path:
    return with_context(document[1], tmp_path / "snapshot", LAYERS)


def ask(snapshot: Path, tool: str, arguments: dict, *, workdir: Path | None = None
        ) -> tuple[dict, bool]:
    snap = Snapshot(snapshot)
    fresh = Freshness.establish(snap.commit_sha, workdir=workdir, record=None)
    text, failed = tools.call(snap, fresh.observe(), tool, arguments)
    assert len(text.encode()) <= tools.ANSWER_CAP, len(text)
    answer = json.loads(text)
    assert next(iter(answer)) == "freshness", answer
    return answer, failed


def rows(answer: dict, rel: str) -> list[dict]:
    return [r for r in answer["rows"] if r.get("rel") == rel]


# --- the schema ---------------------------------------------------------------

def test_both_tools_are_served_and_listed():
    assert "similar_changes" in tools.TOOL_NAMES
    assert "rules_for" in tools.TOOL_NAMES
    # `lookup` serves the terse shape's shell command, never a listed tool.
    assert set(tools.HANDLERS) == {*tools.TOOL_NAMES, tools.SLICE_TOOL["name"], "lookup"}


def test_the_two_new_schemas_fit_in_the_budget_the_six_left():
    """§7.7's 2k tokens at 3 bytes a token covers all eight tools and the instructions."""
    listed = json.dumps({"tools": tools.TOOLS}, separators=(",", ":"))
    assert len(listed.encode()) + len(server.INSTRUCTIONS.encode()) <= 2000 * 3
    new = [t for t in tools.TOOLS if t["name"] in ("similar_changes", "rules_for")]
    assert len(json.dumps(new, separators=(",", ":"))) <= 900


# --- similar_changes ----------------------------------------------------------

def test_similar_changes_lists_earlier_prs_fixes_and_co_changes_for_a_file(snapshot):
    answer, failed = ask(snapshot, "similar_changes", {"files": [USERS]})
    assert not failed, answer
    assert [r["pr"] for r in rows(answer, "change")] == [1181, 1090]
    assert rows(answer, "change")[0]["fix_round"] is True
    assert [r["path"] for r in rows(answer, "co_change")] == [TEST_USERS, GUARD]
    assert answer["changes"] == 2 and answer["co_changes"] == 2
    assert "history" not in answer


def test_a_tests_earlier_fixes_are_listed_for_the_test(snapshot):
    """`test_fixes` is per test: the second fixer of a test reads the first fix."""
    answer, failed = ask(snapshot, "similar_changes", {"files": [TEST_USERS]})
    assert not failed, answer
    fix = rows(answer, "fix")[0]
    assert fix["sha"] == "c" * 40 and fix["test"] == TEST_USERS and fix["pr"] == 1200
    assert answer["fixes"] == 1 and [r["pr"] for r in rows(answer, "change")] == [1181]


def test_a_pr_touching_several_inputs_is_one_row_ranked_first(snapshot):
    answer, _ = ask(snapshot, "similar_changes", {"files": [USERS, STORE]})
    changes = rows(answer, "change")
    assert [r["pr"] for r in changes] == [1090, 1181]
    assert changes[0]["touches"] == [STORE, USERS]


def test_an_input_is_never_its_own_co_change(snapshot):
    answer, _ = ask(snapshot, "similar_changes", {"files": [USERS, TEST_USERS]})
    assert [r["path"] for r in rows(answer, "co_change")] == [GUARD]


def test_similar_changes_takes_a_symbol_as_its_file(snapshot):
    answer, failed = ask(snapshot, "similar_changes", {"symbols": [LOAD_USER]})
    assert not failed, answer
    assert [r["pr"] for r in rows(answer, "change")] == [1181, 1090]


def test_zero_history_rows_is_unknown_never_no_precedent(snapshot):
    answer, failed = ask(snapshot, "similar_changes", {"files": [ORPHAN]})
    assert not failed, answer
    assert answer["history"] == "UNKNOWN"
    assert "UNKNOWN" in answer["note"]
    assert answer["total"] == 0


def test_an_input_with_no_history_beside_one_with_some_is_named(snapshot):
    answer, _ = ask(snapshot, "similar_changes", {"files": [USERS, ORPHAN]})
    assert answer["no_history"] == [ORPHAN]
    assert "history" not in answer


def test_a_snapshot_without_the_history_layer_answers_unknown_and_says_why(bare):
    answer, failed = ask(bare, "similar_changes", {"files": [USERS]})
    assert not failed, answer
    assert answer["history"] == "UNKNOWN"
    assert "no history layer" in answer["note"]


def test_similar_changes_needs_an_input_and_refuses_a_path_outside_the_repo(snapshot):
    answer, failed = ask(snapshot, "similar_changes", {})
    assert failed and "files" in answer["error"]
    answer, failed = ask(snapshot, "similar_changes", {"files": ["../etc/passwd"]})
    assert failed and "repository-relative" in answer["error"]


def test_a_history_row_on_a_changed_path_is_marked_stale(snapshot, document):
    repo = document[0]
    (repo / TEST_USERS).write_text((repo / TEST_USERS).read_text() + "\n# edited\n")
    answer, _ = ask(snapshot, "similar_changes", {"files": [TEST_USERS]}, workdir=repo)
    fix = rows(answer, "fix")[0]
    assert fix.get("stale"), fix


# --- rules_for ----------------------------------------------------------------

def test_rules_for_matches_directories_and_exact_paths(snapshot):
    answer, failed = ask(snapshot, "rules_for", {"files": [USERS]})
    assert not failed, answer
    assert [(r["rel"], r["ref"]) for r in answer["rows"]] == [
        ("guard", GUARD), ("doc", "docs/pkg.md")]
    assert answer["rows"][1]["why"] == "Users" and answer["rows"][1]["glob"] == "src/pkg/"
    assert answer["guards"] == 1 and answer["docs"] == 1
    assert answer["cannot_push"] == []


def test_a_directory_rule_does_not_reach_a_sibling_sharing_its_prefix(snapshot):
    answer, _ = ask(snapshot, "rules_for", {"files": ["src/pkgx/other.py"]})
    assert answer["rules"] == "UNKNOWN"
    answer, _ = ask(snapshot, "rules_for", {"files": ["README.md"]})
    assert [r["ref"] for r in answer["rows"]] == ["docs/style.md"]


def test_a_cannot_push_path_is_named_in_the_head_and_ranked_first(snapshot):
    vendored = "src/vendor/lib.py"
    answer, _ = ask(snapshot, "rules_for", {"files": [USERS, vendored]})
    assert answer["cannot_push"] == [vendored]
    assert answer["rows"][0]["rel"] == "cannot_push"
    assert answer["rows"][0]["files"] == [vendored]


def test_zero_rule_rows_is_unknown_never_unconstrained(snapshot):
    answer, failed = ask(snapshot, "rules_for", {"files": ["lib/other.py"]})
    assert not failed, answer
    assert answer["rules"] == "UNKNOWN" and "UNKNOWN" in answer["note"]
    assert answer["no_rules"] == ["lib/other.py"]


def test_a_snapshot_without_the_rules_layer_answers_unknown_and_says_why(bare):
    answer, failed = ask(bare, "rules_for", {"files": [USERS]})
    assert not failed, answer
    assert answer["rules"] == "UNKNOWN"
    assert "no rules layer" in answer["note"]


def test_every_directory_shard_the_writer_keys_rules_by_is_read(snapshot):
    """The writer shards rules by directory (`context_key`); all are read."""
    assert Snapshot(snapshot).keys("rules") == [".", "src/pkg"]
    answer, _ = ask(snapshot, "rules_for", {"files": [USERS, "README.md"]})
    assert {r["ref"] for r in answer["rows"]} == {GUARD, "docs/pkg.md", "docs/style.md"}


# --- the 4 KiB cap and paging ---------------------------------------------------

def test_many_rows_page_under_the_cap_and_every_row_is_reached_once(document, tmp_path):
    # Within the writer's own caps: 10 PRs a file, 20 listed files a PR, and
    # 20 rules a path (repo_index_history's PRS_PER_FILE, FILES_PER_CHANGE,
    # MAX_RULES_PER_PATH).
    paths = [f"src/pkg/f{k:02}.py" for k in range(12)]
    touched = [f"src/pkg/t{k}.py" for k in range(20)]
    history = [{"path": path, "changes": [
        _change(2000 + 10 * k + n, f"{10 * k + n:040x}", "x" * 120,
                f"2026-09-{1 + n:02d}T00:00:00Z", False, touched, files_total=40)
        for n in range(10)]} for k, path in enumerate(paths)]
    rules = [{"path": path, "target": "file", "kind": "doc", "source": f"docs/d{k}-{n}.md",
              "line": 1, "section": "y" * 150, "evidence": "path-ref", "confidence": 0.5,
              "commits": None} for k, path in enumerate(paths[:6]) for n in range(20)]
    many = with_context(document[1], tmp_path / "many", {"history": history, "rules": rules})
    for tool, inputs in (("similar_changes", paths), ("rules_for", paths[:6])):
        seen: list[dict] = []
        cursor = None
        pages = 0
        while True:
            arguments: dict = {"files": inputs}
            if cursor is not None:
                arguments["cursor"] = cursor
            answer, failed = ask(many, tool, arguments)
            assert not failed, answer
            assert answer["total"] == 120
            seen += answer["rows"]
            pages += 1
            cursor = answer["next_cursor"]
            if cursor is None:
                break
        assert pages > 1, tool
        assert len(seen) == 120, tool
    # A PR's file list is cut to a few, with the count, so one row stays small.
    first = ask(many, "similar_changes", {"files": paths[:1]})[0]["rows"][0]
    assert len(first["files"]) <= tools.SHOWN_FILES and first["files_total"] == 20
