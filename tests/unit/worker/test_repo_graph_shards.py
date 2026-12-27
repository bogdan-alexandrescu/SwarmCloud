# source-text: contract - the indexer Dockerfile must COPY the writer and every module it loads by path (repo_index_history, repo_index_markdown, repo_index_overview) beside it
"""The graph shard writer and the blob sweep (docs/repo-index.md §2.5, lane RI9).

RI3's extractor writes the graph as one document (`--graph-out`, schema
`swarm.repo-graph/v1`). §2.5 stores it per commit under the tenant's own
prefix as content-addressed blobs and a manifest:

    tenants/<tenant>/repos/<repo_id>/graph/<commit_sha>/manifest.json
    tenants/<tenant>/repos/<repo_id>/graph/blobs/<sha256>.jsonl.gz

What each group holds, and why it matters:

* identical input gives identical blobs and an identical manifest digest,
  because the digest is what promotion records and every later read checks:
  a rerun that came out different would read as a rewritten graph;
* edges are sharded twice, by the callee's module ("who calls X" reads one
  shard) and by the caller's;
* an incremental commit writes only the shards whose content changed;
* the 256 MiB ceiling drops low-confidence symbol edges first and says so;
* the sweep never removes a blob a manifest names, removes an old orphan,
  keeps a young one (a writer may be between its blobs and its manifest),
  and deletes nothing at all when it cannot read every manifest.

Offline: the store is a directory; the GCS store is driven through a fake
`gcloud` runner, so no credential and no network is needed.
"""

from __future__ import annotations

import copy
import gzip
import hashlib
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

import repo_index_fixtures as fx

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_DIR = REPO_ROOT / "images" / "agent-runtime-indexer" / "repo-index"
WRITER = TOOL_DIR / "repo_graph_shards.py"
EXTRACTOR = TOOL_DIR / "repo_index_extract.py"
DOCKERFILE = REPO_ROOT / "images" / "agent-runtime-indexer" / "Dockerfile"

TENANT = "eng"
REPO_ID = "gh-example-org-widgets"


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"nothing at {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def shards() -> Any:
    return _load("repo_graph_shards", WRITER)


def _sha(word: str) -> str:
    return hashlib.sha1(word.encode("utf-8")).hexdigest()


def _symbol(path: str, name: str, line: int = 1) -> dict:
    return {"id": f"{path}#{name}", "kind": "function", "path": path, "start_line": line,
            "end_line": line + 2, "language": "python", "exported": True}


def _edge(frm: str, to: str, confidence: float = 0.6, kind: str = "call",
          evidence: str = "ast") -> dict:
    return {"from": frm, "to": to, "kind": kind, "evidence": evidence,
            "confidence": confidence, "also_evidence": [], "path": frm.split("#")[0],
            "line": 2, "sites": 1}


def graph_doc(commit: str = "one", *, extra_api_symbol: bool = False) -> dict:
    """A small `swarm.repo-graph/v1` document over three modules."""
    symbols = [
        _symbol("src/api/users.py", "get_user", 10),
        _symbol("src/api/users.py", "load_user", 20),
        _symbol("src/store/db.py", "fetch", 1),
        _symbol("tests/api/test_users.py", "test_get_user", 3),
    ]
    if extra_api_symbol:
        symbols.append(_symbol("src/api/users.py", "delete_user", 40))
    edges = [
        _edge("src/api/users.py#get_user", "src/api/users.py#load_user", 0.6),
        _edge("src/api/users.py#load_user", "src/store/db.py#fetch", 0.6),
        _edge("tests/api/test_users.py#test_get_user", "src/api/users.py#get_user", 0.6),
        _edge("src/api/users.py#load_user", "src/store/db.py#fetch_many", 0.3),
        _edge("src/api/users.py", "src/store/db.py", 0.4, kind="import", evidence="import"),
    ]
    tests = [
        {"symbol": "src/api/users.py#get_user", "test": "tests/api/test_users.py#test_get_user",
         "depth": 1, "confidence": 0.6},
        {"symbol": "src/store/db.py#fetch", "test": "tests/api/test_users.py#test_get_user",
         "depth": 3, "confidence": 0.216},
    ]
    files = [
        {"path": "src/api/users.py", "language": "python", "lines": 50, "bytes": 900,
         "status": "parsed", "reason": None, "test": False},
        {"path": "src/store/db.py", "language": "python", "lines": 10, "bytes": 200,
         "status": "parsed", "reason": None, "test": False},
        {"path": "tests/api/test_users.py", "language": "python", "lines": 8, "bytes": 150,
         "status": "parsed", "reason": None, "test": True},
    ]
    return {
        "schema": "swarm.repo-graph/v1", "kind": "full", "commit_sha": _sha(commit),
        "branch": "main", "base_sha": None,
        "languages": [{"language": "python", "files": 3}],
        "truncated": [], "extractor": {"name": "swarm-repo-index", "version": "1"},
        "symbols": symbols, "call_edges": edges, "symbol_test_map": tests, "files": files,
    }


def _tree(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file()}


def _write(shards: Any, root: Path, document: dict, **kwargs: Any) -> dict:
    store = shards.LocalStore(root)
    return shards.write_graph(document, store, tenant_id=TENANT, repo_id=REPO_ID, **kwargs)


def _read_shard(shards: Any, root: Path, manifest: dict, kind: str, module: str) -> list[dict]:
    entry = manifest["shards"][kind][module]
    digest = entry["blob"].split(":", 1)[1]
    raw = (root / shards.graph_root(TENANT, REPO_ID) / "blobs" / f"{digest}{shards.BLOB_SUFFIX}"
           ).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == digest
    return [json.loads(line) for line in gzip.decompress(raw).decode().splitlines()]


# --------------------------------------------------------------------------
# determinism: identical input -> identical blobs and digest
# --------------------------------------------------------------------------

def test_identical_input_gives_identical_blobs_and_digest(shards, tmp_path):
    first = _write(shards, tmp_path / "a", graph_doc())
    # The same graph, every object's keys in another order.
    reordered = graph_doc()
    for key in ("symbols", "call_edges", "symbol_test_map", "files"):
        reordered[key] = [dict(reversed(list(row.items()))) for row in reordered[key]]
    second = _write(shards, tmp_path / "b", dict(reversed(list(reordered.items()))))
    assert first["manifest_digest"] == second["manifest_digest"]
    assert first["manifest_digest"].startswith("sha256:")
    assert _tree(tmp_path / "a") == _tree(tmp_path / "b")
    manifest_bytes = (tmp_path / "a" / first["manifest"]).read_bytes()
    assert first["manifest_digest"] == "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()


def test_the_order_of_the_graphs_lists_does_not_change_a_blob(shards, tmp_path):
    first = _write(shards, tmp_path / "a", graph_doc())
    shuffled = graph_doc()
    for key in ("symbols", "call_edges", "symbol_test_map", "files"):
        shuffled[key] = list(reversed(shuffled[key]))
    second = _write(shards, tmp_path / "b", shuffled)
    m1 = json.loads((tmp_path / "a" / first["manifest"]).read_text())
    m2 = json.loads((tmp_path / "b" / second["manifest"]).read_text())
    assert m1["shards"] == m2["shards"]
    assert _blob_names(shards, tmp_path / "a") == _blob_names(shards, tmp_path / "b")


def test_every_blob_is_named_by_the_sha256_of_its_bytes(shards, tmp_path):
    report = _write(shards, tmp_path, graph_doc())
    blobs = sorted((tmp_path / shards.graph_root(TENANT, REPO_ID) / "blobs").iterdir())
    assert blobs and len(blobs) == report["blobs_written"]
    for blob in blobs:
        digest = blob.name[: -len(shards.BLOB_SUFFIX)]
        assert hashlib.sha256(blob.read_bytes()).hexdigest() == digest


def test_a_different_graph_gives_a_different_digest(shards, tmp_path):
    one = _write(shards, tmp_path, graph_doc())
    other = graph_doc()
    other["call_edges"][0]["confidence"] = 0.95
    two = _write(shards, tmp_path / "other", other)
    assert one["manifest_digest"] != two["manifest_digest"]


# --------------------------------------------------------------------------
# the layout §2.5 names
# --------------------------------------------------------------------------

def test_the_manifest_lives_at_the_commit_under_the_tenant_prefix(shards, tmp_path):
    report = _write(shards, tmp_path, graph_doc())
    assert report["manifest"] == (
        f"tenants/{TENANT}/repos/{REPO_ID}/graph/{_sha('one')}/manifest.json"
    )
    manifest = json.loads((tmp_path / report["manifest"]).read_text())
    assert manifest["schema"] == shards.MANIFEST_SCHEMA
    assert manifest["tenant_id"] == TENANT and manifest["repo_id"] == REPO_ID
    assert manifest["commit_sha"] == _sha("one")
    assert manifest["counts"] == {"symbols": 4, "call_edges": 5, "symbol_test_map": 2,
                                  "files": 3,
                                  # Format 3's index layers (lane KG2): none in
                                  # a version-2 document.
                                  "communities": 0, "terms": 0, "signatures": 0,
                                  "signature_changes": 0, "flows": 0}
    assert manifest["languages"] == [{"language": "python", "files": 3}]
    assert manifest["truncated"] == []


def test_edges_are_sharded_by_the_callee_module_and_by_the_caller_module(shards, tmp_path):
    report = _write(shards, tmp_path, graph_doc())
    manifest = json.loads((tmp_path / report["manifest"]).read_text())
    callers_of_store = _read_shard(shards, tmp_path, manifest, "callers", "src/store")
    assert {(e["from"], e["to"]) for e in callers_of_store} == {
        ("src/api/users.py#load_user", "src/store/db.py#fetch"),
        ("src/api/users.py#load_user", "src/store/db.py#fetch_many"),
        ("src/api/users.py", "src/store/db.py"),
    }
    callees_of_api = _read_shard(shards, tmp_path, manifest, "callees", "src/api")
    assert {e["to"] for e in callees_of_api} == {
        "src/api/users.py#load_user", "src/store/db.py#fetch", "src/store/db.py#fetch_many",
        "src/store/db.py",
    }
    symbols = _read_shard(shards, tmp_path, manifest, "symbols", "src/api")
    assert [s["id"] for s in symbols] == ["src/api/users.py#get_user",
                                          "src/api/users.py#load_user"]
    tests = _read_shard(shards, tmp_path, manifest, "tests", "src/store")
    assert tests == [{"symbol": "src/store/db.py#fetch",
                      "test": "tests/api/test_users.py#test_get_user", "depth": 3,
                      "confidence": 0.216}]
    assert set(manifest["shards"]["files"]) == {"src/api", "src/store", "tests/api"}


def test_a_file_at_the_root_is_in_the_dot_module(shards):
    assert shards.module_of("setup.py#main") == "."
    assert shards.module_of("Makefile") == "."
    assert shards.module_of("a/b/c.py#X.y") == "a/b"


def test_an_unsafe_tenant_or_repo_id_is_refused(shards, tmp_path):
    for tenant, repo in (("../other", REPO_ID), (TENANT, "a/b"), ("", REPO_ID)):
        with pytest.raises(ValueError):
            _write_as(shards, tmp_path, tenant, repo)


def _write_as(shards, root, tenant, repo):
    return shards.write_graph(graph_doc(), shards.LocalStore(root), tenant_id=tenant,
                              repo_id=repo)


def test_a_document_that_is_not_a_graph_is_refused(shards, tmp_path):
    document = graph_doc()
    document["schema"] = "swarm.repo-index/v1"
    with pytest.raises(ValueError, match="swarm.repo-graph/v1"):
        _write(shards, tmp_path, document)
    document = graph_doc()
    document["commit_sha"] = "main"
    with pytest.raises(ValueError, match="commit_sha"):
        _write(shards, tmp_path, document)


# --------------------------------------------------------------------------
# incremental: only what changed is written
# --------------------------------------------------------------------------

def test_an_incremental_commit_writes_only_the_changed_shards(shards, tmp_path):
    first = _write(shards, tmp_path, graph_doc("one"))
    second_doc = graph_doc("two", extra_api_symbol=True)
    second = _write(shards, tmp_path, second_doc)
    assert second["blobs_written"] == 1, second
    assert second["blobs_reused"] == first["blobs_written"] + first["blobs_reused"] - 1
    m1 = json.loads((tmp_path / first["manifest"]).read_text())
    m2 = json.loads((tmp_path / second["manifest"]).read_text())
    assert m1["shards"]["symbols"]["src/api"] != m2["shards"]["symbols"]["src/api"]
    assert m1["shards"]["callers"] == m2["shards"]["callers"]
    # Rewriting the same commit writes nothing new.
    again = _write(shards, tmp_path, second_doc)
    assert again["blobs_written"] == 0 and again["manifest_digest"] == second["manifest_digest"]


# --------------------------------------------------------------------------
# the 256 MiB ceiling
# --------------------------------------------------------------------------

def test_over_the_ceiling_low_confidence_symbol_edges_go_first_and_it_says_so(shards, tmp_path):
    full = _write(shards, tmp_path / "full", graph_doc())
    ceiling = full["stored_bytes"] - 1
    cut = _write(shards, tmp_path / "cut", graph_doc(), max_commit_bytes=ceiling)
    manifest = json.loads((tmp_path / "cut" / cut["manifest"]).read_text())
    assert "call_edges:below_0.4" in manifest["truncated"]
    kept = [e for kind in ("callers",) for module in manifest["shards"][kind]
            for e in _read_shard(shards, tmp_path / "cut", manifest, kind, module)]
    assert all(e["confidence"] >= 0.4 or e["kind"] == "import" for e in kept)
    assert ("src/api/users.py", "src/store/db.py") in {(e["from"], e["to"]) for e in kept}
    assert cut["stored_bytes"] <= ceiling


def test_far_over_the_ceiling_only_module_level_edges_are_kept(shards, tmp_path):
    modules_only = graph_doc()
    modules_only["call_edges"] = [e for e in modules_only["call_edges"] if e["kind"] == "import"]
    ceiling = _write(shards, tmp_path / "floor", modules_only)["stored_bytes"]
    cut = _write(shards, tmp_path / "cut", graph_doc(), max_commit_bytes=ceiling)
    manifest = json.loads((tmp_path / "cut" / cut["manifest"]).read_text())
    assert "call_edges:below_0.4" in manifest["truncated"]
    assert "call_edges:symbol" in manifest["truncated"]
    kept = [e for module in manifest["shards"]["callers"]
            for e in _read_shard(shards, tmp_path / "cut", manifest, "callers", module)]
    assert kept and all(e["kind"] == "import" for e in kept)
    assert manifest["counts"]["call_edges"] == len(kept)


def test_a_graph_still_over_the_ceiling_is_refused_and_nothing_is_written(shards, tmp_path):
    with pytest.raises(ValueError, match="ceiling"):
        _write(shards, tmp_path, graph_doc(), max_commit_bytes=1)
    assert not any(p.is_file() for p in tmp_path.rglob("*"))


# --------------------------------------------------------------------------
# the sweep
# --------------------------------------------------------------------------

def _blob_names(shards, root: Path) -> set[str]:
    blobs = root / shards.graph_root(TENANT, REPO_ID) / "blobs"
    return {p.name for p in blobs.iterdir()} if blobs.is_dir() else set()


def _age(path: Path, days: float) -> None:
    moment = time.time() - days * 86_400
    os.utime(path, (moment, moment))


def _referenced(shards, root: Path, report: dict) -> set[str]:
    manifest = json.loads((root / report["manifest"]).read_text())
    return {entry["blob"].split(":", 1)[1] + shards.BLOB_SUFFIX
            for kind in manifest["shards"].values() for entry in kind.values()}


def test_the_sweep_keeps_referenced_blobs_and_removes_orphans(shards, tmp_path):
    report = _write(shards, tmp_path, graph_doc())
    blobs = tmp_path / shards.graph_root(TENANT, REPO_ID) / "blobs"
    referenced = _referenced(shards, tmp_path, report)
    orphan = blobs / (hashlib.sha256(b"orphan").hexdigest() + shards.BLOB_SUFFIX)
    orphan.write_bytes(b"orphan")
    for blob in blobs.iterdir():
        _age(blob, 3)
    now = datetime.now(timezone.utc)
    result = shards.sweep(shards.LocalStore(tmp_path), tenant_id=TENANT, repo_id=REPO_ID, now=now)
    assert result["deleted"] == 1 and result["kept_referenced"] == len(referenced)
    assert _blob_names(shards, tmp_path) == referenced
    assert result["refused"] is None


def test_the_sweep_keeps_a_blob_any_manifest_references(shards, tmp_path):
    one = _write(shards, tmp_path, graph_doc("one"))
    two = _write(shards, tmp_path, graph_doc("two", extra_api_symbol=True))
    for blob in (tmp_path / shards.graph_root(TENANT, REPO_ID) / "blobs").iterdir():
        _age(blob, 30)
    shards.sweep(shards.LocalStore(tmp_path), tenant_id=TENANT, repo_id=REPO_ID,
                 now=datetime.now(timezone.utc))
    kept = _blob_names(shards, tmp_path)
    assert _referenced(shards, tmp_path, one) <= kept
    assert _referenced(shards, tmp_path, two) <= kept


def test_the_sweep_keeps_a_young_orphan(shards, tmp_path):
    _write(shards, tmp_path, graph_doc())
    blobs = tmp_path / shards.graph_root(TENANT, REPO_ID) / "blobs"
    young = blobs / (hashlib.sha256(b"in flight").hexdigest() + shards.BLOB_SUFFIX)
    young.write_bytes(b"in flight")
    result = shards.sweep(shards.LocalStore(tmp_path), tenant_id=TENANT, repo_id=REPO_ID,
                          now=datetime.now(timezone.utc))
    assert young.exists()
    assert result["deleted"] == 0 and result["kept_young"] == 1


def test_the_sweep_deletes_nothing_when_a_manifest_cannot_be_read(shards, tmp_path):
    _write(shards, tmp_path, graph_doc("one"))
    broken = tmp_path / shards.graph_root(TENANT, REPO_ID) / _sha("two") / "manifest.json"
    broken.parent.mkdir(parents=True)
    broken.write_text("{not json")
    blobs = tmp_path / shards.graph_root(TENANT, REPO_ID) / "blobs"
    orphan = blobs / (hashlib.sha256(b"orphan").hexdigest() + shards.BLOB_SUFFIX)
    orphan.write_bytes(b"orphan")
    for blob in blobs.iterdir():
        _age(blob, 30)
    before = _blob_names(shards, tmp_path)
    result = shards.sweep(shards.LocalStore(tmp_path), tenant_id=TENANT, repo_id=REPO_ID,
                          now=datetime.now(timezone.utc))
    assert result["deleted"] == 0 and result["refused"]
    assert _sha("two") in result["refused"]
    assert _blob_names(shards, tmp_path) == before


def test_the_sweep_leaves_alone_what_it_did_not_write(shards, tmp_path):
    _write(shards, tmp_path, graph_doc())
    blobs = tmp_path / shards.graph_root(TENANT, REPO_ID) / "blobs"
    stranger = blobs / "README.txt"
    stranger.write_text("not a blob")
    _age(stranger, 30)
    shards.sweep(shards.LocalStore(tmp_path), tenant_id=TENANT, repo_id=REPO_ID,
                 now=datetime.now(timezone.utc))
    assert stranger.exists()


def test_the_sweep_stays_inside_one_registration(shards, tmp_path):
    _write(shards, tmp_path, graph_doc())
    other = tmp_path / shards.graph_root(TENANT, "gh-example-org-other") / "blobs"
    other.mkdir(parents=True)
    foreign = other / (hashlib.sha256(b"x").hexdigest() + shards.BLOB_SUFFIX)
    foreign.write_bytes(b"x")
    _age(foreign, 30)
    shards.sweep(shards.LocalStore(tmp_path), tenant_id=TENANT, repo_id=REPO_ID,
                 now=datetime.now(timezone.utc))
    assert foreign.exists()


# --------------------------------------------------------------------------
# the GCS store, through a fake gcloud
# --------------------------------------------------------------------------

class FakeGcloud:
    """`gcloud storage` over a dict, recording every argv it was given."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.created: dict[str, str] = {}
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], data: bytes | None = None) -> bytes:
        self.calls.append(list(argv))
        assert argv[:2] == ["gcloud", "storage"], argv
        verb = argv[2]
        if verb == "cp":
            *sources, target = [a for a in argv[3:] if not a.startswith("--")]
            if sources != ["-"]:
                # A batch (lane IX1): local files into a bucket directory by
                # their names, or bucket objects into a local directory.
                for source in sources:
                    if target.startswith("gs://"):
                        url = target.rstrip("/") + "/" + Path(source).name
                        if "--no-clobber" in argv and url in self.objects:
                            continue
                        self.objects[url] = Path(source).read_bytes()
                        self.created[url] = "2026-10-05T09:00:00Z"
                    else:
                        (Path(target) / source.rsplit("/", 1)[-1]).write_bytes(
                            self.objects[source])
                return b""
            if "--no-clobber" in argv and target in self.objects:
                return b""
            self.objects[target] = data or b""
            self.created[target] = "2026-10-05T09:00:00Z"
            return b""
        if verb == "cat":
            target = argv[-1]
            if target not in self.objects:
                raise FileNotFoundError(target)
            return self.objects[target]
        if verb == "ls":
            prefix = argv[-1].rstrip("*")
            rows = [{"url": k, "creation_time": self.created[k]}
                    for k in sorted(self.objects) if k.startswith(prefix)]
            return json.dumps(rows).encode()
        if verb == "rm":
            self.objects.pop(argv[-1], None)
            return b""
        raise AssertionError(f"unexpected gcloud call {argv}")


def test_the_gcs_store_writes_blobs_without_clobbering_and_the_manifest_last(shards):
    fake = FakeGcloud()
    store = shards.GcsStore("swarm-artifacts-example-project", run=fake)
    report = shards.write_graph(graph_doc(), store, tenant_id=TENANT, repo_id=REPO_ID)
    uploads = [c for c in fake.calls if c[2] == "cp" and c[-1].startswith("gs://")]
    assert uploads[-1][-1] == f"gs://swarm-artifacts-example-project/{report['manifest']}"
    # The blobs in one batch (lane IX1), never clobbering; the manifest last.
    assert len(uploads) == 2 and "--no-clobber" in uploads[0]
    assert f"gs://swarm-artifacts-example-project/{report['manifest']}" in fake.objects
    for call in fake.calls:
        assert all(part.startswith(f"gs://swarm-artifacts-example-project/tenants/{TENANT}/")
                   for part in call if part.startswith("gs://")), call


def test_the_gcs_sweep_reads_creation_times_and_removes_old_orphans(shards):
    fake = FakeGcloud()
    store = shards.GcsStore("swarm-artifacts-example-project", run=fake)
    shards.write_graph(graph_doc(), store, tenant_id=TENANT, repo_id=REPO_ID)
    root = f"gs://swarm-artifacts-example-project/{shards.graph_root(TENANT, REPO_ID)}"
    orphan = f"{root}/blobs/{hashlib.sha256(b'o').hexdigest()}{shards.BLOB_SUFFIX}"
    fake.objects[orphan] = b"o"
    fake.created[orphan] = "2026-09-01T00:00:00Z"
    now = datetime(2026, 10, 5, 12, tzinfo=timezone.utc)
    result = shards.sweep(store, tenant_id=TENANT, repo_id=REPO_ID, now=now)
    assert orphan not in fake.objects
    # The blobs just written are under a day old: kept even if unreferenced.
    assert result["deleted"] == 1


# --------------------------------------------------------------------------
# the CLI, on the extractor's real output
# --------------------------------------------------------------------------

def test_the_cli_shards_the_extractors_graph_and_records_the_digest_in_the_index(
    shards, tmp_path
):
    extractor = _load("repo_index_extract", EXTRACTOR)
    repo = fx.build_repo(tmp_path / "repo", fx.PYTHON_APP)
    index_file, graph_file = tmp_path / "out" / "repo-index.json", tmp_path / "out" / "graph.json"
    assert extractor.main(["--repo", str(repo), "--out", str(index_file),
                           "--graph-out", str(graph_file)]) == 0
    store = tmp_path / "bucket"
    code = shards.main(["write", "--graph", str(graph_file), "--store", str(store),
                        "--tenant", TENANT, "--repo-id", REPO_ID, "--index", str(index_file)])
    assert code == 0
    graph = json.loads(graph_file.read_text())
    manifest_key = (f"tenants/{TENANT}/repos/{REPO_ID}/graph/{graph['commit_sha']}/"
                    "manifest.json")
    manifest_bytes = (store / manifest_key).read_bytes()
    manifest = json.loads(manifest_bytes)
    assert manifest["counts"]["symbols"] == len(graph["symbols"])
    assert manifest["counts"]["call_edges"] == len(graph["call_edges"])
    assert manifest["graph_digest"] == "sha256:" + hashlib.sha256(
        graph_file.read_bytes()).hexdigest()
    index = json.loads(index_file.read_text())
    assert index["graph"]["manifest_digest"] == (
        "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()
    )
    # The index document itself is stored as the manifest's `document` layer
    # (lane GS-INDEXDOC), one shard per section, in the extractor's order.
    assert manifest["document"]["available"] is True, manifest["document"]
    back = shards.read_document(shards.LocalStore(str(store)), tenant_id=TENANT,
                                repo_id=REPO_ID, commit_sha=graph["commit_sha"])
    assert back == {section: index.get(section) or [] for section in shards.DOCUMENT_SECTIONS}
    assert manifest["document"]["counts"] == {
        section: len(index.get(section) or []) for section in shards.DOCUMENT_SECTIONS}


def test_the_image_ships_the_shard_writer():
    text = DOCKERFILE.read_text()
    assert "repo-index/repo_graph_shards.py" in text
    assert "/usr/local/bin/swarm-repo-graph" in text
    assert "swarm-repo-graph --self-test" in text


def test_the_self_test_passes(shards, capsys):
    assert shards.main(["--self-test"]) == 0
    assert "repo-graph self-test: ok" in capsys.readouterr().out


def test_the_writer_never_mutates_its_input(shards, tmp_path):
    document = graph_doc()
    before = copy.deepcopy(document)
    full = _write(shards, tmp_path / "full", graph_doc())
    _write(shards, tmp_path, document, max_commit_bytes=full["stored_bytes"] - 1)
    assert document == before


# --------------------------------------------------------------------------
# where the writer writes: the step's own configuration, never the prompt's
# --------------------------------------------------------------------------
#
# The indexer prompt (swarm_api.repoindex.indexer_prompt) names the repo_id and
# the destination; the tenant and the bucket are the container's own, set by
# dispatch (`TENANT_ID`, `ARTIFACT_BUCKET`) and readable by the agent's
# processes only as PID 1's environment. Every test below points the writer at
# a configuration file of its own: the machine running the tests may well be a
# worker whose PID 1 carries a real tenant.

@pytest.fixture(autouse=True)
def _no_ambient_configuration(shards, tmp_path, monkeypatch):
    monkeypatch.setattr(shards, "CONTAINER_ENVIRON", tmp_path / "no-such-environ")
    for name in ("TENANT_ID", "ARTIFACT_BUCKET"):
        monkeypatch.delenv(name, raising=False)


def _container(shards, tmp_path, monkeypatch, **values: str) -> None:
    path = tmp_path / "pid1-environ"
    path.write_bytes(b"".join(f"{k}={v}".encode() + b"\0" for k, v in values.items()))
    monkeypatch.setattr(shards, "CONTAINER_ENVIRON", path)


def _graph_file(tmp_path: Path) -> Path:
    path = tmp_path / "graph.json"
    path.write_text(json.dumps(graph_doc()))
    return path


def _destination(tenant: str = TENANT, repo: str = REPO_ID) -> str:
    return f"tenants/{tenant}/repos/{repo}/graph"


def test_the_writer_refuses_a_destination_outside_the_tenant_prefix(
    shards, tmp_path, monkeypatch, capsys
):
    _container(shards, tmp_path, monkeypatch, TENANT_ID=TENANT)
    store = tmp_path / "bucket"
    for wrong in (_destination(tenant="research"),
                  _destination(repo="gh-other-repo"),
                  f"{_destination()}/../../../research/repos/{REPO_ID}/graph",
                  f"tenants/{TENANT}/tasks/x/graph",
                  "graph"):
        code = shards.main(["write", "--graph", str(_graph_file(tmp_path)),
                            "--store", str(store), "--repo-id", REPO_ID,
                            "--destination", wrong, "--no-sweep"])
        assert code == 1, wrong
        assert "outside" in capsys.readouterr().err
    assert not store.exists() or _tree(store) == {}


def test_the_writer_takes_the_tenant_from_its_container_not_its_own_environment(
    shards, tmp_path, monkeypatch
):
    _container(shards, tmp_path, monkeypatch, TENANT_ID=TENANT)
    # An agent can set its own environment; it cannot set PID 1's.
    monkeypatch.setenv("TENANT_ID", "research")
    store = tmp_path / "bucket"
    code = shards.main(["write", "--graph", str(_graph_file(tmp_path)), "--store", str(store),
                        "--repo-id", REPO_ID, "--destination", _destination(), "--no-sweep"])
    assert code == 0
    assert all(key.startswith(_destination() + "/") for key in _tree(store))
    assert _tree(store)


def test_the_writer_refuses_a_tenant_its_configuration_does_not_hold(
    shards, tmp_path, monkeypatch, capsys
):
    _container(shards, tmp_path, monkeypatch, TENANT_ID=TENANT)
    store = tmp_path / "bucket"
    code = shards.main(["write", "--graph", str(_graph_file(tmp_path)), "--store", str(store),
                        "--tenant", "research", "--repo-id", REPO_ID, "--no-sweep"])
    assert code == 1
    assert "research" in capsys.readouterr().err
    assert not store.exists()


def test_the_writer_refuses_to_run_with_no_tenant_at_all(shards, tmp_path, capsys):
    code = shards.main(["write", "--graph", str(_graph_file(tmp_path)),
                        "--store", str(tmp_path / "bucket"), "--repo-id", REPO_ID])
    assert code == 1
    assert "TENANT_ID" in capsys.readouterr().err


def test_the_writer_resolves_the_bucket_from_its_configuration(shards, tmp_path, monkeypatch):
    _container(shards, tmp_path, monkeypatch, TENANT_ID=TENANT,
               ARTIFACT_BUCKET="swarm-artifacts-example-project")
    opened: list[str] = []
    local = tmp_path / "bucket"

    def fake_open(spec: str) -> Any:
        opened.append(spec)
        return shards.LocalStore(local)

    monkeypatch.setattr(shards, "open_store", fake_open)
    code = shards.main(["write", "--graph", str(_graph_file(tmp_path)), "--repo-id", REPO_ID,
                        "--destination", _destination(), "--no-sweep"])
    assert code == 0
    assert opened == ["gs://swarm-artifacts-example-project"]


def test_the_writer_refuses_a_bucket_its_configuration_does_not_name(
    shards, tmp_path, monkeypatch, capsys
):
    _container(shards, tmp_path, monkeypatch, TENANT_ID=TENANT,
               ARTIFACT_BUCKET="swarm-artifacts-example-project")
    code = shards.main(["write", "--graph", str(_graph_file(tmp_path)),
                        "--store", "gs://peer-bucket", "--repo-id", REPO_ID,
                        "--no-sweep"])
    assert code == 1
    assert "peer-bucket" in capsys.readouterr().err


def test_the_writer_with_no_bucket_and_no_store_says_so(shards, tmp_path, monkeypatch, capsys):
    _container(shards, tmp_path, monkeypatch, TENANT_ID=TENANT)
    code = shards.main(["write", "--graph", str(_graph_file(tmp_path)), "--repo-id", REPO_ID])
    assert code == 1
    assert "ARTIFACT_BUCKET" in capsys.readouterr().err


def test_the_sweep_takes_the_same_configuration(shards, tmp_path, monkeypatch, capsys):
    _container(shards, tmp_path, monkeypatch, TENANT_ID=TENANT)
    store = tmp_path / "bucket"
    _write(shards, store, graph_doc())
    assert shards.main(["sweep", "--store", str(store), "--repo-id", REPO_ID,
                        "--destination", _destination()]) == 0
    assert shards.main(["sweep", "--store", str(store), "--repo-id", REPO_ID,
                        "--destination", _destination(tenant="research")]) == 1
    assert "outside" in capsys.readouterr().err


# --------------------------------------------------------------------------
# the document layer's writer (docs/design/document-layer.md, lane "Writer"):
# `markdown_shards` and the `markdown` block. Every fixture row comes from the
# writer's own `markdown_rows`, which runs the merged extractor
# (repo_index_markdown.extract) over a tree, never from a hand-shaped copy.
# --------------------------------------------------------------------------

MD_TREE: dict[str, bytes] = {
    "README.md": (b"# Widgets\n\nStart at `src/alpha_module.py`, then read "
                  b"[the guide](docs/guide.md#setup).\n"),
    "docs/guide.md": (b"# Guide\n\nHow the widgets are built.\n\n## Setup\n\n"
                      b"Call `alpha_entry` from `src/alpha_module.py`.\n\n## Usage\n\n"
                      b"See [the readme](../README.md) and `beta_module.py`.\n"),
    "docs/other.md": b"# Other\n\nThe second module is `src/beta_module.py`.\n",
    "src/alpha_module.py": (b"def alpha_entry():\n    # docs/guide.md#setup explains it\n"
                            b"    return 1\n"),
    "src/beta_module.py": b"def beta_entry():\n    return 2\n",
}


def _md_symbols(tree: dict[str, bytes]) -> list[str]:
    return sorted(f"{path}#{line.split('(')[0][4:]}" for path, data in tree.items()
                  if path.endswith(".py") for line in data.decode().splitlines()
                  if line.startswith("def "))


def _md_blobs(tree: dict[str, bytes]) -> dict[str, str]:
    """A git blob id per path, as the graph's `files` rows carry it."""
    return {path: hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
            for path, data in tree.items()}


def _md_graph(commit: str, tree: dict[str, bytes]) -> dict:
    symbols = [_symbol(s.split("#")[0], s.split("#")[1]) for s in _md_symbols(tree)]
    blobs = _md_blobs(tree)
    return {
        "schema": "swarm.repo-graph/v1", "kind": "full", "commit_sha": _sha(commit),
        "branch": "main", "base_sha": None, "languages": [], "truncated": [],
        "extractor": {"name": "swarm-repo-index", "version": "3"},
        "symbols": symbols, "call_edges": [], "symbol_test_map": [],
        "files": [{"path": path, "blob": blobs[path]} for path in sorted(tree)],
    }


def _md_rows(shards: Any, tree: dict[str, bytes], base: dict | None = None,
             reads: list[str] | None = None) -> dict:
    def read(path: str) -> bytes | None:
        if reads is not None:
            reads.append(path)
        return tree.get(path)

    return shards.markdown_rows(read, sorted(tree), symbols=_md_symbols(tree),
                                blobs=_md_blobs(tree), base=base)


def _md_write(shards: Any, store: Any, commit: str, tree: dict[str, bytes],
              base_commit: str | None = None, **kwargs: Any) -> dict:
    base = None if base_commit is None else shards.base_markdown(
        store, tenant_id=TENANT, repo_id=REPO_ID, base_commit=_sha(base_commit))
    markdown = _md_rows(shards, tree, base)
    return shards.write_graph(_md_graph(commit, tree), store, tenant_id=TENANT,
                              repo_id=REPO_ID, markdown=markdown,
                              base_commit=None if base_commit is None else _sha(base_commit),
                              **kwargs)


def _md_manifest(store: Any, commit: str) -> dict:
    return json.loads(store.get(shards_manifest_key(commit)))


def shards_manifest_key(commit: str) -> str:
    return f"tenants/{TENANT}/repos/{REPO_ID}/graph/{_sha(commit)}/manifest.json"


def _md_read(shards: Any, store: Any, commit: str, layer: str, path: str | None = None
             ) -> list[dict]:
    return shards.read_markdown(store, tenant_id=TENANT, repo_id=REPO_ID,
                                commit_sha=_sha(commit), layer=layer, path=path)


def _sorted(shards: Any, layer: str, rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda row: (shards._ORDER[layer](row), shards.canonical(row)))


def test_the_extractors_rows_are_stored_and_read_back_identical(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    markdown = _md_rows(shards, MD_TREE)
    rows = markdown["rows"]
    assert rows["sections"] and rows["edges"], markdown
    shards.write_graph(_md_graph("one", MD_TREE), store, tenant_id=TENANT, repo_id=REPO_ID,
                       markdown=markdown)
    manifest = _md_manifest(store, "one")
    assert manifest["markdown"]["available"] is True
    assert manifest["markdown"]["version"] == shards.MARKDOWN_VERSION
    overview = _md_read(shards, store, "one", "overview")
    assert overview, "the overview lane's map is stored beside the layer"
    assert manifest["markdown"]["counts"] == {"sections": len(rows["sections"]),
                                              "doc_edges": len(rows["edges"]),
                                              "doc_out": len(rows["edges"]),
                                              "overview": len(overview)}
    # Sections by the doc's directory, edges by the target's and by the source's.
    assert set(manifest["markdown_shards"]["sections"]) == {".", "docs"}
    assert set(manifest["markdown_shards"]["doc_edges"]) == {
        shards.module_of(edge["to"]) for edge in rows["edges"]}
    assert set(manifest["markdown_shards"]["doc_out"]) == {
        shards.module_of(edge["from"]) for edge in rows["edges"]}
    assert _md_read(shards, store, "one", "sections") == _sorted(
        shards, "sections", rows["sections"])
    assert _sorted(shards, "doc_edges", _md_read(shards, store, "one", "doc_edges")) == \
        _sorted(shards, "doc_edges", rows["edges"])
    assert _sorted(shards, "doc_out", _md_read(shards, store, "one", "doc_out")) == \
        _sorted(shards, "doc_out", rows["edges"])
    # By path: the sections of one doc, the edges into one file, the edges out of one.
    assert _md_read(shards, store, "one", "sections", "docs/guide.md") == [
        row for row in _sorted(shards, "sections", rows["sections"])
        if row["path"] == "docs/guide.md"]
    into = _md_read(shards, store, "one", "doc_edges", "src/alpha_module.py")
    # The file itself and the symbols in it.
    assert {edge["to"] for edge in into} == {"src/alpha_module.py",
                                             "src/alpha_module.py#alpha_entry"}
    assert {edge["from"].split("#")[0] for edge in into} == {"README.md", "docs/guide.md"}
    out = _md_read(shards, store, "one", "doc_out", "src/alpha_module.py")
    assert [(edge["kind"], edge["to"]) for edge in out] == [
        ("names_section", "docs/guide.md#guide/setup")]


def test_the_layer_holds_pointers_and_leads_never_text(shards):
    rows = _md_rows(shards, MD_TREE)["rows"]
    stored = b"".join(shards.canonical(row) for row in rows["sections"])
    assert b"How the widgets are built" not in stored
    for row in rows["sections"]:
        assert "text" not in row and "summary" not in row and "body" not in row


def test_a_second_build_over_an_unchanged_tree_carries_every_shard(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    one_report = _md_write(shards, store, "one", MD_TREE)
    two_report = _md_write(shards, store, "two", MD_TREE, base_commit="one")
    assert "markdown_shards_rewritten" not in one_report  # no base, nothing to count against
    assert two_report["blobs_written"] == 0, two_report
    assert two_report["markdown_shards_rewritten"] == 0
    assert two_report["markdown_shards_carried"] == sum(
        len(keys) for keys in _md_manifest(store, "two")["markdown_shards"].values())
    assert _md_manifest(store, "two")["markdown"]["rebuilt"] == "incremental"
    assert _md_manifest(store, "two")["markdown"]["stability"] == 1.0


def test_an_incremental_run_does_not_read_a_source_file_that_did_not_change(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    _md_write(shards, store, "one", MD_TREE)
    base = shards.base_markdown(store, tenant_id=TENANT, repo_id=REPO_ID,
                                base_commit=_sha("one"))
    tree = {**MD_TREE, "docs/other.md": MD_TREE["docs/other.md"] + b"\nMore.\n"}
    reads: list[str] = []
    incremental = _md_rows(shards, tree, base, reads)
    assert incremental["meta"]["rebuilt"] == "incremental"
    assert "src/alpha_module.py" not in reads and "src/beta_module.py" not in reads
    # ... and its rows are exactly what a full run over the same tree gives.
    assert incremental["rows"] == _md_rows(shards, tree)["rows"]


def _rows_by_shard(shards: Any, store: Any, commit: str) -> dict[tuple[str, str], list[dict]]:
    manifest = _md_manifest(store, commit)
    out = {}
    for layer, keys in manifest["markdown_shards"].items():
        for key, entry in keys.items():
            data = store.get(shards.blob_key(TENANT, REPO_ID, entry["blob"].split(":", 1)[1]))
            out[(layer, key)] = shards.decode_shard(data)
    return out


def _of(row: dict, path: str) -> bool:
    return row.get("path") == path or str(row.get("from", "")).split("#")[0] == path


def test_changing_one_document_replaces_only_its_rows(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    _md_write(shards, store, "one", MD_TREE)
    tree = {**MD_TREE, "docs/other.md": b"# Other\n\nNow it names `src/alpha_module.py`.\n"}
    changed_report = _md_write(shards, store, "two", tree, base_commit="one")
    before, after = _rows_by_shard(shards, store, "one"), _rows_by_shard(shards, store, "two")
    manifest_one, manifest_two = _md_manifest(store, "one"), _md_manifest(store, "two")
    rewritten = 0
    for (layer, key), rows in after.items():
        old = before.get((layer, key), [])
        # Every row not from docs/other.md is exactly as it was.
        assert [r for r in rows if not _of(r, "docs/other.md")] == \
            [r for r in old if not _of(r, "docs/other.md")]
        touched = any(_of(r, "docs/other.md") for r in rows + old)
        same = (manifest_one["markdown_shards"].get(layer, {}).get(key) or {}).get("blob") == \
            manifest_two["markdown_shards"][layer][key]["blob"]
        assert same or touched, (layer, key)
        rewritten += not same
    assert changed_report["markdown_shards_rewritten"] == rewritten > 0
    new = [r for rows in after.values() for r in rows if _of(r, "docs/other.md")]
    assert any(r.get("to") == "src/alpha_module.py" for r in new)
    assert not any(r.get("to") == "src/beta_module.py" and _of(r, "docs/other.md")
                   for r in new)
    assert manifest_two["markdown"]["rebuilt"] == "incremental"


def test_deleting_a_document_removes_its_rows_and_re_resolves_edges_into_it(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    _md_write(shards, store, "one", MD_TREE)
    assert any(e["to"].startswith("docs/guide.md")
               for e in _md_read(shards, store, "one", "doc_edges"))
    tree = {k: v for k, v in MD_TREE.items() if k != "docs/guide.md"}
    _md_write(shards, store, "two", tree, base_commit="one")
    sections = _md_read(shards, store, "two", "sections")
    edges = _md_read(shards, store, "two", "doc_edges")
    assert not [s for s in sections if s["path"] == "docs/guide.md"]
    assert not [e for e in edges if e["to"].startswith("docs/guide.md")
                or e["from"].startswith("docs/guide.md")]
    # The README's link into it and the code that named it are re-resolved:
    # the link is now broken, never an edge to a path that is gone.
    readme = [s for s in sections if s["path"] == "README.md" and s["level"] == 1][0]
    assert readme["counts"]["broken_links"] == 1
    assert not [e for e in edges if e["from"] == "src/alpha_module.py"]
    assert _md_manifest(store, "two")["markdown"]["rebuilt"] == "incremental"
    # Exactly what a full run over the new tree gives.
    full = _md_rows(shards, tree)["rows"]
    assert sections == _sorted(shards, "sections", full["sections"])
    assert _sorted(shards, "doc_edges", edges) == _sorted(shards, "doc_edges", full["edges"])


def test_an_edge_into_a_moved_target_is_re_resolved(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    _md_write(shards, store, "one", MD_TREE)
    before = _md_read(shards, store, "one", "doc_edges", "src/beta_module.py")
    assert any(e["evidence"] == "code-basename" for e in before)
    tree = {k: v for k, v in MD_TREE.items() if k != "src/beta_module.py"}
    tree["src/lib/beta_module.py"] = MD_TREE["src/beta_module.py"]
    _md_write(shards, store, "two", tree, base_commit="one")
    assert _md_read(shards, store, "two", "doc_edges", "src/beta_module.py") == []
    moved = _md_read(shards, store, "two", "doc_edges", "src/lib/beta_module.py")
    # The basename mention follows the file; the exact old path names nothing now.
    assert [e["evidence"] for e in moved] == ["code-basename"]
    full = _md_rows(shards, tree)["rows"]
    assert _sorted(shards, "doc_edges", _md_read(shards, store, "two", "doc_edges")) == \
        _sorted(shards, "doc_edges", full["edges"])


def test_an_added_document_is_found_by_code_that_already_named_it(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    tree = {**MD_TREE, "src/beta_module.py": b"# see docs/later.md\ndef beta_entry():\n"
            b"    return 2\n"}
    _md_write(shards, store, "one", tree)
    head = {**tree, "docs/later.md": b"# Later\n\nWritten after the code.\n"}
    _md_write(shards, store, "two", head, base_commit="one")
    out = _md_read(shards, store, "two", "doc_out", "src/beta_module.py")
    assert [(e["kind"], e["to"]) for e in out] == [("names_doc", "docs/later.md")]
    full = _md_rows(shards, head)["rows"]
    assert _sorted(shards, "doc_edges", _md_read(shards, store, "two", "doc_edges")) == \
        _sorted(shards, "doc_edges", full["edges"])


@pytest.mark.parametrize("base", [None, "not-a-base"])
def test_without_a_usable_base_the_layer_is_rebuilt_in_full(shards, base):
    markdown = _md_rows(shards, MD_TREE, None if base is None else {"version": 99})
    assert markdown["meta"]["rebuilt"] == "full"
    assert markdown["meta"]["stability"] is None


def test_a_base_from_another_markdown_version_rebuilds_in_full(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    _md_write(shards, store, "one", MD_TREE)
    base = shards.base_markdown(store, tenant_id=TENANT, repo_id=REPO_ID,
                                base_commit=_sha("one"))
    assert base is not None
    markdown = _md_rows(shards, MD_TREE, {**base, "version": shards.MARKDOWN_VERSION + 1})
    assert markdown["meta"]["rebuilt"] == "full"
    assert "version" in markdown["meta"]["full_reason"]


def test_too_many_changes_rebuild_in_full(shards, tmp_path, monkeypatch):
    store = shards.LocalStore(str(tmp_path))
    _md_write(shards, store, "one", MD_TREE)
    base = shards.base_markdown(store, tenant_id=TENANT, repo_id=REPO_ID,
                                base_commit=_sha("one"))
    monkeypatch.setattr(shards, "MAX_INCREMENTAL_CHANGES", 1)
    tree = {**MD_TREE, "docs/other.md": b"# Other\n", "README.md": b"# Widgets\n"}
    assert _md_rows(shards, tree, base)["meta"]["rebuilt"] == "full"


def test_the_incremental_cap_is_the_extractors(shards):
    extract = _load("repo_index_extract", EXTRACTOR)
    assert shards.MAX_INCREMENTAL_CHANGES == extract.MAX_INCREMENTAL_CHANGES


def _context() -> dict:
    noise = hashlib.sha256(b"ctx").hexdigest()
    return {"layers": {"history": [{"path": "src/alpha_module.py", "changes": [
        {"pr": 1, "sha": noise[:40], "title": "t", "date": "2026-01-01T00:00:00Z"}]}],
        "rules": [{"path": "src/alpha_module.py", "kind": "doc", "source": "README.md",
                   "line": 3, "section": "Widgets", "evidence": "path-ref",
                   "confidence": 0.9}],
        "cannot_push": [{"pattern": ".github/workflows/**"}]},
        "meta": {"available": True, "reason": None}}


def _no_terms(markdown: dict) -> dict:
    """The rows as an extractor from before body terms and names gave them."""
    return {**markdown, "rows": {**markdown["rows"], "terms": [], "names": []}}


def _heuristic_free(markdown: dict, shards: Any) -> dict:
    rows = _no_terms(markdown)["rows"]
    return {**markdown, "rows": {**rows, "edges": [
        e for e in rows["edges"] if e["confidence"] >= shards.MARKDOWN_HEURISTIC]}}


def test_over_the_ceiling_the_markdown_groups_go_first_in_the_designs_order(shards):
    document = _md_graph("one", MD_TREE)
    # The body terms' place in the order is held by the tests after these.
    markdown = _no_terms(_md_rows(shards, MD_TREE))
    assert any(e["confidence"] < shards.MARKDOWN_HEURISTIC for e in markdown["rows"]["edges"])
    assert [name for name, _ in shards.MARKDOWN_DROP] == [
        "markdown:terms", "markdown:names", "markdown:heuristic", "markdown:edges",
        "markdown:sections"]

    def stored(md: dict | None, **kwargs: Any) -> tuple[dict, int]:
        _key, raw, blobs = shards.build(document, tenant_id=TENANT, repo_id=REPO_ID,
                                        context=_context(), markdown=md, **kwargs)
        return json.loads(raw), sum(len(b) for b in blobs.values())

    _, without_heuristic = stored(_heuristic_free(markdown, shards))
    full, _ = stored(markdown)
    # The overview is kept under every drop (document-layer.md, "Where it
    # lives"): the floor is the graph, the context and the overview's blobs.
    overview_bytes = sum(entry["bytes"]
                         for entry in full["markdown_shards"]["overview"].values())
    assert overview_bytes > 0
    _, without_markdown = stored(None)
    without_markdown += overview_bytes
    manifest, total = stored(markdown, max_commit_bytes=without_heuristic)
    assert total <= without_heuristic
    assert "markdown:heuristic" in manifest["truncated"]
    assert "markdown:edges" not in manifest["truncated"]
    assert manifest["markdown"]["counts"]["doc_edges"] == len(
        _heuristic_free(markdown, shards)["rows"]["edges"])
    # Down to the graph and context alone: every markdown group goes, in order,
    # and no context layer is dropped while a markdown group is left.
    manifest, total = stored(markdown, max_commit_bytes=without_markdown)
    assert {"markdown:heuristic", "markdown:edges", "markdown:sections"} <= \
        set(manifest["truncated"])
    assert set(manifest["markdown_shards"]) == {"overview"}
    assert manifest["markdown_shards"]["overview"] == full["markdown_shards"]["overview"]
    assert set(manifest["markdown"]["counts"]) == {"overview"}
    assert not [t for t in manifest["truncated"] if t.startswith("context:")]
    assert "history" in manifest["context_shards"]
    # Below that, the context goes next, and cannot_push never.
    manifest, _ = stored(markdown, max_commit_bytes=without_markdown - 1)
    assert "context:history" in manifest["truncated"]
    assert "cannot_push" in manifest["context_shards"]


def test_over_the_ceiling_an_empty_markdown_group_is_not_named(shards):
    # Without heuristic edges, the heuristic group is empty: dropping it cuts
    # nothing, so `truncated` must not name it; the edges group that does go
    # is named.
    document = _md_graph("one", MD_TREE)
    markdown = _heuristic_free(_md_rows(shards, MD_TREE), shards)
    assert markdown["rows"]["edges"]

    def stored(**kwargs: Any) -> tuple[dict, int]:
        _key, raw, blobs = shards.build(document, tenant_id=TENANT, repo_id=REPO_ID,
                                        context=_context(), markdown=markdown, **kwargs)
        return json.loads(raw), sum(len(b) for b in blobs.values())

    full, total = stored()
    assert "markdown:heuristic" not in full["truncated"]
    manifest, cut = stored(max_commit_bytes=total - 1)
    assert cut < total
    assert "markdown:edges" in manifest["truncated"]
    assert "markdown:edges" in manifest["markdown"]["truncated"]
    assert "markdown:heuristic" not in manifest["truncated"]
    assert "markdown:heuristic" not in manifest["markdown"]["truncated"]
    assert "markdown:sections" not in manifest["truncated"]
    assert "doc_edges" not in manifest["markdown_shards"]


# --- a directory over the shard cap is split, never cut ---------------------------

def _big_tree(documents: int = 40, parts: int = 100, extra: dict | None = None
              ) -> dict[str, bytes]:
    """MD_TREE with `documents` more docs in docs/, each of `parts` sections naming
    `src/alpha_module.py` and `alpha_entry`: docs/'s sections, and the edges into
    src/ and out of docs/, are each over the real 1 MiB shard cap."""
    tree = dict(MD_TREE)
    for number in range(documents):
        body = "".join(f"## Part {part}\n\nPart {part} of doc {number} explains "
                       f"`src/alpha_module.py` and `alpha_entry` in some detail.\n\n"
                       for part in range(parts))
        tree[f"docs/doc_{number:03d}.md"] = f"# Doc {number}\n\n{body}".encode()
    tree.update(extra or {})
    return tree


def _parts_of(manifest: dict, layer: str, key: str) -> list[str]:
    """The manifest keys of `key`'s parts, in part order, as the writer names them."""
    table = manifest["markdown_shards"][layer]
    names = [name for name in table if name == key or name.startswith(key + "#")]
    return sorted(names, key=lambda name: 1 if name == key else int(name.rsplit("#", 1)[1]))


def _document(layer: str, row: dict) -> str:
    field = {"sections": "path", "doc_edges": "to", "doc_out": "from"}[layer]
    return str(row[field]).split("#", 1)[0]


def _assert_split_by_document(shards: Any, manifest: dict, by_shard: dict, layer: str,
                              names: list[str]) -> None:
    """Each part within the cap; the parts in document path order; a document in
    more than one part only when it alone is over the cap, and then sharing
    none of them."""
    order: list[str] = []
    holders: dict[str, list[str]] = {}
    for name in names:
        assert manifest["markdown_shards"][layer][name]["raw_bytes"] <= \
            shards.MAX_MARKDOWN_SHARD_BYTES, (layer, name)
        for row in by_shard[(layer, name)]:
            document = _document(layer, row)
            if not order or order[-1] != document:
                order.append(document)
            if name not in holders.setdefault(document, []):
                holders[document].append(name)
    assert order == sorted(set(order)), (layer, "a document's rows are not contiguous")
    for document, held in holders.items():
        if len(held) == 1:
            continue
        rows = [r for name in held for r in by_shard[(layer, name)]]
        assert sum(len(shards.canonical(r)) + 1 for r in rows) > \
            shards.MAX_MARKDOWN_SHARD_BYTES, (layer, document)
        assert {_document(layer, r) for r in rows} == {document}, (layer, document)


def test_a_directory_over_the_shard_cap_is_split_and_loses_no_row(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    tree = _big_tree()
    rows = _md_rows(shards, tree)["rows"]
    _md_write(shards, store, "one", tree)
    manifest = _md_manifest(store, "one")
    # Nothing was cut: no shard cut is named, and no group either.
    assert manifest["markdown"]["truncated"] == [] and manifest["truncated"] == []
    assert manifest["markdown"]["dropped"] == {}
    assert manifest["markdown"]["counts"]["sections"] == len(rows["sections"])
    assert manifest["markdown"]["counts"]["doc_edges"] == len(rows["edges"])
    assert manifest["markdown"]["counts"]["doc_out"] == len(rows["edges"])
    by_shard = _rows_by_shard(shards, store, "one")
    for layer, key in (("sections", "docs"), ("doc_edges", "src"), ("doc_out", "docs")):
        names = _parts_of(manifest, layer, key)
        assert len(names) >= 2, (layer, names)
        assert names == [key] + [f"{key}#{n}" for n in range(2, len(names) + 1)]
        _assert_split_by_document(shards, manifest, by_shard, layer, names)
    # Every row reads back through the writer's reader: the layer, and each doc's.
    assert _md_read(shards, store, "one", "sections") == _sorted(
        shards, "sections", rows["sections"])
    for layer in ("doc_edges", "doc_out"):
        assert _sorted(shards, layer, _md_read(shards, store, "one", layer)) == \
            _sorted(shards, layer, rows["edges"])
    last = "docs/doc_039.md"
    assert last not in {r["path"] for r in by_shard[("sections", "docs")]}
    assert _md_read(shards, store, "one", "sections", last) == [
        r for r in _sorted(shards, "sections", rows["sections"]) if r["path"] == last]
    into = _md_read(shards, store, "one", "doc_edges", "src/alpha_module.py")
    assert _sorted(shards, "doc_edges", into) == _sorted(shards, "doc_edges", [
        e for e in rows["edges"] if e["to"].split("#")[0] == "src/alpha_module.py"])


def test_the_split_is_the_same_on_every_build(shards, tmp_path):
    tree = _big_tree()
    built = [shards.build(_md_graph("one", tree), tenant_id=TENANT, repo_id=REPO_ID,
                          markdown=_md_rows(shards, tree)) for _ in range(2)]
    assert built[0][1] == built[1][1]
    assert built[0][2] == built[1][2]
    assert any("#" in key for key in json.loads(built[0][1])["markdown_shards"]["sections"])


def test_one_document_over_the_cap_alone_runs_over_parts_of_its_own(shards, tmp_path):
    # docs/doc_000.md alone is over 1 MiB of sections; the docs before and
    # after it share no part with it.
    tree = _big_tree(documents=3, parts=40,
                     extra={"docs/doc_001.md": _big_tree(1, 3200)["docs/doc_000.md"]})
    store = shards.LocalStore(str(tmp_path))
    rows = _md_rows(shards, tree)["rows"]
    alone = [r for r in rows["sections"] if r["path"] == "docs/doc_001.md"]
    assert sum(len(shards.canonical(r)) + 1 for r in alone) > shards.MAX_MARKDOWN_SHARD_BYTES
    _md_write(shards, store, "one", tree)
    manifest = _md_manifest(store, "one")
    by_shard = _rows_by_shard(shards, store, "one")
    holding = [name for name in _parts_of(manifest, "sections", "docs")
               if any(r["path"] == "docs/doc_001.md" for r in by_shard[("sections", name)])]
    assert len(holding) >= 2
    for name in holding:
        assert {r["path"] for r in by_shard[("sections", name)]} == {"docs/doc_001.md"}
        assert manifest["markdown_shards"]["sections"][name]["raw_bytes"] <= \
            shards.MAX_MARKDOWN_SHARD_BYTES
    # Its rows, in stored order across its parts, are the doc's whole.
    assert [r for name in holding for r in by_shard[("sections", name)]] == \
        _sorted(shards, "sections", alone)
    assert _md_read(shards, store, "one", "sections", "docs/doc_001.md") == \
        _sorted(shards, "sections", alone)
    assert manifest["markdown"]["truncated"] == []


def test_an_incremental_build_over_split_shards_re_resolves(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    tree = _big_tree()
    _md_write(shards, store, "one", tree)
    # The first doc grows (moving every later part boundary) and stops naming
    # `alpha_entry`; another names the readme.
    grown = tree["docs/doc_000.md"].replace(b"`alpha_entry`", b"`beta_module.py`") + \
        b"".join(b"## Extra %d\n\nMore about `src/alpha_module.py`.\n\n" % n
                 for n in range(300))
    head = {**tree, "docs/doc_000.md": grown,
            "docs/doc_020.md": tree["docs/doc_020.md"] + b"\nSee [the readme](../README.md).\n"}
    report = _md_write(shards, store, "two", head, base_commit="one")
    manifest = _md_manifest(store, "two")
    assert manifest["markdown"]["rebuilt"] == "incremental"
    assert manifest["markdown"]["truncated"] == []
    assert report["markdown_shards_rewritten"] > 0
    full = _md_rows(shards, head)["rows"]
    assert _md_read(shards, store, "two", "sections") == _sorted(
        shards, "sections", full["sections"])
    for layer in ("doc_edges", "doc_out"):
        assert _sorted(shards, layer, _md_read(shards, store, "two", layer)) == \
            _sorted(shards, layer, full["edges"])
    out = _md_read(shards, store, "two", "doc_out", "docs/doc_000.md")
    assert not [e for e in out if e["to"] == "src/alpha_module.py#alpha_entry"]
    assert [e for e in out if e["to"] == "src/beta_module.py"]
    assert _md_read(shards, store, "two", "sections", "docs/doc_000.md") == [
        r for r in _sorted(shards, "sections", full["sections"])
        if r["path"] == "docs/doc_000.md"]


def test_a_reader_from_before_parts_still_reads_the_first(shards, tmp_path):
    """The rule a reader from before parts follows (the key `module_of(path)`
    alone, or every key in order): it still finds the first part under the key,
    and reading every key still reads every row."""
    store = shards.LocalStore(str(tmp_path))
    tree = _big_tree()
    rows = _md_rows(shards, tree)["rows"]
    _md_write(shards, store, "one", tree)
    manifest = _md_manifest(store, "one")
    by_shard = _rows_by_shard(shards, store, "one")
    first = by_shard[("sections", "docs")]
    assert first and all(r["path"].startswith("docs/") for r in first)
    every = [r for key in sorted(manifest["markdown_shards"]["sections"])
             for r in by_shard[("sections", key)]]
    assert _sorted(shards, "sections", every) == _sorted(shards, "sections", rows["sections"])
    # The sweep's and the checker's rules hold every part: none is unreferenced.
    referenced = shards.referenced_blobs(manifest)
    for layer in ("sections", "doc_edges", "doc_out"):
        for entry in manifest["markdown_shards"][layer].values():
            assert entry["blob"].split(":", 1)[1] in referenced


def test_a_manifest_with_no_split_key_reads_as_before(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    _md_write(shards, store, "one", MD_TREE)
    manifest = _md_manifest(store, "one")
    assert not [key for layer in manifest["markdown_shards"].values() for key in layer
                if "#" in key]
    assert shards.shard_parts(manifest["markdown_shards"]["sections"]) == {
        key: [key] for key in sorted(manifest["markdown_shards"]["sections"])}


def test_over_the_ceiling_split_shards_go_in_the_designs_order(shards):
    tree = _big_tree()
    document = _md_graph("one", tree)
    markdown = _md_rows(shards, tree)

    def stored(**kwargs: Any) -> tuple[dict, int]:
        _key, raw, blobs = shards.build(document, tenant_id=TENANT, repo_id=REPO_ID,
                                        context=_context(), markdown=markdown, **kwargs)
        return json.loads(raw), sum(len(b) for b in blobs.values())

    full, total = stored()
    assert full["truncated"] == [] and full["markdown"]["truncated"] == []
    manifest, cut = stored(max_commit_bytes=total - 1)
    assert cut < total
    # The first group that held rows goes, and is named; nothing is named a
    # shard cut, and the sections are all still there.
    held = [name for level, (name, _what) in enumerate(shards.MARKDOWN_DROP)
            if shards._markdown_group_rows(markdown["rows"], level)]
    assert held[0] in manifest["truncated"] and held[0] in manifest["markdown"]["truncated"]
    assert not [t for t in manifest["markdown"]["truncated"] if t.startswith("markdown:shard")]
    assert manifest["markdown"]["counts"]["sections"] == len(markdown["rows"]["sections"])
    assert "markdown:sections" not in manifest["truncated"]


def test_the_layer_over_its_byte_cap_drops_heuristic_edges_first(shards, monkeypatch):
    markdown = _no_terms(_md_rows(shards, MD_TREE))
    document = _md_graph("one", MD_TREE)
    _key, raw, _ = shards.build(document, tenant_id=TENANT, repo_id=REPO_ID,
                                markdown=_heuristic_free(markdown, shards))
    # The overview is bounded by its own module, not by the layer's cap.
    cap = sum(entry["raw_bytes"]
              for layer, keys in json.loads(raw)["markdown_shards"].items()
              if layer != "overview" for entry in keys.values())
    monkeypatch.setattr(shards, "MAX_MARKDOWN_BYTES", cap)
    _key, raw, _ = shards.build(document, tenant_id=TENANT, repo_id=REPO_ID, markdown=markdown)
    manifest = json.loads(raw)
    assert manifest["markdown"]["truncated"] == ["markdown:heuristic"]
    assert manifest["markdown"]["counts"]["sections"] == len(markdown["rows"]["sections"])
    monkeypatch.setattr(shards, "MAX_MARKDOWN_BYTES", 1)
    _key, raw, _ = shards.build(document, tenant_id=TENANT, repo_id=REPO_ID, markdown=markdown)
    manifest = json.loads(raw)
    assert manifest["markdown"]["truncated"] == [
        "markdown:edges", "markdown:heuristic", "markdown:sections"]
    # The overview is bounded on its own and kept: it is not in the layer cap.
    assert set(manifest["markdown_shards"]) == {"overview"}


def test_the_cli_mines_the_markdown_of_the_clone(shards, tmp_path):
    work = tmp_path / "work"
    for path, data in MD_TREE.items():
        (work / "repo" / path).parent.mkdir(parents=True, exist_ok=True)
        (work / "repo" / path).write_bytes(data)
    graph = work / "repo-graph.json"
    graph.write_text(json.dumps(_md_graph("one", MD_TREE)))
    store = tmp_path / "store"
    assert shards.main(["write", "--graph", str(graph), "--repo-id", REPO_ID, "--tenant",
                        TENANT, "--store", str(store), "--no-sweep"]) == 0
    manifest = json.loads((store / shards_manifest_key("one")).read_text())
    assert manifest["markdown"]["available"] is True, manifest["markdown"]
    assert manifest["markdown_shards"]["sections"]
    # Without a clone the graph is written as before, and the block says why.
    other = tmp_path / "other"
    other.mkdir()
    (other / "g.json").write_text(json.dumps(_md_graph("two", MD_TREE)))
    assert shards.main(["write", "--graph", str(other / "g.json"), "--repo-id", REPO_ID,
                        "--tenant", TENANT, "--store", str(store), "--no-sweep"]) == 0
    manifest = json.loads((store / shards_manifest_key("two")).read_text())
    assert manifest["markdown"]["available"] is False and manifest["markdown"]["reason"]
    assert manifest["markdown_shards"] == {}


def test_the_cli_builds_on_the_bases_markdown(shards, tmp_path):
    work = tmp_path / "work"
    store = tmp_path / "store"

    def run(commit: str, tree: dict[str, bytes], *extra: str) -> dict:
        for path, data in tree.items():
            (work / "repo" / path).parent.mkdir(parents=True, exist_ok=True)
            (work / "repo" / path).write_bytes(data)
        (work / "repo-graph.json").write_text(json.dumps(_md_graph(commit, tree)))
        assert shards.main(["write", "--graph", str(work / "repo-graph.json"), "--repo-id",
                            REPO_ID, "--tenant", TENANT, "--store", str(store),
                            "--no-sweep", *extra]) == 0
        return json.loads((store / shards_manifest_key(commit)).read_text())

    run("one", MD_TREE)
    carried = run("two", MD_TREE, "--base-commit", _sha("one"))
    assert carried["markdown"]["rebuilt"] == "incremental"
    assert carried["markdown_shards"] == run("one", MD_TREE)["markdown_shards"]


# --------------------------------------------------------------------------
# the overview (docs/design/document-layer.md, "The overview", lane
# "Overview"): `repo_index_overview.render`, called once by `build`, stored
# as the `overview` layer of `markdown_shards`, a map under `*` and a page per
# community under its id.
# --------------------------------------------------------------------------

OVERVIEW = TOOL_DIR / "repo_index_overview.py"


def _md_graph_with_communities(commit: str, tree: dict[str, bytes]) -> dict:
    graph = _md_graph(commit, tree)
    graph["communities"] = [{"id": "c0001", "label": "src",
                             "files": ["src/alpha_module.py", "src/beta_module.py"],
                             "size": 2, "symbols": 2, "cohesion": 1.0}]
    return graph


def test_build_calls_the_overview_once_and_stores_its_rows_by_page(shards, monkeypatch):
    overview = _load("repo_index_overview", OVERVIEW)
    calls: list[dict] = []

    def render(**kwargs: Any) -> dict:
        calls.append(kwargs)
        return overview.render(**kwargs)

    monkeypatch.setattr(shards, "_overview_module", lambda: type(
        "Overview", (), {"render": staticmethod(render)}))
    document = _md_graph_with_communities("one", MD_TREE)
    markdown = _md_rows(shards, MD_TREE)
    _key, raw, blobs = shards.build(document, tenant_id=TENANT, repo_id=REPO_ID,
                                    context=_context(), markdown=markdown)
    assert len(calls) == 1
    # It reads rows only: the graph, the context layers, the document's
    # sections and the markdown rows; the repository is named by its id.
    assert set(calls[0]) == {"repo", "graph", "index", "context", "markdown"}
    assert calls[0]["repo"] == REPO_ID
    assert calls[0]["markdown"] == markdown["rows"]
    expected = overview.render(**calls[0])
    manifest = json.loads(raw)
    table = manifest["markdown_shards"]["overview"]
    assert set(table) == {"*", "c0001"}
    stored = []
    for key, entry in table.items():
        rows = shards.decode_shard(blobs[entry["blob"].split(":", 1)[1]])
        assert {row["page"] for row in rows} == {key}
        assert [row["line"] for row in rows] == list(range(1, len(rows) + 1))
        stored.extend(rows)
    assert _sorted(shards, "overview", stored) == _sorted(shards, "overview", expected["rows"])
    assert manifest["markdown"]["counts"]["overview"] == len(expected["rows"])


def test_the_overview_reads_back_through_read_markdown(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    shards.write_graph(_md_graph_with_communities("one", MD_TREE), store, tenant_id=TENANT,
                       repo_id=REPO_ID, markdown=_md_rows(shards, MD_TREE))
    rows = _md_read(shards, store, "one", "overview")
    pages = {row["page"] for row in rows}
    assert pages == {"*", "c0001"}
    first = [row["text"] for row in _sorted(shards, "overview", rows) if row["page"] == "*"]
    assert first[0].startswith(f"# Overview of `{REPO_ID}`: ")


def test_the_overview_has_its_order(shards):
    order = shards._ORDER["overview"]
    rows = [{"page": "c0002", "line": 1, "text": "b"}, {"page": "*", "line": 10, "text": "a"},
            {"page": "*", "line": 2, "text": "c"}]
    assert sorted(rows, key=order) == [rows[2], rows[1], rows[0]]


def test_an_unchanged_tree_carries_the_overviews_blobs(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    for commit, base in (("one", None), ("two", "one")):
        markdown = _md_rows(shards, MD_TREE, None if base is None else shards.base_markdown(
            store, tenant_id=TENANT, repo_id=REPO_ID, base_commit=_sha(base)))
        report = shards.write_graph(_md_graph_with_communities(commit, MD_TREE), store,
                                    tenant_id=TENANT, repo_id=REPO_ID, markdown=markdown,
                                    base_commit=None if base is None else _sha(base))
    assert report["blobs_written"] == 0, report
    assert report["markdown_shards_rewritten"] == 0
    one, two = _md_manifest(store, "one"), _md_manifest(store, "two")
    assert set(two["markdown_shards"]["overview"]) == {"*", "c0001"}
    assert two["markdown_shards"]["overview"] == one["markdown_shards"]["overview"]


def test_a_changed_community_rewrites_its_page_and_the_map_only(shards, tmp_path):
    store = shards.LocalStore(str(tmp_path))
    graph = _md_graph_with_communities("one", MD_TREE)
    graph["communities"].append({"id": "c0002", "label": "docs", "files": ["docs/guide.md"],
                                 "size": 1, "symbols": 0, "cohesion": 0.0})
    markdown = _md_rows(shards, MD_TREE)
    shards.write_graph(graph, store, tenant_id=TENANT, repo_id=REPO_ID, markdown=markdown)
    changed = copy.deepcopy(graph)
    changed["commit_sha"] = _sha("two")
    changed["communities"][1]["files"].append("docs/other.md")
    changed["communities"][1]["size"] = 2
    shards.write_graph(changed, store, tenant_id=TENANT, repo_id=REPO_ID, markdown=markdown)
    one = _md_manifest(store, "one")["markdown_shards"]["overview"]
    two = _md_manifest(store, "two")["markdown_shards"]["overview"]
    assert one["c0001"] == two["c0001"]
    assert one["c0002"] != two["c0002"] and one["*"] != two["*"]


def test_without_the_markdown_layer_no_overview_is_stored(shards):
    _key, raw, _ = shards.build(_md_graph_with_communities("one", MD_TREE), tenant_id=TENANT,
                                repo_id=REPO_ID, context=_context(), markdown=None)
    manifest = json.loads(raw)
    assert manifest["markdown"]["available"] is False
    assert manifest["markdown_shards"] == {}


def test_an_overview_that_cannot_be_rendered_leaves_the_graph_written(shards, monkeypatch):
    def missing() -> Any:
        raise OSError("repo_index_overview.py is not installed beside the writer")

    monkeypatch.setattr(shards, "_overview_module", missing)
    markdown = _md_rows(shards, MD_TREE)
    _key, raw, _ = shards.build(_md_graph_with_communities("one", MD_TREE), tenant_id=TENANT,
                                repo_id=REPO_ID, markdown=markdown)
    manifest = json.loads(raw)
    assert "overview" not in manifest["markdown_shards"]
    assert manifest["markdown_shards"]["sections"]
    assert "markdown:overview" in manifest["markdown"]["truncated"]
    assert "overview" not in manifest["markdown"]["counts"]


def test_the_overviews_own_cuts_are_named_in_the_block(shards, monkeypatch):
    overview = _load("repo_index_overview", OVERVIEW)
    monkeypatch.setattr(overview, "MAX_PAGES", 0)
    monkeypatch.setattr(shards, "_overview_module", lambda: overview)
    _key, raw, _ = shards.build(_md_graph_with_communities("one", MD_TREE), tenant_id=TENANT,
                                repo_id=REPO_ID, markdown=_md_rows(shards, MD_TREE))
    manifest = json.loads(raw)
    assert set(manifest["markdown_shards"]["overview"]) == {"*"}
    assert "markdown:overview:pages" in manifest["markdown"]["truncated"]
    assert manifest["markdown"]["dropped"]["markdown:overview:pages"] == 1


def test_the_image_ships_the_overview_beside_the_writer():
    text = DOCKERFILE.read_text()
    assert "images/agent-runtime-indexer/repo-index/repo_index_overview.py /opt/repo-index/" \
        in text
    assert "chmod 0644" in text and "/opt/repo-index/repo_index_overview.py" in text
    copy_line = next(line for line in text.splitlines()
                     if line.startswith("COPY ") and "repo_graph_shards.py" in line)
    assert "repo-index/repo_index_overview.py" in copy_line
    chmod_line = next(line for line in text.splitlines()
                      if "chmod 0644 /opt/repo-index/repo_graph_shards.py" in line)
    assert "/opt/repo-index/repo_index_overview.py" in chmod_line


def test_the_self_test_renders_the_overview(shards, capsys, monkeypatch):
    calls: list[int] = []
    real = shards._overview_module

    def counted() -> Any:
        calls.append(1)
        return real()

    monkeypatch.setattr(shards, "_overview_module", counted)
    assert shards.main(["--self-test"]) == 0
    assert calls


# --- the sections' body terms (added 2026-12-08) -----------------------------------

def _built(shards: Any, markdown: dict, **kwargs: Any) -> tuple[dict, dict[str, bytes]]:
    _key, raw, blobs = shards.build(_md_graph("one", MD_TREE), tenant_id=TENANT,
                                    repo_id=REPO_ID, context=_context(), markdown=markdown,
                                    **kwargs)
    return json.loads(raw), dict(blobs)


def _terms_rows(shards: Any, manifest: dict, blobs: dict[str, bytes]) -> list[dict]:
    table = manifest[shards.TERMS_KEY].get(shards.TERMS_LAYER) or {}
    return [row for entry in table.values()
            for row in shards.decode_shard(blobs[entry["blob"].split(":", 1)[1]])]


def test_body_terms_are_stored_under_their_own_key_beside_the_markdown_layers(shards):
    markdown = _md_rows(shards, MD_TREE)
    terms = markdown["rows"]["terms"]
    assert terms and all(set(row) == {"id", "terms"} for row in terms)
    manifest, blobs = _built(shards, markdown)
    assert _canon(_terms_rows(shards, manifest, blobs)) == _canon(terms)
    assert manifest["markdown_terms"]["rows"] == len(terms)
    # NOT under markdown_shards: a checker from before the terms, which refuses
    # any layer it does not know there, still accepts the manifest.
    assert set(manifest["markdown_shards"]) <= {"sections", "doc_edges", "doc_out", "overview"}
    shards._markdown_shards(manifest)
    # The sweep names their blobs, so it never deletes them under a live manifest.
    named = {entry["blob"].split(":", 1)[1]
             for entry in manifest[shards.TERMS_KEY][shards.TERMS_LAYER].values()}
    assert named and named <= shards.referenced_blobs(manifest)
    bad = {**manifest, shards.TERMS_KEY: {"other": {}}}
    with pytest.raises(ValueError):
        shards.referenced_blobs(bad)


def _canon(rows: list[dict]) -> list[str]:
    return sorted(json.dumps(row, sort_keys=True) for row in rows)


def test_over_the_ceiling_body_terms_go_before_any_edge_or_section(shards):
    markdown = _md_rows(shards, MD_TREE)
    full, blobs = _built(shards, markdown)
    total = sum(len(b) for b in blobs.values())
    manifest, cut = _built(shards, markdown, max_commit_bytes=total - 1)
    assert sum(len(b) for b in cut.values()) < total
    assert "markdown:terms" in manifest["truncated"]
    assert "markdown:terms" in manifest["markdown"]["truncated"]
    for later in ("markdown:heuristic", "markdown:edges", "markdown:sections"):
        assert later not in manifest["truncated"], later
    assert manifest[shards.TERMS_KEY] == {} and manifest["markdown_terms"]["rows"] == 0
    assert manifest["markdown_shards"] == full["markdown_shards"]


def test_the_layer_over_its_byte_cap_drops_body_terms_first(shards, monkeypatch):
    markdown = _md_rows(shards, MD_TREE)
    full, _blobs = _built(shards, markdown)
    raw = sum(entry["raw_bytes"] for table in (full["markdown_shards"], full[shards.TERMS_KEY])
              for layer, keys in table.items() if layer != "overview"
              for entry in keys.values())
    monkeypatch.setattr(shards, "MAX_MARKDOWN_BYTES", raw - 1)
    manifest, _ = _built(shards, markdown)
    assert manifest["markdown"]["truncated"] == ["markdown:terms"]
    assert manifest[shards.TERMS_KEY] == {}
    assert manifest["markdown_shards"] == full["markdown_shards"]


def test_body_terms_split_into_parts_under_the_shard_cap_and_lose_no_row(shards, monkeypatch):
    markdown = _md_rows(shards, MD_TREE)
    monkeypatch.setattr(shards, "MAX_MARKDOWN_SHARD_BYTES", 80)
    manifest, blobs = _built(shards, markdown)
    keys = set(manifest[shards.TERMS_KEY][shards.TERMS_LAYER])
    assert any("#" in key for key in keys), keys
    assert _canon(_terms_rows(shards, manifest, blobs)) == _canon(markdown["rows"]["terms"])


def test_an_extractor_answer_without_terms_stores_no_terms_layer(shards):
    manifest, _blobs = _built(shards, _no_terms(_md_rows(shards, MD_TREE)))
    assert shards.TERMS_KEY not in manifest and "markdown_terms" not in manifest
    assert "markdown:terms" not in manifest["truncated"]
    assert manifest["markdown"]["available"] is True


# --- the names that are no symbol (added 2026-12-27) --------------------------------

NAMES_TREE = {**MD_TREE, "docs/slots.md": (b"# Slots\n\n## Gate\n\nSee `GATE_SLOTS`.\n\n"
                                           b"## Origins\n\n`MAX_ORIGINS`, `GATE_SLOTS`.\n"),
              "guide/more.md": b"# More\n\n`GATE_SLOTS` again.\n"}


def _names_rows(shards: Any, manifest: dict, blobs: dict[str, bytes]) -> list[dict]:
    table = manifest[shards.NAMES_KEY].get(shards.NAMES_LAYER) or {}
    return [row for entry in table.values()
            for row in shards.decode_shard(blobs[entry["blob"].split(":", 1)[1]])]


def test_the_names_index_is_stored_under_its_own_key_beside_the_body_terms(shards):
    markdown = _md_rows(shards, NAMES_TREE)
    names = markdown["rows"]["names"]
    assert {"name": "GATE_SLOTS", "section": "docs/slots.md#slots/gate"} in names
    manifest, blobs = _built(shards, markdown)
    assert _canon(_names_rows(shards, manifest, blobs)) == _canon(names)
    markdown_module = shards._markdown_module()
    assert manifest["markdown_names"] == {
        "layer": shards.NAMES_LAYER, "rows": len(names),
        "max_sections": markdown_module.MAX_NAME_SECTIONS,
        "max_chars": markdown_module.MAX_NAME_CHARS, "max_rows": markdown_module.MAX_NAME_ROWS}
    # No older key names it, so an older checker still accepts the manifest.
    assert set(manifest["markdown_shards"]) <= {"sections", "doc_edges", "doc_out", "overview"}
    assert set(manifest[shards.TERMS_KEY]) == {shards.TERMS_LAYER}
    # Keyed by the section's directory, and never deleted under a live manifest.
    entries = manifest[shards.NAMES_KEY][shards.NAMES_LAYER]
    assert {"docs", "guide"} <= set(entries)
    assert {e["blob"].split(":", 1)[1] for e in entries.values()} \
        <= shards.referenced_blobs(manifest)
    with pytest.raises(ValueError):
        shards.referenced_blobs({**manifest, shards.NAMES_KEY: {"other": {}}})


def test_over_a_cap_the_names_index_goes_after_the_terms_and_before_any_edge(shards, monkeypatch):
    markdown = _md_rows(shards, NAMES_TREE)
    full, _blobs = _built(shards, markdown)
    raw = sum(entry["raw_bytes"] for table in (full["markdown_shards"], full[shards.NAMES_KEY])
              for layer, keys in table.items() if layer != "overview"
              for entry in keys.values())
    monkeypatch.setattr(shards, "MAX_MARKDOWN_BYTES", raw)
    manifest, _ = _built(shards, markdown)
    assert manifest["markdown"]["truncated"] == ["markdown:terms"]
    assert manifest[shards.NAMES_KEY] == full[shards.NAMES_KEY]
    monkeypatch.setattr(shards, "MAX_MARKDOWN_BYTES", raw - 1)
    manifest, _ = _built(shards, markdown)
    assert manifest["markdown"]["truncated"] == ["markdown:names", "markdown:terms"]
    assert manifest[shards.NAMES_KEY] == {} and manifest["markdown_names"]["rows"] == 0
    assert manifest["markdown_shards"] == full["markdown_shards"]


def test_the_names_index_splits_into_parts_and_loses_no_row(shards, monkeypatch):
    markdown = _md_rows(shards, NAMES_TREE)
    monkeypatch.setattr(shards, "MAX_MARKDOWN_SHARD_BYTES", 80)
    manifest, blobs = _built(shards, markdown)
    assert any("#" in key for key in manifest[shards.NAMES_KEY][shards.NAMES_LAYER])
    assert _canon(_names_rows(shards, manifest, blobs)) == _canon(markdown["rows"]["names"])


def test_an_extractor_answer_without_names_stores_no_names_layer(shards):
    manifest, _blobs = _built(shards, _no_terms(_md_rows(shards, NAMES_TREE)))
    assert shards.NAMES_KEY not in manifest and "markdown_names" not in manifest
    assert manifest["markdown"]["available"] is True


def test_rows_the_names_caps_cut_are_counted_and_the_base_is_still_built_on(shards, monkeypatch):
    monkeypatch.setattr(shards._markdown_module(), "MAX_NAME_SECTIONS", 1)
    manifest, _blobs = _built(shards, _md_rows(shards, NAMES_TREE))
    assert manifest["markdown"]["dropped"] == {"markdown:names:sections": 2}
    assert manifest["markdown"]["truncated"] == []
