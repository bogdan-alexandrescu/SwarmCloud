"""The worker reads the document layer where and as the indexer writes it
(docs/design/document-layer.md, the build plan's "Reader" lane).

NOTHING HERE IS HAND-SHAPED. The fixture tree is committed, extracted by
`repo_index_extract`, its Markdown sectioned by the writer's own
`repo_graph_shards.markdown_rows` (which runs `repo_index_markdown.extract`),
and stored by `repo_graph_shards.build`: every manifest key, shard key and row
the reader is checked against below is the writer's.

The cases are the lane's: rows read back identical to what the writer was
given; a manifest written before the layer reads with the layer absent and
every existing tool unchanged; a shard whose bytes are not its name, or whose
path leaves the staged snapshot, is refused and the layer reads absent; the
tools' answers stay bounded and escape a heading or path holding a newline or
control characters; and `TOOLS_VERSION` is the new value.
"""

from __future__ import annotations

import copy
import gzip
import json
import shutil
import unicodedata
from pathlib import Path

import graphmcp_fixtures as gf
import pytest
import repo_index_fixtures as fx

from agent_worker.graphmcp import snapshot as snapshot_module
from agent_worker.graphmcp import tools
from agent_worker.graphmcp.freshness import Observation
from agent_worker.graphmcp.snapshot import ALL_LAYERS, Snapshot

USERS = "src/pkg/users.py"
STORE = "src/pkg/store.py"
GUIDE = "docs/guide.md"
NOTES = "src/pkg/notes.py"
#: A tracked doc whose path holds a newline, and whose heading holds an
#: escape sequence, a bell, DEL, a C1 control and a line separator.
ODD = "docs/odd\nname.md"
ODD_HEADING = "Odd \x1b[2J\x07 bell\x7f del\x85 nel  sep " + "w" * 300

FILES = {
    **fx.PYTHON_APP,
    "README.md": (
        "# Shop\n\n"
        "The users module lives in [users](src/pkg/users.py); read the "
        "[guide](docs/guide.md#loading-users) first.\n"
    ),
    GUIDE: (
        "# Guide\n\n"
        "## Loading users\n\n"
        "Users load through `src/pkg/store.py` and `load_user`, and "
        "src/pkg/users.py normalises each row.\n\n"
        "## Saving\n\n"
        "Rows are written by `src/pkg/store.py::save`.\n"
    ),
    NOTES: "# The loading rules are in docs/guide.md#loading-users.\nVALUE = 1\n",
}
#: Tracked beside the committed tree for the Markdown pass only (git would
#: quote the newline): the extractor takes paths as the indexer reads them.
EXTRA = {ODD: f"# {ODD_HEADING}\n\nIt names `src/pkg/users.py`. " + "x" * 400 + ".\n"}
MARKDOWN_LAYERS = ("sections", "doc_edges", "doc_out", "overview")


def _no_credentials(_text: str) -> bool:
    return False


def write(manifest: bytes, blobs: dict[str, bytes], dest: Path) -> Path:
    (dest / "blobs").mkdir(parents=True, exist_ok=True)
    (dest / "manifest.json").write_bytes(manifest)
    for hexdigest, data in blobs.items():
        (dest / "blobs" / f"{hexdigest}.jsonl.gz").write_bytes(data)
    return dest


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> dict:
    """The committed tree, the writer's markdown answer, and two staged snapshots
    of the same graph: with the document layer, and as an older writer left it."""
    root = tmp_path_factory.mktemp("markdown-layers")
    repo = fx.build_repo(root / "repo", FILES)
    writer = gf.load_tool("repo_graph_shards")
    graph = gf.graph_of(repo)
    tracked = {path: text.encode() for path, text in {**FILES, **EXTRA}.items()}
    markdown = writer.markdown_rows(tracked.get, list(tracked),
                                    symbols=[s["id"] for s in graph["symbols"]],
                                    withhold=_no_credentials)
    given = copy.deepcopy(markdown)
    _key, manifest, blobs = writer.build(graph, tenant_id=gf.TENANT, repo_id=gf.REPO_ID,
                                         markdown=markdown)
    with_layer = write(manifest, blobs, root / "with")
    # The same graph and markdown through the writer when its overview render
    # cannot finish (`gf.build_without_overview`, the writer's own documented
    # route): how an index looks whose writer predates the overview.
    _k, no_ov_manifest, no_ov_blobs = gf.build_without_overview(
        graph, tenant_id=gf.TENANT, repo_id=gf.REPO_ID, markdown=copy.deepcopy(markdown))
    without_overview = write(no_ov_manifest, no_ov_blobs, root / "without-overview")
    # A manifest from before the layer existed: no `markdown` or
    # `markdown_shards` key at all, and none of its blobs.
    older = json.loads(manifest)
    md_blobs = {entry["blob"].split(":", 1)[1]
                for layer in older.get("markdown_shards", {}).values()
                for entry in layer.values()}
    older.pop("markdown", None)
    older.pop("markdown_shards", None)
    before = write(json.dumps(older).encode(),
                   {h: d for h, d in blobs.items() if h not in md_blobs}, root / "before")
    return {"writer": writer, "given": given, "with": with_layer, "before": before,
            "without_overview": without_overview, "manifest": json.loads(manifest),
            "no_overview_manifest": json.loads(no_ov_manifest)}


def _canon(rows: list[dict]) -> list[str]:
    return sorted(json.dumps(row, sort_keys=True) for row in rows)


def call(snap: Snapshot, tool: str, arguments: dict) -> tuple[dict, bool]:
    text, failed = tools.call(snap, Observation.empty(snap.commit_sha), tool, arguments)
    assert len(text) <= tools.ANSWER_CAP
    return json.loads(text), failed


def pages(snap: Snapshot, tool: str, arguments: dict) -> list[str]:
    out, cursor = [], None
    while True:
        asked = dict(arguments, **({"cursor": cursor} if cursor else {}))
        text, failed = tools.call(snap, Observation.empty(snap.commit_sha), tool, asked)
        out.append(f"{failed} {text}")
        cursor = json.loads(text).get("next_cursor")
        if cursor is None:
            return out


def _blob(snapshot: Path, entry: dict) -> Path:
    return snapshot / "blobs" / (entry["blob"].split(":", 1)[1] + ".jsonl.gz")


# --- the writer's names, held equal ---------------------------------------------

def test_the_reader_names_the_layers_and_version_the_writer_stores():
    writer = gf.load_tool("repo_graph_shards")
    assert snapshot_module.MARKDOWN_LAYERS == writer.MARKDOWN_LAYERS == MARKDOWN_LAYERS
    assert snapshot_module.MARKDOWN_VERSION == writer.MARKDOWN_VERSION
    assert set(MARKDOWN_LAYERS) <= set(ALL_LAYERS)
    # Appended: every layer the tools paged before keeps its place.
    assert ALL_LAYERS[-len(MARKDOWN_LAYERS):] == MARKDOWN_LAYERS


def test_the_index_tool_lists_the_new_layers():
    schema = next(t for t in tools.TOOLS if t["name"] == "index")["inputSchema"]
    assert list(schema["properties"]["layer"]["enum"]) == list(ALL_LAYERS)


# --- rows read back as the writer was given them ----------------------------------

def test_the_snapshot_reads_back_the_rows_the_writer_was_given(built):
    snap = Snapshot(built["with"])
    given = built["given"]["rows"]
    assert given["sections"] and given["edges"]
    for layer in ("sections", "doc_edges", "doc_out"):
        assert snap.has_layer(layer), layer
        assert snap.keys(layer) == sorted(built["manifest"]["markdown_shards"][layer])
    assert _canon(snap.markdown("sections")) == _canon(given["sections"])
    assert _canon(snap.markdown("doc_edges")) == _canon(given["edges"])
    assert _canon(snap.markdown("doc_out")) == _canon(given["edges"])
    assert snap.unreadable == {} and snap.unstaged == []


def test_a_path_reads_the_rows_the_writer_keys_under_it(built):
    snap = Snapshot(built["with"])
    edges = built["given"]["rows"]["edges"]
    into = [e for e in edges if e["to"] == USERS or e["to"].startswith(USERS + "#")]
    assert into, "the fixture's docs name src/pkg/users.py"
    assert _canon(snap.markdown("doc_edges", path=USERS)) == _canon(into)
    out = [e for e in edges if e["from"] == GUIDE or e["from"].startswith(GUIDE + "#")]
    assert _canon(snap.markdown("doc_out", path=GUIDE)) == _canon(out)
    sections = [r for r in built["given"]["rows"]["sections"] if r["path"] == GUIDE]
    assert [r["heading"] for r in snap.markdown("sections", path=GUIDE)] == \
        [r["heading"] for r in sections]
    # Code naming a doc is keyed by the doc it names.
    assert any(e["from"] == NOTES for e in snap.markdown("doc_edges", path=GUIDE))


def test_the_index_tool_pages_the_stored_rows(built):
    snap = Snapshot(built["with"])
    for layer in ("sections", "doc_edges", "doc_out"):
        listed, failed = call(snap, "index", {"layer": layer})
        assert not failed and listed["keys"] == len(snap.keys(layer)) > 0
        for key in snap.keys(layer):
            answer, failed = call(snap, "index", {"layer": layer, "key": key})
            assert not failed, answer
            entry = snap.entry(layer, key)
            assert entry is not None
            assert answer["total"] == entry["records"]
    answer, failed = call(snap, "index", {"layer": "sections", "path": GUIDE})
    assert not failed and answer["key"] == "docs"
    assert [r["path"] for r in answer["rows"]].count(GUIDE) >= 3


def test_a_snapshot_with_no_overview_reads_with_the_overview_absent(built):
    """A snapshot the writer stored no `overview` for (built by the writer with
    its overview render unavailable, see `built`): the layer is unknown, never an
    error or an empty map, and every other layer reads as in the full snapshot."""
    snap = Snapshot(built["without_overview"])
    assert "overview" not in built["no_overview_manifest"]["markdown_shards"]
    # The documented failure route: the writer names the overview it could not build.
    assert "markdown:overview" in built["no_overview_manifest"]["markdown"]["truncated"]
    assert not snap.has_layer("overview") and snap.markdown("overview") == []
    answer, failed = call(snap, "index", {"layer": "overview"})
    assert not failed and answer["keys"] == 0 and "overview" in answer["note"]
    _answer, failed = call(snap, "index", {"layer": "overview", "path": GUIDE})
    assert failed
    full = Snapshot(built["with"])
    for layer in ("sections", "doc_edges", "doc_out"):
        assert snap.has_layer(layer), layer
        assert snap.keys(layer) == full.keys(layer)
        assert _canon(snap.markdown(layer)) == _canon(full.markdown(layer))


def test_the_overview_the_writer_stored_is_what_the_reader_returns(built):
    """The real writer's overview, read by the real reader: the same rows, the
    same key names, through `Snapshot` and through the `index` tool."""
    stored = built["manifest"]["markdown_shards"].get("overview")
    assert stored, "the writer stores an overview beside the available document layer"
    snap = Snapshot(built["with"])
    assert snap.has_layer("overview")
    assert snap.keys("overview") == sorted(stored)
    expected: list[dict] = []
    for key in sorted(stored):
        raw = gzip.decompress(_blob(built["with"], stored[key]).read_bytes())
        rows = [json.loads(line) for line in raw.decode().splitlines() if line]
        assert rows and all(row["page"] == key for row in rows)
        assert len(rows) == stored[key]["records"]
        assert snap.markdown("overview", path=key) == rows
        expected += rows
    assert snap.markdown("overview") == expected
    assert snap.unreadable == {} and snap.unstaged == []
    listed, failed = call(snap, "index", {"layer": "overview"})
    assert not failed and listed["keys"] == len(stored)
    for key in sorted(stored):
        answer, failed = call(snap, "index", {"layer": "overview", "key": key})
        assert not failed, answer
        assert answer["total"] == stored[key]["records"]
        assert answer["rows"] == snap.markdown("overview", path=key)


# --- a snapshot written before the layer ----------------------------------------------

EXISTING = [("search", {"query": "load user"}), ("context", {"symbol": f"{USERS}#load_user"}),
            ("impact", {"symbol": f"{STORE}#fetch"}), ("tests_for", {"files": [USERS]}),
            ("neighbours", {"symbol": f"{USERS}#load_user"}),
            ("territory", {"files": [USERS, STORE]}), ("similar_changes", {"files": [USERS]}),
            ("rules_for", {"files": [USERS]}), ("call_graph", {"symbol": f"{USERS}#load_user"}),
            ("slice", {"files": [USERS], "include": ["callers", "callees", "tests", "docs"]}),
            ("lookup", {"op": "callers", "target": f"{STORE}#fetch"}),
            ("lookup", {"op": "outline", "target": USERS})]


def test_a_snapshot_from_before_the_layer_reads_it_as_absent(built):
    snap = Snapshot(built["before"])
    for layer in MARKDOWN_LAYERS:
        assert not snap.has_layer(layer) and snap.keys(layer) == []
        assert snap.markdown(layer) == [] and snap.markdown(layer, path=USERS) == []
        answer, failed = call(snap, "index", {"layer": layer})
        assert not failed and answer["keys"] == 0, answer
        assert answer["note"] == tools.NO_LAYER.format(layer=layer)
    assert snap.unreadable == {}


def test_every_existing_tool_answers_the_same_with_or_without_the_layer(built):
    with_layer, before = Snapshot(built["with"]), Snapshot(built["before"])
    questions = EXISTING + [("index", {"layer": layer}) for layer in ALL_LAYERS
                            if layer not in MARKDOWN_LAYERS]
    for tool, arguments in questions:
        assert pages(with_layer, tool, arguments) == pages(before, tool, arguments), tool


# --- refused shards ------------------------------------------------------------------

def _staged_copy(built: dict, dest: Path) -> tuple[Path, dict]:
    shutil.copytree(built["with"], dest)
    return dest, json.loads((dest / "manifest.json").read_text())


def _first(manifest: dict, layer: str) -> dict:
    """The entry of the layer's first key, the one `_assert_absent_...` asks for."""
    table = manifest["markdown_shards"][layer]
    return table[sorted(table)[0]]


def _assert_absent_and_the_rest_answers(snapshot: Path, layer: str) -> None:
    snap = Snapshot(snapshot)
    key = snap.keys(layer)[0] if snap.keys(layer) else None
    if key is not None:
        answer, failed = call(snap, "index", {"layer": layer, "key": key})
        assert not failed, answer
        assert answer["rows"] == [] and layer in answer["note"]
    assert snap.markdown(layer) == []
    assert not snap.has_layer(layer)
    assert layer in snap.unreadable
    answer, failed = call(snap, "index", {"layer": layer})
    assert not failed and answer["keys"] == 0 and layer in answer["note"]
    # Nothing else fails: the code graph, and the other document layers.
    for tool, arguments in EXISTING:
        _answer, failed = call(snap, tool, arguments)
        assert not failed, tool
    other = "doc_edges" if layer != "doc_edges" else "sections"
    assert snap.markdown(other), other


def test_a_shard_whose_bytes_are_not_its_name_is_refused(built, tmp_path):
    staged, manifest = _staged_copy(built, tmp_path / "s")
    _blob(staged, _first(manifest, "sections")).write_bytes(gzip.compress(
        b'{"id":"docs/guide.md#x","path":"docs/guide.md"}\n', mtime=0))
    _assert_absent_and_the_rest_answers(staged, "sections")


def test_a_shard_that_is_not_staged_reads_as_absent(built, tmp_path):
    staged, manifest = _staged_copy(built, tmp_path / "s")
    for entry in manifest["markdown_shards"]["doc_out"].values():
        _blob(staged, entry).unlink()
    snap = Snapshot(staged)
    assert not snap.has_layer("doc_out") and "doc_out" in snap.unstaged
    assert snap.markdown("doc_out") == [] and snap.markdown("sections")


def test_a_blob_name_that_leaves_the_snapshot_is_refused(built, tmp_path):
    staged, manifest = _staged_copy(built, tmp_path / "s")
    (tmp_path / "outside.jsonl.gz").write_bytes(gzip.compress(b"{}\n", mtime=0))
    key = sorted(manifest["markdown_shards"]["sections"])[0]
    manifest["markdown_shards"]["sections"][key]["blob"] = "sha256:../../outside"
    (staged / "manifest.json").write_text(json.dumps(manifest))
    _assert_absent_and_the_rest_answers(staged, "sections")


def test_a_staged_blob_that_links_outside_the_snapshot_is_refused(built, tmp_path):
    """The bytes are right, but they live outside the snapshot staged for this
    task: the reader opens nothing there, whatever they hold."""
    staged, manifest = _staged_copy(built, tmp_path / "s")
    blob = _blob(staged, _first(manifest, "doc_edges"))
    elsewhere = tmp_path / "elsewhere" / blob.name
    elsewhere.parent.mkdir()
    shutil.move(blob, elsewhere)
    blob.symlink_to(elsewhere)
    _assert_absent_and_the_rest_answers(staged, "doc_edges")


def test_a_blobs_directory_that_links_outside_the_snapshot_is_refused(built, tmp_path):
    """The blobs are all there and sound, but `blobs/` itself is a link out of
    the staged tree: nothing is opened through it."""
    staged, _manifest = _staged_copy(built, tmp_path / "s")
    elsewhere = tmp_path / "elsewhere"
    shutil.move(staged / "blobs", elsewhere)
    (staged / "blobs").symlink_to(elsewhere, target_is_directory=True)
    snap = Snapshot(staged)
    assert snap.markdown("sections") == [] and "sections" in snap.unreadable


class _StoreUnavailable(snapshot_module.SnapshotError):
    pass


class _FlakySource:
    """A source over the staged blobs whose first read fails as the service's
    store does when GCS answers 503 (a `SnapshotError` subclass), then recovers."""

    def __init__(self, inner: snapshot_module.DirectorySource) -> None:
        self.inner = inner
        self.failures = 1

    def decoded(self, hexdigest: str):
        if self.failures:
            self.failures -= 1
            raise _StoreUnavailable("storage answered HTTP 503")
        return self.inner.decoded(hexdigest)


def test_a_store_fault_is_not_remembered_as_an_unreadable_layer(built):
    """A transient storage error propagates (the service answers a retryable
    503) and leaves the cached snapshot able to read the layer next time."""
    manifest = (built["with"] / "manifest.json").read_bytes()
    source = _FlakySource(snapshot_module.DirectorySource(built["with"]))
    snap = Snapshot.from_manifest(manifest, manifest_digest=None, source=source)
    key = snap.keys("sections")[0]
    with pytest.raises(_StoreUnavailable):
        snap.shard("sections", key)
    assert snap.unreadable == {} and snap.has_layer("sections")
    answer, failed = call(snap, "index", {"layer": "sections", "key": key})
    assert not failed and answer["rows"] and "sections" not in snap.unreadable


@pytest.mark.parametrize("change", [{"available": False}, {"version": 2}, None])
def test_a_layer_the_manifest_does_not_offer_this_reader_reads_as_absent(built, tmp_path,
                                                                         change):
    """Not available, or a `markdown.version` newer than this reader: unknown
    (the writer's `read_markdown` reads it the same way)."""
    staged, manifest = _staged_copy(built, tmp_path / "s")
    if change is None:
        manifest.pop("markdown")
    else:
        manifest["markdown"].update(change)
    (staged / "manifest.json").write_text(json.dumps(manifest))
    snap = Snapshot(staged)
    for layer in MARKDOWN_LAYERS:
        assert not snap.has_layer(layer) and snap.markdown(layer) == []
        answer, failed = call(snap, "index", {"layer": layer})
        assert not failed and answer["keys"] == 0


# --- bounded and escaped -------------------------------------------------------------

def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _odd(row: dict) -> bool:
    return str(row.get("path", "")).startswith("docs/odd") or \
        str(row.get("from", "")).startswith("docs/odd")


def test_the_writer_stores_the_odd_heading_and_path_as_they_are(built):
    """The fixture is what the case says: the raw rows hold the control
    characters, so escaping them is the tools' work."""
    rows = [r for r in Snapshot(built["with"]).markdown("sections") if r["path"] == ODD]
    assert rows and any("\x1b" in part for part in rows[0]["heading"])


def test_answers_escape_and_bound_repository_strings(built, monkeypatch):
    snap = Snapshot(built["with"])
    seen = 0
    for cap in (600, 4096):
        monkeypatch.setattr(tools, "ANSWER_CAP", cap)
        for layer in ("sections", "doc_edges", "doc_out"):
            for key in snap.keys(layer):
                for line in pages(snap, "index", {"layer": layer, "key": key}):
                    failed, text = line.split(" ", 1)
                    assert failed == "False" and len(text) <= cap
                    assert text.isascii() and text.isprintable()
                    for row in json.loads(text)["rows"]:
                        for value in _strings(row):
                            assert not any(unicodedata.category(c) in ("Cc", "Zl", "Zp")
                                           for c in value), value
                        if _odd(row):
                            seen += 1
                        for part in row.get("heading") or []:
                            assert len(part) <= tools.SHOWN_TEXT
                        assert len(row.get("lead") or "") <= tools.SHOWN_TEXT
    assert seen, "the odd doc's rows were paged"


def test_an_odd_path_and_heading_are_shown_escaped_not_dropped(built):
    snap = Snapshot(built["with"])
    rows, cursor = [], None
    while True:
        args = {"layer": "sections", "key": "docs", **({"cursor": cursor} if cursor else {})}
        answer, failed = call(snap, "index", args)
        assert not failed
        rows += answer["rows"]
        cursor = answer["next_cursor"]
        if cursor is None:
            break
    odd = [r for r in rows if r.get("path", "").startswith("docs/odd")]
    assert odd, rows
    assert odd[0]["path"] == "docs/odd\\u000aname.md"
    heading = odd[0]["heading"][0]
    assert heading.startswith("Odd \\u001b[2J\\u0007 bell\\u007f del\\u0085 nel\\u2028 sep ")
    assert len(heading) <= tools.SHOWN_TEXT


# --- the version ---------------------------------------------------------------------

def test_tools_version_moved_with_the_document_layer():
    assert tools.TOOLS_VERSION == "5"


# --- a key the writer split over its shard cap reads as one key -------------------

#: docs/'s sections, and the edges into src/pkg/users.py and out of docs/, each
#: over the writer's real 1 MiB shard cap: 40 docs of 100 sections each.
SPLIT_DOCS = {
    f"docs/big_{number:03d}.md": f"# Big {number}\n\n" + "".join(
        f"## Part {part}\n\nPart {part} of big {number} explains `{USERS}` and "
        "`load_user` in some detail.\n\n" for part in range(100))
    for number in range(40)}


@pytest.fixture(scope="module")
def split(tmp_path_factory) -> dict:
    """The committed tree plus `SPLIT_DOCS`, through the real writer: a snapshot
    whose `sections`, `doc_edges` and `doc_out` each hold a split key."""
    root = tmp_path_factory.mktemp("markdown-split")
    repo = fx.build_repo(root / "repo", FILES)
    writer = gf.load_tool("repo_graph_shards")
    graph = gf.graph_of(repo)
    tracked = {path: text.encode() for path, text in {**FILES, **SPLIT_DOCS}.items()}
    markdown = writer.markdown_rows(tracked.get, list(tracked),
                                    symbols=[s["id"] for s in graph["symbols"]],
                                    withhold=_no_credentials)
    given = copy.deepcopy(markdown)
    _key, manifest, blobs = writer.build(graph, tenant_id=gf.TENANT, repo_id=gf.REPO_ID,
                                         markdown=markdown)
    return {"writer": writer, "given": given, "manifest": json.loads(manifest),
            "staged": write(manifest, blobs, root / "staged")}


def _split_keys(manifest: dict, layer: str) -> list[str]:
    return sorted(key for key in manifest["markdown_shards"][layer] if "#" in key)


def test_the_reader_splits_keys_as_the_writer_does(split):
    writer = split["writer"]
    assert snapshot_module._PART_KEY.pattern == writer._PART_KEY.pattern
    for layer in ("sections", "doc_edges", "doc_out"):
        table = split["manifest"]["markdown_shards"][layer]
        assert snapshot_module.shard_parts(table) == writer.shard_parts(table)


def test_every_row_of_a_split_key_reads_through_the_snapshot(split):
    manifest, given = split["manifest"], split["given"]["rows"]
    assert manifest["markdown"]["truncated"] == []
    for layer in ("sections", "doc_edges", "doc_out"):
        assert _split_keys(manifest, layer), f"the fixture splits no {layer} key"
    snap = Snapshot(split["staged"])
    # One key per directory, whatever the parts: no part is listed as a key.
    for layer in ("sections", "doc_edges", "doc_out"):
        keys = snap.keys(layer)
        assert keys == sorted({key.split("#", 1)[0]
                               for key in manifest["markdown_shards"][layer]})
        assert not [key for key in keys if "#" in key]
    assert _canon(snap.markdown("sections")) == _canon(given["sections"])
    assert _canon(snap.markdown("doc_edges")) == _canon(given["edges"])
    assert _canon(snap.markdown("doc_out")) == _canon(given["edges"])
    # By path: a doc in the last part, the edges into one file, out of one doc.
    last = sorted(SPLIT_DOCS)[-1]
    assert _canon(snap.markdown("sections", path=last)) == _canon(
        [r for r in given["sections"] if r["path"] == last])
    assert _canon(snap.markdown("doc_edges", path=USERS)) == _canon(
        [e for e in given["edges"] if e["to"].split("#", 1)[0] == USERS])
    assert _canon(snap.markdown("doc_out", path=last)) == _canon(
        [e for e in given["edges"] if e["from"].split("#", 1)[0] == last])
    assert snap.unreadable == {} and snap.unstaged == []


def test_a_split_keys_entry_and_index_page_count_every_part(split):
    manifest = split["manifest"]
    snap = Snapshot(split["staged"])
    table = manifest["markdown_shards"]["sections"]
    parts = [name for name in table if name.split("#", 1)[0] == "docs"]
    assert len(parts) >= 2
    entry = snap.entry("sections", "docs")
    assert entry is not None
    assert entry["records"] == sum(table[name]["records"] for name in parts)
    assert entry["records"] == len(snap.shard("sections", "docs").rows)
    assert entry["parts"] == [table[name] for name in
                              snapshot_module.shard_parts(table)["docs"]]
    assert snap.entry("sections", "docs#2") is None
    answer, failed = call(snap, "index", {"layer": "sections", "key": "docs"})
    assert not failed and answer["total"] == entry["records"]
    listed, failed = call(snap, "index", {"layer": "sections"})
    assert not failed and listed["keys"] == len(snap.keys("sections"))


def test_a_later_part_whose_bytes_are_not_its_name_refuses_the_layer(split, tmp_path):
    staged = tmp_path / "s"
    shutil.copytree(split["staged"], staged)
    later = split["manifest"]["markdown_shards"]["sections"][
        _split_keys(split["manifest"], "sections")[-1]]
    _blob(staged, later).write_bytes(gzip.compress(b'{"path":"docs/x.md"}\n', mtime=0))
    snap = Snapshot(staged)
    assert snap.markdown("sections", path=sorted(SPLIT_DOCS)[-1]) == []
    assert "sections" in snap.unreadable and not snap.has_layer("sections")
    assert snap.keys("sections") == [] and snap.entry("sections", "docs") is None
    assert snap.markdown("doc_edges"), "the other layers still read"


def test_a_later_part_that_links_outside_the_snapshot_is_refused(split, tmp_path):
    staged = tmp_path / "s"
    shutil.copytree(split["staged"], staged)
    blob = _blob(staged, split["manifest"]["markdown_shards"]["doc_out"][
        _split_keys(split["manifest"], "doc_out")[-1]])
    elsewhere = tmp_path / "elsewhere" / blob.name
    elsewhere.parent.mkdir()
    shutil.move(blob, elsewhere)
    blob.symlink_to(elsewhere)
    snap = Snapshot(staged)
    assert snap.markdown("doc_out") == [] and "doc_out" in snap.unreadable


class _FailsOn:
    """A source whose read of one blob fails once as a store fault, then recovers."""

    def __init__(self, inner: snapshot_module.DirectorySource, hexdigest: str) -> None:
        self.inner, self.hexdigest, self.failures = inner, hexdigest, 1

    def decoded(self, hexdigest: str):
        if hexdigest == self.hexdigest and self.failures:
            self.failures -= 1
            raise _StoreUnavailable("storage answered HTTP 503")
        return self.inner.decoded(hexdigest)


def test_a_store_fault_on_a_later_part_drops_nothing(split):
    later = split["manifest"]["markdown_shards"]["sections"][
        _split_keys(split["manifest"], "sections")[-1]]
    source = _FailsOn(snapshot_module.DirectorySource(split["staged"]),
                      later["blob"].split(":", 1)[1])
    snap = Snapshot.from_manifest((split["staged"] / "manifest.json").read_bytes(),
                                  manifest_digest=None, source=source)
    with pytest.raises(_StoreUnavailable):
        snap.markdown("sections")
    assert snap.unreadable == {} and snap.has_layer("sections")
    assert _canon(snap.markdown("sections")) == _canon(split["given"]["rows"]["sections"])


def test_a_snapshot_written_without_split_keys_reads_as_before(built):
    """The shape every snapshot before parts has: no key holds a `#`, and each
    key reads its one shard exactly as its manifest entry names it."""
    manifest = built["manifest"]
    snap = Snapshot(built["with"])
    for layer in MARKDOWN_LAYERS:
        table = manifest["markdown_shards"].get(layer) or {}
        assert not [key for key in table if "#" in key]
        assert snap.keys(layer) == sorted(table)
        for key, entry in table.items():
            assert snap.entry(layer, key) == entry


# --- the sections' body terms (added 2026-12-08) -----------------------------------

def _terms_first(manifest: dict) -> dict:
    table = manifest[snapshot_module.TERMS_KEY][snapshot_module.TERMS_LAYER]
    return table[sorted(table)[0]]


def test_the_reader_names_the_terms_layer_the_writer_stores_and_no_tool_pages_it(built):
    writer = built["writer"]
    assert snapshot_module.TERMS_LAYER == writer.TERMS_LAYER
    assert snapshot_module.TERMS_KEY == writer.TERMS_KEY
    # Never printed: the index tool does not know the layer.
    assert snapshot_module.TERMS_LAYER not in ALL_LAYERS
    snap = Snapshot(built["with"])
    _answer, failed = call(snap, "index", {"layer": snapshot_module.TERMS_LAYER})
    assert failed


def test_the_snapshot_reads_back_the_body_terms_the_writer_was_given(built):
    given = {row["id"]: row["terms"] for row in built["given"]["rows"]["terms"]}
    assert given
    assert Snapshot(built["with"]).body_terms() == given


def test_an_index_from_before_body_terms_reads_with_them_absent(built, tmp_path):
    staged, manifest = _staged_copy(built, tmp_path / "s")
    for entry in manifest[snapshot_module.TERMS_KEY][snapshot_module.TERMS_LAYER].values():
        _blob(staged, entry).unlink()
    manifest.pop(snapshot_module.TERMS_KEY)
    manifest.pop("markdown_terms")
    (staged / "manifest.json").write_text(json.dumps(manifest))
    snap = Snapshot(staged)
    assert snap.body_terms() == {} and snap.unreadable == {} and snap.unstaged == []
    assert _canon(snap.markdown("sections")) == _canon(Snapshot(built["with"]).markdown("sections"))


def test_an_index_whose_ceiling_dropped_the_terms_reads_without_them(built, tmp_path):
    writer = built["writer"]
    graph = gf.graph_of(fx.build_repo(tmp_path / "repo", FILES))
    _key, raw, blobs = writer.build(graph, tenant_id=gf.TENANT, repo_id=gf.REPO_ID,
                                    markdown=copy.deepcopy(built["given"]))
    total = sum(len(b) for b in blobs.values())
    _key, raw, blobs = writer.build(graph, tenant_id=gf.TENANT, repo_id=gf.REPO_ID,
                                    markdown=copy.deepcopy(built["given"]),
                                    max_commit_bytes=total - 1)
    assert "markdown:terms" in json.loads(raw)["truncated"]
    snap = Snapshot(write(raw, dict(blobs), tmp_path / "cut"))
    assert snap.body_terms() == {} and snap.unreadable == {}
    assert snap.markdown("sections") and snap.markdown("doc_edges")


def test_terms_whose_blobs_were_not_staged_read_as_absent(built, tmp_path):
    staged, manifest = _staged_copy(built, tmp_path / "s")
    _blob(staged, _terms_first(manifest)).unlink()
    snap = Snapshot(staged)
    assert snap.body_terms() == {} and snapshot_module.TERMS_LAYER in snap.unstaged
    assert snap.markdown("sections")


@pytest.mark.parametrize("fault", ["bytes", "link"])
def test_a_refused_terms_shard_makes_only_the_terms_absent(built, tmp_path, fault):
    staged, manifest = _staged_copy(built, tmp_path / "s")
    blob = _blob(staged, _terms_first(manifest))
    if fault == "bytes":
        blob.write_bytes(gzip.compress(b'{"id":"docs/guide.md#x","terms":["x"]}\n', mtime=0))
    else:
        elsewhere = tmp_path / "elsewhere" / blob.name
        elsewhere.parent.mkdir()
        shutil.move(blob, elsewhere)
        blob.symlink_to(elsewhere)
    snap = Snapshot(staged)
    assert snap.body_terms() == {}
    assert snapshot_module.TERMS_LAYER in snap.unreadable
    assert snap.markdown("sections") and snap.markdown("doc_edges")


def test_a_store_fault_on_the_terms_propagates_and_drops_nothing(built):
    manifest = (built["with"] / "manifest.json").read_bytes()
    source = _FlakySource(snapshot_module.DirectorySource(built["with"]))
    snap = Snapshot.from_manifest(manifest, manifest_digest=None, source=source)
    with pytest.raises(_StoreUnavailable):
        snap.body_terms()
    assert snap.unreadable == {} and snap.has_layer(snapshot_module.TERMS_LAYER)
    assert snap.body_terms()


def test_a_reader_from_before_body_terms_reads_a_new_index(built):
    """An older reader knows only MARKDOWN_LAYERS under `markdown_shards` and
    refuses any other layer there: the new index keeps the terms elsewhere."""
    manifest = built["manifest"]
    assert set(manifest["markdown_shards"]) <= set(MARKDOWN_LAYERS)
    assert manifest[snapshot_module.TERMS_KEY]
    older = {k: v for k, v in manifest.items() if k not in (snapshot_module.TERMS_KEY,
                                                            "markdown_terms")}
    assert built["writer"]._markdown_shards(manifest) == built["writer"]._markdown_shards(older)


# --- the names that are no symbol (added 2026-12-27) --------------------------------

@pytest.fixture(scope="module")
def named(built, tmp_path_factory) -> dict:
    """The tree of `built` with a doc naming two constants no symbol answers to."""
    root = tmp_path_factory.mktemp("markdown-names")
    writer = built["writer"]
    files = {**FILES, "docs/slots.md": ("# Slots\n\n## Gate\n\n`GATE_SLOTS` and "
                                        "`MAX_ORIGINS`.\n\n## Rest\n\n`GATE_SLOTS`.\n")}
    graph = gf.graph_of(fx.build_repo(root / "repo", files))
    tracked = {path: text.encode() for path, text in files.items()}
    markdown = writer.markdown_rows(tracked.get, list(tracked),
                                    symbols=[s["id"] for s in graph["symbols"]],
                                    withhold=_no_credentials)
    given = copy.deepcopy(markdown)
    _key, manifest, blobs = writer.build(graph, tenant_id=gf.TENANT, repo_id=gf.REPO_ID,
                                         markdown=markdown)
    return {"writer": writer, "given": given, "with": write(manifest, blobs, root / "with")}


def test_the_snapshot_reads_back_the_names_the_writer_was_given(named):
    writer = named["writer"]
    assert (snapshot_module.NAMES_LAYER, snapshot_module.NAMES_KEY) == (
        writer.NAMES_LAYER, writer.NAMES_KEY)
    snap = Snapshot(named["with"])
    given: dict[str, list[str]] = {}
    for row in named["given"]["rows"]["names"]:
        given.setdefault(row["name"], []).append(row["section"])
    assert {k: sorted(v) for k, v in snap.text_names().items()} == \
        {k: sorted(v) for k, v in given.items()}
    assert snap.text_names()["GATE_SLOTS"] == ["docs/slots.md#slots/gate",
                                              "docs/slots.md#slots/rest"]
    assert snap.text_names_cap() == writer._markdown_module().MAX_NAME_SECTIONS
    # The index tool does not page it, as it does not the body terms.
    assert snapshot_module.NAMES_LAYER not in ALL_LAYERS


def test_an_index_from_before_the_names_loads_and_answers_none(named, tmp_path):
    staged, manifest = _staged_copy(named, tmp_path / "s")
    for entry in manifest.pop(snapshot_module.NAMES_KEY)[snapshot_module.NAMES_LAYER].values():
        _blob(staged, entry).unlink()
    manifest.pop("markdown_names")
    (staged / "manifest.json").write_text(json.dumps(manifest))
    snap = Snapshot(staged)
    assert snap.text_names() == {} and snap.text_names_cap() is None
    assert snap.unreadable == {} and snap.unstaged == []
    assert snap.body_terms() == Snapshot(named["with"]).body_terms()


@pytest.mark.parametrize("fault", ["unstaged", "bytes"])
def test_names_that_cannot_be_read_make_only_the_names_absent(named, tmp_path, fault):
    staged, manifest = _staged_copy(named, tmp_path / "s")
    table = manifest[snapshot_module.NAMES_KEY][snapshot_module.NAMES_LAYER]
    blob = _blob(staged, table[sorted(table)[0]])
    if fault == "unstaged":
        blob.unlink()
    else:
        blob.write_bytes(gzip.compress(b'{"name":"x","section":"docs/slots.md#x"}\n', mtime=0))
    snap = Snapshot(staged)
    assert snap.text_names() == {}
    assert snapshot_module.NAMES_LAYER in (
        snap.unstaged if fault == "unstaged" else snap.unreadable)
    assert snap.body_terms() and snap.markdown("sections")
