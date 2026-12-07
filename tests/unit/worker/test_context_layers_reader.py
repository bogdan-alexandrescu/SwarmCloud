# source-text: fixture - a sample repository whose docs, house rule and guard name its own paths, indexed by the indexer's own functions
"""The worker reads the context and document layers where the indexer writes them
(docs/design/document-layer.md, "What exists today, read first-hand" and the
build plan's "Reader fix" lane).

THE DEFECT. `repo_graph_shards.build` stores the history and rules layers
`repo_index_history.build_context` mines under the manifest key
`context_shards`, and the repo-index document under `document_shards`. The
snapshot reader looked for both under `index_shards`, and the context pack's
reader also expected rules rows nested as `docs` and `guards` lists, where
`_rules` writes one flat row per mention. So `rules_for`, `similar_changes`,
`index` with `layer="document"` and the pack's index rules answered from an
empty table on every manifest the indexer writes.

NOTHING HERE IS HAND-SHAPED. The fixture repository is indexed by the
indexer's own pure functions -- `repo_index_extract.extract`,
`graph_document` and `index_document`, `repo_index_history.build_context`,
then `repo_graph_shards.build` -- so every manifest key, shard key and row
below is the writer's, and a writer that moves its layers again turns
`test_the_writer_keeps_the_layers_this_reader_reads` red first.

The pack's ceiling: a rules layer far larger than the pack's quotas still
leaves CONTEXT.md within `BUDGET_BYTES`, by the pack's existing drop order.
"""

from __future__ import annotations

import gzip
import json
import shutil
import subprocess
from pathlib import Path

import graphmcp_fixtures as gf
import pytest
import repo_index_fixtures as fx

from agent_worker import contextpack
from agent_worker.contextpack import rank, retrieve
from agent_worker.contextpack.build import build_pack
from agent_worker.contextpack.seeds import Seeds
from agent_worker.graphmcp import tools
from agent_worker.graphmcp.freshness import Freshness
from agent_worker.graphmcp.snapshot import CONTEXT_SHARD_LAYERS, DOCUMENT_LAYER, Snapshot

USERS = "src/pkg/users.py"
STORE = "src/pkg/store.py"
VENDORED = "src/vendor/lib.py"
TEST_USERS = "tests/test_users.py"
GUARD = "tests/test_store_guard.py"
DESIGN = "docs/design/users.md"

FILES = {
    **fx.PYTHON_APP,
    "CLAUDE.md": (
        "# Working here\n\n"
        "## The store\n\n"
        "Every change to `src/pkg/store.py` keeps `fetch` free of network calls.\n\n"
        "## Vendored code\n\n"
        "`src/vendor/` is FROZEN: a change there is a request, not a commit.\n"
    ),
    DESIGN: (
        "# Users\n\n"
        "## Loading and normalising users\n\n"
        "`src/pkg/users.py` loads users through the store and normalises each row.\n"
    ),
    VENDORED: "VALUE = 1\n",
    GUARD: (
        '"""Guard: `src/pkg/store.py` makes no network call."""\n\n'
        "from pathlib import Path\n\n\n"
        "def test_store_makes_no_network_call():\n"
        "    assert \"requests\" not in Path(\"src/pkg/store.py\").read_text()\n"
    ),
}

#: Squash subjects with their pull request numbers, as `_pr_of` reads them.
HISTORY = (
    ("Users sort by name (#101)", {
        USERS: FILES[USERS] + "\n# sorted by name\n",
        TEST_USERS: FILES[TEST_USERS] + "\n",
    }),
    ("Fix the flaky users fixture in test_users (#102)", {
        TEST_USERS: FILES[TEST_USERS] + "\n\n",
    }),
)


def _commit(repo: Path, subject: str, changes: dict[str, str], when: int) -> None:
    env = fx.git_env(repo.parent / (repo.name + "-home"))
    fx.write_files(repo, changes)
    stamp = f"@{when} +0000"
    dated = {**env, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}
    subprocess.run(["git", "-C", str(repo), "add", "-A"], env=env, check=True,
                   capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", subject], env=dated,
                   check=True, capture_output=True)


def index_as_the_indexer_does(repo: Path, dest: Path) -> Path:
    """`dest` staged from the indexer's own functions over the checkout at `repo`."""
    extract = gf.load_tool("repo_index_extract")
    history = gf.load_tool("repo_index_history")
    facts = extract.extract(repo, extract.Budget())
    graph = json.loads(extract.dumps(extract.graph_document(facts)))
    context = history.build_context(repo, commit_sha=graph["commit_sha"],
                                    files=graph["files"])
    return gf.write_snapshot(graph, dest, context=context,
                             index=extract.index_document(facts))


def build_checkout(root: Path, files: dict[str, str]) -> Path:
    repo = fx.build_repo(root / "repo", files)
    for n, (subject, changes) in enumerate(HISTORY, start=1):
        _commit(repo, subject, changes, 1_780_000_000 + n * 86_400)
    return repo


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> tuple[Path, Path]:
    """(the committed checkout, its snapshot as the indexer writes and stages it)."""
    root = tmp_path_factory.mktemp("context-layers")
    repo = build_checkout(root, FILES)
    return repo, index_as_the_indexer_does(repo, root / "snapshot")


def _manifest(snapshot: Path) -> dict:
    return json.loads((snapshot / "manifest.json").read_text())


def _rows_of(snapshot: Path, entry: dict) -> list[dict]:
    hexdigest = entry["blob"].split(":", 1)[1]
    raw = gzip.decompress((snapshot / "blobs" / f"{hexdigest}.jsonl.gz").read_bytes())
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def ask(snapshot: Path, tool: str, arguments: dict) -> dict:
    snap = Snapshot(snapshot)
    fresh = Freshness.establish(snap.commit_sha, workdir=None, record=None)
    text, failed = tools.call(snap, fresh.observe(), tool, arguments)
    assert not failed, text
    return json.loads(text)


# --- what the writer emits ------------------------------------------------------

def test_the_writer_keeps_the_layers_this_reader_reads(built):
    """The writer's shape, pinned: if it moves, this fails before the readers go blind."""
    _repo, snapshot = built
    manifest = _manifest(snapshot)
    assert {"history", "rules", "cannot_push"} <= set(manifest["context_shards"])
    assert DOCUMENT_LAYER in manifest["document_shards"]
    assert not {"history", "rules", DOCUMENT_LAYER} & set(manifest["index_shards"])
    rules = [row for entry in manifest["context_shards"]["rules"].values()
             for row in _rows_of(snapshot, entry)]
    # One flat row per mention: no `docs` or `guards` lists.
    assert rules and all({"path", "target", "kind", "source"} <= set(r) for r in rules)
    assert not any("docs" in r or "guards" in r for r in rules)
    assert {"path": USERS, "source": DESIGN, "kind": "doc"}.items() <= next(
        r for r in rules if r["path"] == USERS and r["source"] == DESIGN).items()


# --- the snapshot reader and the tools over it ----------------------------------

def test_the_snapshot_reads_the_context_and_document_layers(built):
    _repo, snapshot = built
    snap = Snapshot(snapshot)
    manifest = _manifest(snapshot)
    assert snap.has_layer("rules") and snap.has_layer("history")
    assert snap.has_layer(DOCUMENT_LAYER)
    assert snap.keys(DOCUMENT_LAYER) == sorted(manifest["document_shards"][DOCUMENT_LAYER])
    assert snap.keys("rules") == sorted(manifest["context_shards"]["rules"])


def test_rules_for_answers_from_the_rules_the_indexer_mined(built):
    _repo, snapshot = built
    answer = ask(snapshot, "rules_for", {"files": [USERS]})
    assert "rules" not in answer, answer
    assert ("doc", DESIGN) in {(r["rel"], r["ref"]) for r in answer["rows"]}
    answer = ask(snapshot, "rules_for", {"files": [STORE]})
    refs = {(r["rel"], r["ref"]) for r in answer["rows"]}
    assert ("guard", GUARD) in refs and ("doc", "CLAUDE.md") in refs


def test_rules_for_names_the_paths_a_house_rule_freezes_and_the_workflows(built):
    _repo, snapshot = built
    workflow = ".github/workflows/ci.yml"
    answer = ask(snapshot, "rules_for", {"files": [VENDORED, workflow, USERS]})
    assert answer["cannot_push"] == sorted([VENDORED, workflow])
    assert answer["rows"][0]["rel"] == "cannot_push"


def test_similar_changes_answers_from_the_history_the_indexer_mined(built):
    _repo, snapshot = built
    answer = ask(snapshot, "similar_changes", {"files": [USERS]})
    assert "history" not in answer, answer
    assert [r["pr"] for r in answer["rows"] if r["rel"] == "change"] == [101]
    answer = ask(snapshot, "similar_changes", {"files": [TEST_USERS]})
    fixes = [r for r in answer["rows"] if r["rel"] == "fix"]
    assert [f.get("pr") for f in fixes] == [102]


def test_the_index_tool_pages_the_document_layer(built):
    _repo, snapshot = built
    snap = Snapshot(snapshot)
    key = snap.keys(DOCUMENT_LAYER)[0]
    entry = snap.entry(DOCUMENT_LAYER, key)
    assert entry is not None
    answer = ask(snapshot, "index", {"layer": DOCUMENT_LAYER, "key": key})
    assert answer["total"] == entry["records"] > 0


# --- the context pack's reader --------------------------------------------------

def test_the_pack_retrieves_the_rules_the_indexer_mined(built, tmp_path):
    _repo, snapshot = built
    snap = Snapshot(snapshot)
    pool = retrieve.Pool()
    blocked = retrieve.index_rules(pool, snap, Seeds(files=[STORE, USERS]))
    found = {(c.kind, c.ref): c for c in pool.rows()}
    assert ("guard", GUARD) in found and found[("guard", GUARD)].evidence == "index"
    assert ("rule", "CLAUDE.md § The store") in found
    assert ("doc", f"{DESIGN} § Loading and normalising users") in found
    assert {"src/vendor/**", ".github/workflows/**"} <= {row["glob"] for row in blocked}


def test_the_pack_retrieves_the_history_the_indexer_mined(built, tmp_path):
    _repo, snapshot = built
    snap = Snapshot(snapshot)
    pool = retrieve.Pool()
    # A checkout with no git: every history row below came from the index.
    retrieve.history(pool, snap, tmp_path, Seeds(files=[USERS]))
    found = {(c.kind, c.ref): c for c in pool.rows()}
    assert ("similar_pr", "#101") in found
    assert found[("similar_pr", "#101")].evidence == "index"


def test_a_large_rules_layer_keeps_the_pack_within_its_ceiling(tmp_path):
    """Hundreds of index rules on one seed path: quotas and the byte budget still hold."""
    many = {f"docs/area/d{n:03}.md": (
        f"# Area {n}\n\n## Why the store behaves this way, part {n} {'x' * 80}\n\n"
        "`src/pkg/store.py`, `src/pkg/` and `src/` are described here.\n")
        for n in range(120)}
    frozen = {f"src/vendor/f{n:03}.py": "VALUE = 1\n" for n in range(60)}
    house = FILES["CLAUDE.md"] + "".join(
        f"\n`src/vendor/f{n:03}.py` is FROZEN.\n" for n in range(60))
    repo = build_checkout(tmp_path / "src", {**FILES, **many, **frozen, "CLAUDE.md": house})
    snapshot = index_as_the_indexer_does(repo, tmp_path / "snapshot")
    work = tmp_path / "work"
    shutil.copytree(repo, work / "repo", symlinks=True)
    shutil.copytree(snapshot, work / contextpack.CONTEXT_DIR_NAME / contextpack.SNAPSHOT_DIR)
    # The docs are gone from the checkout, so every doc row is the index's.
    shutil.rmtree(work / "repo" / "docs" / "area")
    prompt = ("You are doing step 1 of 1 of the approved plan for GitHub issue o/r#7.\n\n"
              "This step -- make fetch return a copy:\nChange fetch.\n\n"
              f"Files this step is planned to touch: {STORE}\n")
    pack = build_pack(work / contextpack.CONTEXT_DIR_NAME, checkout=work / "repo",
                      work_dir=work, payload={"prompt": prompt})
    text = (work / contextpack.CONTEXT_DIR_NAME / contextpack.CONTEXT_FILE).read_text()
    assert len(text.encode()) <= contextpack.BUDGET_BYTES == 16 * 1024
    assert pack["bytes"] <= contextpack.BUDGET_BYTES
    docs = [r for r in pack["rows"] if r["kind"] == "doc" and r.get("evidence") == "index"]
    # The writer keeps 20 rules a path; the seed's file and its two directories
    # are each named by all 120 docs, so far more than the doc quota reach it.
    assert len(docs) > rank.QUOTAS["implement"]["max"]["doc"]
    assert sum(1 for r in docs if r["shown"]) <= rank.QUOTAS["implement"]["max"]["doc"]
    frozen_rows = {r["ref"] for r in pack["rows"] if r["kind"] == "cannot_push"}
    assert {f"src/vendor/f{n:03}.py" for n in range(60)} <= frozen_rows


# --- what this reader restates from the writer, held equal ------------------------

@pytest.mark.parametrize("path", [USERS, "README.md", "a/b/c/d.py", "src/pkg"])
def test_the_pack_reads_the_shard_keys_the_writer_stores_rules_under(path):
    writer = gf.load_tool("repo_graph_shards")
    assert retrieve.context_keys(path) == writer.context_keys(path)
    for row in ({"path": "src/pkg", "target": "dir"}, {"path": ".", "target": "dir"},
                {"path": USERS, "target": "file"}, {"path": "src/pk", "target": "dir"}):
        assert retrieve.rule_reaches(row, path) == writer.rule_reaches(row, path), row


def test_the_snapshot_reads_every_layer_the_writer_stores_as_context():
    writer = gf.load_tool("repo_graph_shards")
    assert CONTEXT_SHARD_LAYERS == writer.CONTEXT_LAYERS
    assert DOCUMENT_LAYER == writer.DOCUMENT_LAYER


# --- a stager that did not stage these layers -----------------------------------

def test_a_layer_whose_blobs_were_not_staged_reads_as_absent_not_as_an_error(built, tmp_path):
    _repo, snapshot = built
    staged = tmp_path / "staged"
    shutil.copytree(snapshot, staged)
    manifest = _manifest(staged)
    for table in (manifest["context_shards"], manifest["document_shards"]):
        for layer in table.values():
            for entry in layer.values():
                (staged / "blobs" / (entry["blob"].split(":", 1)[1] + ".jsonl.gz")).unlink(
                    missing_ok=True)
    snap = Snapshot(staged)
    assert not snap.has_layer("rules") and not snap.has_layer(DOCUMENT_LAYER)
    assert {"rules", "history", "cannot_push", DOCUMENT_LAYER} <= set(snap.unstaged)
    answer = ask(staged, "rules_for", {"files": [USERS]})
    assert answer["rules"] == "UNKNOWN"
    pool = retrieve.Pool()
    assert retrieve.index_rules(pool, snap, Seeds(files=[USERS])) == []
    assert pool.rows() == []


def test_a_fully_staged_snapshot_names_nothing_unstaged(built):
    assert Snapshot(built[1]).unstaged == []
