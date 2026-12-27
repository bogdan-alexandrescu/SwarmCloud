#!/usr/bin/env python3
"""The graph shard writer and the blob sweep (docs/repo-index.md §2.5, lane RI9).

RI3's extractor (`swarm-repo-index --graph-out <file>`) writes the whole graph
as one `swarm.repo-graph/v1` document. A 2,000-file repository's graph is
tens of megabytes, which no reader should download to answer "who calls X".
This tool stores it the way §2.5 lays out, under the tenant's own prefix:

    tenants/<tenant>/repos/<repo_id>/graph/<commit_sha>/manifest.json
    tenants/<tenant>/repos/<repo_id>/graph/blobs/<sha256>.jsonl.gz

WHAT A SHARD IS. One module (a directory holding code, as RI3's `modules`
counts them; `.` for the root) of one layer, as JSON lines:

  symbols   the module's symbols
  callers   every edge whose CALLEE is in the module -- "who calls X" reads
            X's module's shard alone
  callees   every edge whose CALLER is in the module
  tests     `symbol_test_map` rows for the module's symbols
  files     the module's files, with status and reason (a file that was not
            parsed is listed with why, never silently dropped)

FORMAT 3 (lane KG2, extractor version 3). The manifest also carries
`format_version: 3` and `index_shards`, five more layers kept OUT of
`shards` so a reader that knows only the five above still reads the
manifest (swarm-api refuses unknown layers under `shards`):

  communities        the module communities, one shard keyed `*`
  terms              the BM25 postings over symbols, by term bucket
  signatures         each callable's signature fingerprint, by module
  signature_changes  fingerprints that moved since an incremental run's base
  flows              bounded call flows from each entry point, by module

`term_stats` (documents, average length, k1, b, tokenizer) sits beside them.
A manifest without `format_version` is format 2 and is read with those lists
empty; `tokenize` and `bm25_search` below are the one implementation the
extractor indexes with and readers query with.

CONTEXT LAYERS (lane CTXQ-H, docs/design/context-quality.md §4.2). The
manifest also carries `context_shards`, the history and rules layers
`repo_index_history.py` mines from the index run's own clone, and `context`,
what that clone covered and why a layer is missing:

  history       per file, the merged PRs that touched it    by file directory
  co_change     a file and the tests or guards that change with it
  test_fixes    per test, the earlier commits that fixed it  by test directory
  rules         the docs, house rules and guards policing a path: by the
                file's directory, or by the directory a directory rule
                names, so a reader of a path reads its directory and every
                ancestor (`context_keys`, `rule_reaches`)
  cannot_push   `.github/workflows/**` and frozen paths, one shard keyed `*`
  test_runners  per JS/TS test file, the command that runs it

A THIRD key, not `index_shards`, for the reason format 3 did not touch
`shards`: swarm-api's `territory._index_table` refuses a manifest whose
`index_shards` names a layer it does not know, so a context layer there
would make every new graph unreadable to the impact, territory and plan
routes. Every reader ignores a top-level key it does not know, so the format
stays 3. The writer finds the clone at `--repo`, by default `repo/` beside
the `--graph` file: the worker writes `work/repo-graph.json` beside its
clone `work/repo` (agent_worker.indexrun GRAPH_FILE, workspace.REPO_DIR_NAME).
Without a clone, or when mining fails, the graph is written exactly as
before, with `context.available` false and the reason: a context layer is
never worth a graph.

THE DOCUMENT LAYER (lane GS-INDEXDOC, docs/design/graph-service.md §2.3,
owner decision Q7). The manifest also carries `document_shards`, one layer
named `document` holding the repo-index document (`--index`,
`swarm.repo-index/v1`, docs/repo-index.md §2.1) one shard per section --
modules, entry_points, routes, test_layout, test_map, territory, commands,
hot_spots and notes -- and `document`, which says whether it is there, why
not, each section's count and the index's own `truncated`. The shared graph
service may read only `graph/**` (§3.4), so the document has to be inside the
graph the ticket's manifest digest pins rather than at `index/<sha>/`.

A FOURTH key, NOT `index_shards`, as the design names it: swarm-api's
`territory._index_table` refuses an `index_shards` layer it does not know,
exactly as for the context layers above, so a `document` layer there would
turn every new graph away from the territory, impact and search routes.

A section's rows keep the document's own order (the biggest module and the
hottest file first, as the extractor wrote them), so a reader paging the
layer reads them as the planner's rendering does. The index's `graph` block
is not stored: the writer records this manifest's digest in it AFTER the
write, and a manifest cannot name its own digest. Without `--index`, or with
a document for another commit, of another schema, malformed, or over §2.2's
512 KiB budget, the graph is written exactly as before with
`document.available` false and the reason: the document is never worth a
graph.

CONTENT-ADDRESSED. A blob is named by the sha256 of its stored bytes, so a
reader checks a blob BEFORE it decompresses it, and an unchanged shard of the
next commit is the same blob: an incremental commit writes the shards whose
content changed and a new manifest naming the rest. Rows are sorted and every
line is canonical JSON, and gzip runs with mtime 0, so the same graph gives
the same bytes on every run -- the manifest's digest is what promotion records
(`repoindex.py`), and a rerun that came out different would read as a
rewritten graph.

gzip, NOT zstd. §2.5 names `.jsonl.zst`; Python 3.11 has no zstd in its
standard library, and adding `zstandard` means a new hash-pinned wheel here,
in the worker test environment and in swarm-api, which reads the shards.
The manifest names its `compression`, so a later zstd writer is a new value,
not a format break. Measured on this repository (lane RI9): gzip -9 holds
the graph to about a seventh of its JSON-lines size.

THE DOCUMENT LAYER (docs/design/document-layer.md, lane "Writer"). The
manifest also carries `markdown_shards` and `markdown`: the Markdown sections
and the edges that join them to files, symbols and each other, as
`repo_index_markdown.extract` (beside this file) reads them from the clone, with
no language model. `sections` by the doc's directory, `doc_edges` by the
target's, `doc_out` by the source's (`MARKDOWN_LAYERS`); `markdown` says
whether it is there, why not, its version, its counts, every cut, whether it
was rebuilt in full or on the base, and `stability`, the share of the base's
section ids that survived. A FIFTH key, not `document_shards`, whose checker
refuses any layer but `document`: an older image would refuse every new
manifest in `referenced_blobs`, and its sweep would stop. Rows are pointers
and the author's own lead of at most 200 characters, never a copy of the text
and never a summary (owner, 2026-12-06). One shard is held to 1 MiB raw by
SPLITTING it, never by dropping rows: an oversize key is stored as the parts
`<key>`, `<key>#2`, ... in document path order (`_split_shard`), which every
reader that knows parts reads as the key's one shard (`shard_parts`), and a
reader from before them still reads the first. The layer is held to 32 MiB
(heuristic edges, then all edges, then sections go); every cut is named in
`markdown.truncated`. Without a clone, or when the pass fails, the
graph is written exactly as before, with `markdown.available` false and why.

THE BODY TERMS (added 2026-12-08, after the document layer's third
measurement). Each section's few distinctive body terms
(`repo_index_markdown._body_terms`: single tokens, never text) are stored as
the `section_terms` layer, one `{id, terms}` row per section, keyed and split
into parts as `sections` is, under a sixth manifest key, `markdown_terms_shards`
(`TERMS_KEY` says why not `markdown_shards`), with a `markdown_terms` block
beside it. They only order doc-search's rows. Over a cap they go first
(`markdown:terms`), before any edge or section.

THE NAMES INDEX (added 2026-12-27). The names a section's inline code holds
that are no indexed symbol (`repo_index_markdown`, "Names that are not
symbols"), stored as the `section_names` layer: one `{name, section}` row per
name and section, keyed and split by the section's document, under a seventh
manifest key, `markdown_names_shards`, for the reason `TERMS_KEY` gives, with a
`markdown_names` block beside it. No node and no edge: docs-for falls back to it
and labels its hits text matches. Over a cap it goes right after the body terms
(`markdown:names`).

THE OVERVIEW (the same design, lane "Overview"). With the layer there, `build`
calls `repo_index_overview.render` (beside this file) once, on the rows it
already holds: the graph, the context layers, the repo-index document's
sections and the markdown rows. No model, no network, no file. Its rows are
stored as the `overview` layer of `markdown_shards`: the map under `*`, each
community's page under the community id (`OVERVIEW_KEY`, which the checker
holds every key to). The overview is bounded by its own module (1,500 tokens a
page, MAX_PAGES pages) and is kept under every drop below: it is a few hundred
kilobytes and the cheapest thing in the graph to read. A tree it has nothing to
say about stores no `overview` key; a render that fails stores none, names
`markdown:overview` in `markdown.truncated`, and writes the graph as before.

THE 256 MiB CEILING (§2.5). Over it, the document layer goes first, the newest
and least measured: its body terms (`markdown:terms`), its names index
(`markdown:names`), its heuristic edges (`markdown:heuristic`, under 0.8),
then every edge (`markdown:edges`), then its sections (`markdown:sections`).
Then the context layers (they are advisory, and rebuilt from the clone on
every run): history, co-change, test fixes and test runners
(`context:history` in `truncated`), then rules (`context:rules`);
`cannot_push` stays. Still over, symbol edges below confidence 0.4 are
dropped first (`call_edges:below_0.4` in `truncated`); still over, every
symbol edge goes and the module-level `import` edges stay
(`call_edges:symbol`); still over, nothing is written and the run says why.

ORDER OF WRITES, AND A RE-RUN (lane IX1, 2026-10-06). Blobs first, the
manifest last, so a manifest never names a blob that is not there yet. A
blob's name is the sha256 of its bytes, so a blob already at its path is
WRITTEN when its content is ours -- checked against the listing's MD5, or by
reading it back when the listing has none -- and a run interrupted after any
number of blobs completes when it is run again. A path holding DIFFERENT
bytes is a hard error (`ConflictError`): nothing overwrites it, and no
manifest is written over it. Measured on task_209ba9e0c9c948e284e9: a
write killed after 150 blobs, and the retry failed with a 412 on its first
blob, because `GcsStore.list` kept the `#<generation>` a versioned bucket
appends to every listed url, so no listed key ever matched a blob key, every
blob read as absent and was put again with `--no-clobber`. The listing now
names each object by its name, without the generation.

IN BATCHES. One `gcloud storage cp --no-clobber` of many files per batch
(`GcsStore.put_many`), which gcloud uploads in parallel, and only the blobs
not already there. The serial writer it replaced started one process per
blob at ~3.9 s each: a full graph of ~370 blobs took ~24 minutes, more than
the 30-minute index run has once the extractor's ~6 minutes are spent.
After the upload every blob is checked again, so a blob that appeared
between the listing and the upload (a 412 in the batch) is accepted when it
holds our bytes and refused when it does not.

READING ONE BACK (lane IX2). `read --commit <sha> --manifest-digest <d>`
rebuilds a stored commit's graph document from its manifest -- symbols,
the edges by caller module, the test map and the files -- for an incremental
run's base (§3.4). The manifest is checked against the digest promotion
recorded and every blob against its name before it is decompressed, so a
rewritten graph is refused, never built on. `write --base-commit <sha>`
counts the shards whose blob the base manifest already names
(`shards_carried`): the unchanged modules, which it does not upload again.

THE SWEEP. `sweep` lists every manifest of one registration and every blob,
and deletes a blob only when (a) no manifest names it -- a promoted manifest
is one of them, so a blob any promoted manifest references is never removed
-- and (b) it is older than a day, because a writer between its blobs and its
manifest has unreferenced blobs that are about to be referenced (an index
run's longest timeout, §3.5, is two hours). If ANY manifest cannot be read
or parsed, the sweep deletes nothing: a manifest it cannot read is a set of
references it cannot see. Run as the tenant's own worker account, which may
delete under `tenants/<tenant>/` and nowhere else (invariant 9); swarm-api
reads the bucket and cannot delete, by design (`objects.py`).

RETENTION (lane IX3, owner decision 2026-10-06). The bucket's lifecycle no
longer touches `tenants/<t>/repos/` (terraform/modules/storage), so this
sweep is the only thing that deletes there. Given `--keep-commit` for every
commit whose index version swarm-api still holds (the last 20, §2.3; the
worker reads them and adds them to its `write`), it first deletes the
manifest `graph/<sha>/manifest.json` and the index copy
`index/<sha>/repo-index.json` of every other commit older than a day, then
sweeps the blobs no remaining manifest names. At most `MAX_SWEEP_DELETES`
objects go per sweep, in batched `gcloud storage rm` calls; whatever is past
the bound waits for the next run. Without `--keep-commit` it retires nothing.

OUT OF THE WRITE (lane INDEX-RETENTION, part of archived issue 1693). Measured 2026-10-20
on a peer application: the write's own sweep timed out in 19 of 19 runs, reading 163
manifests one at a time after a write of 86-97 s. The worker now runs `write
--no-sweep` and then `sweep` as a phase of its own, with the commits swarm-api
named in the signed prompt. The kept manifests are read `SWEEP_READ_PROCESSES`
at a time, and the report says what was deleted and what is held, in copies
(manifests) and bytes, so the repository page can say it. Every key it deletes
is checked to be under `tenants/<tenant>/repos/<repo_id>/`, whatever a
listing answers (invariant 9).

WHERE IT WRITES (lane RI9b; run by the worker since lane IX1). The worker
runs `swarm-repo-graph write --graph <file> --repo-id <r> --destination
tenants/<t>/repos/<r>/graph --tenant <t> --store gs://<bucket> --index
<repo-index.json>` after the agent (agent_worker/indexrun.py), no longer the
agent through its shell. The tenant and the bucket are the step's own
configuration (`TENANT_ID`, `ARTIFACT_BUCKET`, set by dispatch), read by
`resolve_target`. A destination, `--tenant` or `gs://` store that
configuration contradicts is refused before anything is read or written
(invariant 9).

Standard library only: it runs with the image's python3.11, outside the
extractor's tree-sitter environment, and on GCS through the image's `gcloud`
with the account the step already has. No credential passes through it.
"""

from __future__ import annotations

import argparse
import base64
import functools
import gzip
import hashlib
import importlib.util
import json
import math
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from collections.abc import Mapping
from typing import Any, Callable, Iterable, Iterator, Protocol

GRAPH_SCHEMA = "swarm.repo-graph/v1"
MANIFEST_SCHEMA = "swarm.repo-graph-manifest/v1"
COMPRESSION = "gzip"
BLOB_SUFFIX = ".jsonl.gz"
TOOL_NAME = "swarm-repo-graph"
# "2" (lane KG2): the manifest carries `format_version` and `index_shards`.
TOOL_VERSION = "2"
#: The shard format (lane KG2, docs/design/knowledge-graph.md §6). Format 2 is
#: what extractor version 2's graph was stored as: the five `LAYERS` under
#: `shards`, and no `format_version` key. Format 3 adds `INDEX_LAYERS` under
#: a SEPARATE key, `index_shards`, and leaves `shards` exactly as format 2 had
#: it, because swarm-api's reader (`swarm_api/repograph.py::parse_manifest`)
#: refuses a manifest whose `shards` names any layer outside its own five: a
#: new layer there would make every graph unreadable to the explorer and the
#: impact route until swarm-api moved too. Readers here take either format;
#: a format-2 manifest simply has no index layers.
FORMAT_VERSION = 3

#: §2.5's hard ceiling per commit, on the stored bytes of every blob a
#: manifest names (reused blobs included: it bounds what one commit's reader
#: may have to fetch, not what this run uploaded).
MAX_COMMIT_BYTES = 256 * 1024 * 1024
#: §2.5: over the ceiling, symbol edges below this confidence go first.
CEILING_MIN_CONFIDENCE = 0.4
#: The sweep keeps an unreferenced blob younger than this: a writer may be
#: between its blobs and its manifest. Far above §3.5's longest timeout (2 h).
SWEEP_GRACE = timedelta(days=1)
#: Objects one sweep may delete, manifests, index copies and blobs together.
#: A version retired by the 20-version rule (§2.3) is one manifest, one index
#: copy and the few blobs no other manifest shares, so one run's sweep keeps
#: up with one promotion many times over; a backlog is worked off over the
#: next runs instead of by one sweep that outlives the graph write's budget.
MAX_SWEEP_DELETES = 2000
#: The name of the index copy under `index/<commit_sha>/` (§2).
INDEX_NAME = "repo-index.json"

#: The layers a manifest names, in the order they are written.
LAYERS = ("symbols", "callers", "callees", "tests", "files")
#: Format 3's layers (`index_shards`), and the graph list each one holds:
#:
#:   communities        the module communities, one shard keyed `WHOLE`: a
#:                      reader wants the whole partition or one community, and
#:                      the table is a few hundred rows
#:   terms              the BM25 term index over application symbols (a test is
#:                      found through the test map, not by search), sharded by
#:                      `term_bucket(term)`, so a
#:                      query reads the buckets of its own terms and nothing else
#:   signatures         each callable's signature and fingerprint, by module
#:   signature_changes  on an incremental run, the callables whose fingerprint
#:                      differs from the base's, by module
#:   flows              the bounded call flow from each entry point, by the
#:                      entry's module
INDEX_LAYERS = {"communities": "communities", "terms": "terms", "signatures": "signatures",
                "signature_changes": "signature_changes", "flows": "flows"}
#: The key of a layer stored as one shard. Not a directory `module_of` can
#: produce: a module is a path or `.`.
WHOLE = "*"
#: The context layers (lane CTXQ-H), under `context_shards`, and the version
#: of their row shapes, recorded as `context.version`. Restated from
#: repo_index_history.LAYERS so this module still reads and sweeps a manifest
#: without that file; a test holds the two equal.
CONTEXT_LAYERS = ("history", "co_change", "test_fixes", "rules", "cannot_push", "test_runners")
CONTEXT_VERSION = 1
#: Over the ceiling, the context layers dropped first, then next, each group
#: named in `truncated`. `cannot_push` is never dropped: it is a handful of
#: rows, and the miss it prevents (a lane editing a workflow file) costs the
#: whole lane (context-quality.md §3, class W).
CONTEXT_DROP = (("context:history", ("history", "co_change", "test_fixes", "test_runners")),
                ("context:rules", ("rules",)))
#: The repo-index document's layer (lane GS-INDEXDOC), under `document_shards`,
#: and its sections, one shard each, keyed by the section's name
#: (docs/design/graph-service.md §2.3; docs/repo-index.md §2.1).
DOCUMENT_LAYER = "document"
DOCUMENT_SECTIONS = ("modules", "entry_points", "routes", "test_layout", "test_map",
                     "territory", "commands", "hot_spots", "notes")
#: The schema the document must carry (swarm_api.repoindex.RepoIndexSpec).
INDEX_SCHEMA = "swarm.repo-index/v1"
#: docs/repo-index.md §2.2's budget for the whole document; its sections alone
#: over it is a document the API would have refused, so it is not stored.
MAX_DOCUMENT_BYTES = 512 * 1024
#: The history module, beside this file in the image (/opt/repo-index/).
HISTORY_MODULE = "repo_index_history"
#: The document layer (docs/design/document-layer.md, lane "Writer"), under
#: `markdown_shards`, and the version of its row shapes (`markdown.version`):
#:
#:   sections   one row per Markdown section, by `module_of` of the doc
#:   doc_edges  every edge, by `module_of` of its target (a section's or a
#:              symbol's file): "which sections name this file" reads one shard,
#:              as `callers` is keyed by the callee
#:   doc_out    the same edges, by `module_of` of where they start
#:   overview   the overview lane's map (key `*`) and one page per community
#:              (key: the community id), as rows of numbered lines
#:              (repo_index_overview.render)
MARKDOWN_LAYERS = ("sections", "doc_edges", "doc_out", "overview")
MARKDOWN_VERSION = 1
#: The sections' body terms (added 2026-12-08, after the document layer's third
#: measurement): one row per section, `{id, terms}`, keyed and split as
#: `sections` is, under a SIXTH manifest key, `markdown_terms_shards`, never
#: `markdown_shards`: an image from before it refuses an unknown layer there
#: (`_markdown_shards`), so its sweep would stop; under a key of its own it is
#: ignored. An older image's sweep does not name its blobs and may delete them:
#: a reader then finds the layer absent, which is never an error, and doc-search
#: ranks as it did before the layer. The `markdown_terms` block beside it says
#: how many rows it stores and the caps they were chosen under.
TERMS_LAYER = "section_terms"
TERMS_KEY = "markdown_terms_shards"
#: The names index (added 2026-12-27): `{name, section}` rows, one per section
#: whose inline code holds a name that is no indexed symbol. A SEVENTH manifest
#: key, for `TERMS_KEY`'s reason: `_terms_shards` of an image from before it
#: refuses another layer there. Keyed and split by the section's document, not
#: by name: a changed doc rewrites one shard, and a section's rows lie together,
#: which stores in under half the bytes of one row per name.
NAMES_LAYER = "section_names"
NAMES_KEY = "markdown_names_shards"
#: The extractor, beside this file in the image (repo_index_markdown.extract).
MARKDOWN_MODULE = "repo_index_markdown"
#: The overview's renderer, beside this file in the image (repo_index_overview.render).
OVERVIEW_MODULE = "repo_index_overview"
#: An `overview` shard's key: the map's (`WHOLE`) or a community id as
#: repo_index_extract._community_ids writes it. Restated from
#: repo_index_overview.PAGE_KEY so the checker needs no sibling; a test holds
#: the two equal. Nothing else is a key: a reader finds a page by its id.
OVERVIEW_KEY = re.compile(r"^(?:\*|c[0-9]{1,9})$")
#: The design's "Size bounds": the layer's raw bytes, and one shard's. The
#: layer cap is enforced heuristic edges first, then all edges, then sections;
#: a shard over its cap is split into parts and loses no row (`_split_shard`).
MAX_MARKDOWN_BYTES = 32 * 1024 * 1024
MAX_MARKDOWN_SHARD_BYTES = 1024 * 1024
#: An edge under this confidence is heuristic: the first group to go.
MARKDOWN_HEURISTIC = 0.8
#: Over a cap, the groups dropped in this order, each named in `truncated`.
#: Over the commit ceiling they go before the context groups: the newest and
#: least measured layer goes first.
#: The body terms go first of all: they only order doc-search's rows, and
#: without them it ranks as it did before them. The names index next: without
#: it docs-for answers a name that is no symbol UNKNOWN, as it did before it.
MARKDOWN_DROP = (("markdown:terms", "the sections' body terms"),
                 ("markdown:names", "the names that are not symbols"),
                 ("markdown:heuristic", "edges under 0.8"), ("markdown:edges", "every edge"),
                 ("markdown:sections", "the sections"))
#: More changed files than this and the layer is rebuilt in full. Restated
#: from repo_index_extract.MAX_INCREMENTAL_CHANGES (that module needs the
#: extractor's environment, and this one runs on the image's bare python3.11);
#: a test holds the two equal.
MAX_INCREMENTAL_CHANGES = 300
#: Term buckets are the first TERM_BUCKET_CHARS hex characters of the term's
#: sha256: 256 buckets. A query of a handful of terms reads that many shards,
#: and a one-file change rewrites only the buckets of the terms it touched.
TERM_BUCKET_CHARS = 2

_SHA = re.compile(r"^[0-9a-f]{40}$")
_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_BLOB_NAME = re.compile(r"^([0-9a-f]{64})" + re.escape(BLOB_SUFFIX) + r"$")
#: The `#<generation>` a versioned bucket's listing appends to an object's url.
_GENERATION = re.compile(r"#\d+$")
#: Files per `gcloud storage cp`: far below any argv limit (a blob path is
#: about 120 bytes), and a full graph's ~370 blobs go up in one call.
BATCH_FILES = 500
#: `gcloud storage cp` processes a download runs side by side (archived issue 1469). A
#: read's cost is per OBJECT, not per byte: measured on this repository's
#: own graph (d2b2d14, 98 MB of JSON), a base read fetches 744 blobs of 8.8
#: MB stored, and decoding them takes ~4 s of CPU; the 63 MB base that ran
#: past its 90 s budget (archived issue 1334) was ~480 blobs in two batches of one call
#: each, one after the other -- at least 0.16 s an object. Split into this
#: many calls at once, the per-object cost is divided by it. Four: the
#: indexer's `standard` class has 4 vCPU, the read runs before the extractor
#: and the agent, so nothing else wants them, and each gcloud is a few
#: hundred MB at most of the class's 8 GiB.
GET_PROCESSES = 4
#: Manifests the sweep reads side by side, one `gcloud storage cat` each: the
#: download's bound, for the download's reasons. Measured 2026-10-20 on
#: a peer application (archived issue 1693): 163 manifests read one at a time ran the graph write's
#: sweep out of its budget in 19 of 19 runs.
SWEEP_READ_PROCESSES = GET_PROCESSES
#: Upload rounds: a round whose batch stopped on a blob that appeared
#: meanwhile (a 412) is followed by one for what is still absent.
UPLOAD_ROUNDS = 3


# --- naming -------------------------------------------------------------------

def _segment(value: str, what: str) -> str:
    """One traversal-free key segment: the tenant id IS the isolation boundary."""
    if not isinstance(value, str) or not _SEGMENT.match(value) or ".." in value:
        raise ValueError(f"{what} {value!r} is not a single safe path segment")
    return value


def repo_root(tenant_id: str, repo_id: str) -> str:
    """`tenants/<tenant>/repos/<repo_id>`: the registration's own prefix (§2)."""
    return f"tenants/{_segment(tenant_id, 'tenant_id')}/repos/{_segment(repo_id, 'repo_id')}"


def graph_root(tenant_id: str, repo_id: str) -> str:
    return f"{repo_root(tenant_id, repo_id)}/graph"


def index_key(tenant_id: str, repo_id: str, commit_sha: str) -> str:
    """Where the worker keeps a commit's repo-index.json beside its graph (§2,
    `agent_worker.indexrun.index_key`, `swarm_api.repoindex.index_key`)."""
    if not _SHA.match(commit_sha or ""):
        raise ValueError(f"commit_sha {commit_sha!r} is not a 40-hex commit sha")
    return f"{repo_root(tenant_id, repo_id)}/index/{commit_sha}/{INDEX_NAME}"


def manifest_key(tenant_id: str, repo_id: str, commit_sha: str) -> str:
    if not _SHA.match(commit_sha or ""):
        raise ValueError(f"commit_sha {commit_sha!r} is not a 40-hex commit sha")
    return f"{graph_root(tenant_id, repo_id)}/{commit_sha}/manifest.json"


def blob_key(tenant_id: str, repo_id: str, hexdigest: str) -> str:
    return f"{graph_root(tenant_id, repo_id)}/blobs/{hexdigest}{BLOB_SUFFIX}"


def module_of(symbol_id: str) -> str:
    """The module a symbol or file id lives in: its file's directory, `.` at the root."""
    path = symbol_id.split("#", 1)[0]
    return posixpath.dirname(path) or "."


# --- symbol search (format 3's `terms` layer) ---------------------------------
#
# BM25 (Robertson and Zaragoza, "The Probabilistic Relevance Framework: BM25
# and Beyond", 2009), written here from the published formula. The extractor
# builds the postings with `tokenize` and every reader scores with it, so the
# two can never split a word differently: this module is the one copy.

#: Bumped whenever `tokenize` changes what it returns; the manifest records it,
#: and a reader with another tokenizer must not query the postings.
TOKENIZER_VERSION = "1"
BM25_K1 = 1.2
BM25_B = 0.75
_WORD = re.compile(r"[A-Za-z0-9]+")
# camelCase, PascalCase and HTTPServer-style acronyms, then digits; a word's
# trailing digits stay with it (`v2`, `sha256`, `base64`).
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+[0-9]*|[A-Z]+[0-9]*|[0-9]+")
#: English function words and the keywords every symbol shares; a term in
#: nearly every document scores nothing and only grows the index.
STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "if", "in", "into",
    "is", "it", "its", "of", "on", "or", "that", "the", "this", "to", "was", "were",
    "where", "which", "with", "what", "when", "how", "def", "self", "cls", "none",
    "return", "returns", "true", "false", "str", "int", "dict", "list", "any",
    "not", "no", "so", "one", "every", "but", "than", "then", "there", "these", "those",
    "has", "have", "can", "may", "must", "do", "does", "here", "only", "also", "all",
})


def _stem(token: str) -> str:
    """A plural's `s`, and nothing else: `runs` finds `run`. Same on both sides."""
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


@functools.lru_cache(maxsize=1 << 16)
def _word_terms(word: str) -> tuple[str, ...]:
    out = []
    for part in _CAMEL.findall(word):
        lowered = part.lower()
        if lowered in STOPWORDS:
            continue
        token = _stem(lowered)
        if len(token) >= 2 and token not in STOPWORDS:
            out.append(token)
    return tuple(out)


def tokenize(text: str) -> list[str]:
    """Lower-case terms of identifiers and prose: `planner_prompt`, `plannerPrompt`
    and "the planner's prompt" all give `planner`, `prompt`."""
    out: list[str] = []
    for word in _WORD.findall(text or ""):
        out.extend(_word_terms(word))
    return out


def term_bucket(term: str) -> str:
    """The `terms` shard a term's postings live in."""
    return hashlib.sha256(term.encode("utf-8")).hexdigest()[:TERM_BUCKET_CHARS]


def bm25_search(rows: Iterable[dict], stats: dict, query: str,
                limit: int = 20) -> list[tuple[str, float]]:
    """(symbol id, score), best first, for `query` over `terms` rows.

    `rows` may be every row or only the query's buckets; `stats` is the
    manifest's (or graph document's) `term_stats`. A row's `postings` maps a
    file to `[name, tf, dl]` lists, the symbol being `<file>#<name>`: the
    term's weighted count in the symbol's text and that text's length, so the
    score needs no other table, and a file's path is stored once per term
    rather than once per symbol.
    """
    wanted = set(tokenize(query))
    documents = max(int(stats.get("documents") or 0), 1)
    average = float(stats.get("average_length") or 1.0) or 1.0
    k1 = float(stats.get("k1") or BM25_K1)
    b = float(stats.get("b") if stats.get("b") is not None else BM25_B)
    scores: dict[str, float] = {}
    for row in rows:
        if row.get("term") not in wanted:
            continue
        postings = [(f"{path}#{name}", tf, dl)
                    for path, entries in sorted((row.get("postings") or {}).items())
                    for name, tf, dl in entries]
        df = len(postings)
        idf = math.log(1.0 + (documents - df + 0.5) / (df + 0.5))
        for symbol, tf, dl in postings:
            norm = tf + k1 * (1.0 - b + b * dl / average)
            scores[symbol] = scores.get(symbol, 0.0) + idf * tf * (k1 + 1.0) / norm
    ranked = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
    return [(symbol, round(score, 4)) for symbol, score in ranked[:max(limit, 0)]]


def signature_changes(before: Iterable[dict], after: Iterable[dict]) -> list[dict]:
    """The callables whose signature fingerprint differs between two `signatures` lists.

    `changed`: the fingerprint moved, so every caller is a candidate for
    change; `removed`: the symbol is gone; `added`: new. A symbol in neither
    list is not mentioned.
    """
    old = {str(r.get("symbol")): r for r in before if isinstance(r, dict)}
    new = {str(r.get("symbol")): r for r in after if isinstance(r, dict)}
    out: list[dict] = []
    for symbol in sorted(set(old) | set(new)):
        a, b = old.get(symbol), new.get(symbol)
        if a is not None and b is not None:
            if a.get("fingerprint") == b.get("fingerprint"):
                continue
            change = "changed"
        else:
            change = "removed" if b is None else "added"
        out.append({"symbol": symbol, "change": change,
                    "before": None if a is None else a.get("signature"),
                    "after": None if b is None else b.get("signature")})
    return out


def canonical(value: Any) -> bytes:
    """Sorted keys, no whitespace: the one serialisation every digest is of."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def digest_of(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


# --- stores -------------------------------------------------------------------

class StoreError(Exception):
    """The store could not do what was asked. Never read as "absent"."""


class ConflictError(StoreError):
    """A write-once path already holds different bytes. Never overwritten."""


class Store(Protocol):
    def list(self, prefix: str) -> list[tuple[str, datetime | None]]: ...

    def get(self, key: str) -> bytes: ...

    def put(self, key: str, data: bytes, *, no_clobber: bool) -> None: ...

    def delete(self, key: str) -> None: ...


#: Optional on a store, with a fallback for one that lacks it (`_md5s`,
#: `_get_many`, `_put_many`):
#:   md5s(prefix) -> {key: base64 MD5 or None}   what a listing says of each object
#:   get_many(keys, progress=None) -> {key: bytes}  several reads in one call;
#:                                               `progress(done, total)` after each part
#:   put_many({key: bytes}, no_clobber=...)      several writes in one call


def md5_of(data: bytes) -> str:
    """The base64 MD5 GCS reports for an object's bytes (`md5Hash`)."""
    return base64.b64encode(hashlib.md5(data).digest()).decode("ascii")


class LocalStore:
    """A directory standing in for the bucket: keys are relative paths."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not str(path).startswith(str(self.root.resolve()) + os.sep):
            raise ValueError(f"key {key!r} leaves the store")
        return path

    def list(self, prefix: str) -> list[tuple[str, datetime | None]]:
        base = self.root / prefix
        directory = base if base.is_dir() else base.parent
        if not directory.is_dir():
            return []
        rows = []
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            key = path.relative_to(self.root).as_posix()
            if key.startswith(prefix):
                moment = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
                rows.append((key, moment))
        return rows

    def list_sized(self, prefix: str) -> list[tuple[str, datetime | None, int | None]]:
        return [(key, created, self._path(key).stat().st_size)
                for key, created in self.list(prefix)]

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except OSError as exc:
            raise StoreError(f"{key}: {exc.strerror or exc}") from None

    def put(self, key: str, data: bytes, *, no_clobber: bool) -> None:
        path = self._path(key)
        if no_clobber and path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            handle.write(data)
        os.replace(handle.name, path)

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def delete_many(self, keys: Iterable[str]) -> None:
        for key in sorted(keys):
            self.delete(key)

    def md5s(self, prefix: str) -> dict[str, str | None]:
        return {key: md5_of(self._path(key).read_bytes()) for key, _ in self.list(prefix)}

    def get_many(self, keys: Iterable[str],
                 progress: Callable[[int, int], None] | None = None) -> dict[str, bytes]:
        out = {key: self.get(key) for key in keys}
        if progress is not None:
            progress(len(out), len(out))
        return out

    def put_many(self, items: dict[str, bytes], *, no_clobber: bool) -> None:
        for key in sorted(items):
            self.put(key, items[key], no_clobber=no_clobber)


def _gcloud(argv: list[str], data: bytes | None = None) -> bytes:
    """Run `gcloud storage ...`. stderr is kept short and carries no object data."""
    try:
        done = subprocess.run(argv, input=data, capture_output=True, timeout=600, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StoreError(f"{' '.join(argv[:3])}: {exc}") from None
    if done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise StoreError(f"{' '.join(argv[:3])} exited {done.returncode}: "
                         f"{message[-1][:300] if message else 'no message'}")
    return done.stdout


def _size(value: Any) -> int | None:
    """An object's size from a listing, which gives it as a number or a string."""
    try:
        size = int(value)
    except (TypeError, ValueError):
        return None
    return size if size >= 0 else None


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


class GcsStore:
    """The artifact bucket through the image's `gcloud storage`, as the step's own account."""

    def __init__(self, bucket: str, *, run: Callable[..., bytes] = _gcloud) -> None:
        if not re.match(r"^[a-z0-9][a-z0-9._-]{1,220}$", bucket or ""):
            raise ValueError(f"bucket {bucket!r} is not a bucket name")
        self.bucket = bucket
        self._run = run

    def _url(self, key: str) -> str:
        return f"gs://{self.bucket}/{key}"

    def _rows(self, prefix: str) -> list[tuple[str, datetime | None, str | None, int | None]]:
        """(key, created, base64 MD5, size) for every live object under `prefix`."""
        try:
            raw = self._run(["gcloud", "storage", "ls", "--json", self._url(prefix) + "**"])
        except StoreError as exc:
            if "matched no objects" in str(exc) or "One or more URLs matched" in str(exc):
                return []
            raise
        try:
            rows = json.loads(raw.decode("utf-8") or "[]")
        except ValueError:
            raise StoreError(f"gcloud storage ls answered something that is not JSON for "
                             f"{prefix}") from None
        out: list[tuple[str, datetime | None, str | None, int | None]] = []
        for row in rows if isinstance(rows, list) else []:
            key = self._key_of(row)
            if key is None or not key.startswith(prefix):
                continue
            meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            # A time that cannot be read is None, which the sweep treats as young.
            created = _parse_time(row.get("creation_time") or meta.get("timeCreated")
                                  or meta.get("creation_time"))
            md5 = meta.get("md5Hash") or meta.get("md5_hash") or row.get("md5_hash")
            out.append((key, created, md5 if isinstance(md5, str) and md5 else None,
                        _size(meta.get("size", row.get("size")))))
        return sorted(out, key=lambda r: r[0])

    def _key_of(self, row: Any) -> str | None:
        """The object's name, WITHOUT the generation.

        On a versioned bucket `ls --json` gives every url as
        `gs://<bucket>/<name>#<generation>`. Kept, that suffix made every
        listed key differ from the key it was compared with (lane IX1): the
        writer re-put blobs that existed, and the sweep never saw a manifest.
        The name in `metadata` is the object's own; the url, less its
        `#<digits>`, is the fallback.
        """
        if not isinstance(row, dict):
            return None
        meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
        name = meta.get("name")
        if isinstance(name, str) and name and meta.get("bucket") in (None, self.bucket):
            return name
        url = row.get("url")
        head = f"gs://{self.bucket}/"
        if not isinstance(url, str) or not url.startswith(head):
            return None
        return _GENERATION.sub("", url[len(head):]) or None

    def list(self, prefix: str) -> list[tuple[str, datetime | None]]:
        return [(key, created) for key, created, _md5, _size in self._rows(prefix)]

    def list_sized(self, prefix: str) -> list[tuple[str, datetime | None, int | None]]:
        return [(key, created, size) for key, created, _md5, size in self._rows(prefix)]

    def md5s(self, prefix: str) -> dict[str, str | None]:
        return {key: md5 for key, _created, md5, _size in self._rows(prefix)}

    def get(self, key: str) -> bytes:
        try:
            return self._run(["gcloud", "storage", "cat", self._url(key)])
        except FileNotFoundError:
            raise StoreError(f"{key}: not found") from None

    def put(self, key: str, data: bytes, *, no_clobber: bool) -> None:
        argv = ["gcloud", "storage", "cp"]
        if no_clobber:
            argv.append("--no-clobber")
        self._run(argv + ["-", self._url(key)], data)

    def put_many(self, items: dict[str, bytes], *, no_clobber: bool) -> None:
        """One `gcloud storage cp` of up to BATCH_FILES files per directory.

        Each object goes to `<its directory>/<its name>`, so the files are
        staged under their own names and copied into their directory. gcloud
        uploads a multi-file copy in parallel. A batch that fails is raised
        after every batch has been tried: the caller checks each object
        afterwards (`write_graph`), so one 412 costs no other blob.
        """
        failed: StoreError | None = None
        with tempfile.TemporaryDirectory(prefix="repo-graph-put-") as scratch:
            for n, (directory, names) in enumerate(sorted(_by_directory(items).items())):
                staged = Path(scratch) / str(n)
                staged.mkdir()
                for name in names:
                    (staged / name).write_bytes(items[f"{directory}/{name}"])
                for start in range(0, len(names), BATCH_FILES):
                    argv = ["gcloud", "storage", "cp"]
                    if no_clobber:
                        argv.append("--no-clobber")
                    argv += [str(staged / name) for name in names[start:start + BATCH_FILES]]
                    try:
                        self._run(argv + [self._url(directory) + "/"])
                    except StoreError as exc:
                        failed = exc
        if failed is not None:
            raise failed

    def get_many(self, keys: Iterable[str],
                 progress: Callable[[int, int], None] | None = None) -> dict[str, bytes]:
        """`gcloud storage cp` of the objects into scratch, in up to GET_PROCESSES
        calls at once, each of at most BATCH_FILES objects of one directory.

        `progress(done, total)` is called as each call finishes, so a read cut
        short by its budget has said how far it got. A call that fails is
        raised once every call has finished: none is left writing to scratch.
        """
        wanted = sorted(set(keys))
        out: dict[str, bytes] = {}
        with tempfile.TemporaryDirectory(prefix="repo-graph-get-") as scratch:
            parts: list[tuple[str, list[str], Path]] = []
            for n, (directory, names) in enumerate(sorted(_by_directory(wanted).items())):
                staged = Path(scratch) / str(n)
                staged.mkdir()
                size = min(BATCH_FILES, max(1, -(-len(wanted) // GET_PROCESSES)))
                parts += [(directory, names[start:start + size], staged)
                          for start in range(0, len(names), size)]

            def fetch(directory: str, batch: list[str], staged: Path) -> int:
                try:
                    self._run(["gcloud", "storage", "cp"]
                              + [self._url(f"{directory}/{name}") for name in batch]
                              + [str(staged) + "/"])
                except FileNotFoundError:
                    raise StoreError(f"{directory}: not found") from None
                return len(batch)

            failed: StoreError | None = None
            done = 0
            with ThreadPoolExecutor(max_workers=GET_PROCESSES) as pool:
                for future in as_completed([pool.submit(fetch, *part) for part in parts]):
                    try:
                        done += future.result()
                    except StoreError as exc:
                        failed = failed or exc
                        continue
                    if progress is not None:
                        progress(done, len(wanted))
            if failed is not None:
                raise failed
            for directory, batch, staged in parts:
                for name in batch:
                    try:
                        out[f"{directory}/{name}"] = (staged / name).read_bytes()
                    except OSError:
                        raise StoreError(f"{directory}/{name}: not read") from None
        return out

    def delete(self, key: str) -> None:
        self._run(["gcloud", "storage", "rm", self._url(key)])

    def delete_many(self, keys: Iterable[str]) -> None:
        """One `gcloud storage rm` of up to BATCH_FILES objects: one process per
        object took ~3.9 s each, which no sweep inside the graph write's budget
        could afford. A batch that fails is raised; the sweep stops there."""
        ordered = sorted(keys)
        for start in range(0, len(ordered), BATCH_FILES):
            self._run(["gcloud", "storage", "rm"]
                      + [self._url(key) for key in ordered[start:start + BATCH_FILES]])


def _by_directory(items: Iterable[str]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for key in items:
        directory, _, name = key.rpartition("/")
        grouped.setdefault(directory, []).append(name)
    return {directory: sorted(names) for directory, names in grouped.items()}


def open_store(spec: str) -> Store:
    """`gs://<bucket>` is the bucket; anything else is a local directory."""
    if spec.startswith("gs://"):
        bucket = spec[len("gs://"):].rstrip("/")
        if "/" in bucket:
            raise ValueError("--store takes gs://<bucket> only; the prefix is derived from "
                             "--tenant and --repo-id")
        return GcsStore(bucket)
    return LocalStore(spec)


# --- the writer ---------------------------------------------------------------

def _check_graph(document: Any) -> None:
    if not isinstance(document, dict) or document.get("schema") != GRAPH_SCHEMA:
        raise ValueError(f"the input is not a {GRAPH_SCHEMA} document")
    if not _SHA.match(str(document.get("commit_sha") or "")):
        raise ValueError("the graph's commit_sha is not a 40-hex commit sha")
    for key in ("symbols", "call_edges", "symbol_test_map", "files"):
        if not isinstance(document.get(key), list):
            raise ValueError(f"the graph has no {key} list")
    # Version 3's lists are optional: a version-2 graph (no index layers) is
    # still a graph, stored as format 3 with empty index layers.
    for key in INDEX_LAYERS.values():
        if document.get(key) is not None and not isinstance(document.get(key), list):
            raise ValueError(f"the graph's {key} is not a list")


_RULE_RANK = {"house_rule": 0, "guard": 1, "doc": 2}


def _epoch(value: Any) -> int:
    """An ISO-8601 UTC stamp as seconds; 0 when it is not one."""
    try:
        return int(datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%SZ")
                   .replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        return 0


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _first_line(row: dict) -> int:
    lines = row.get("lines")
    return _int(lines[0]) if isinstance(lines, list) and lines else 0


_ORDER: dict[str, Callable[[dict], tuple]] = {
    "symbols": lambda s: (str(s.get("path")), s.get("start_line") or 0, str(s.get("id"))),
    "callers": lambda e: (str(e.get("to")), str(e.get("from")), str(e.get("kind"))),
    "callees": lambda e: (str(e.get("from")), str(e.get("to")), str(e.get("kind"))),
    "tests": lambda t: (str(t.get("symbol")), str(t.get("test"))),
    "files": lambda f: (str(f.get("path")),),
    "communities": lambda c: (str(c.get("id")),),
    "terms": lambda t: (str(t.get("term")),),
    TERMS_LAYER: lambda r: (str(r.get("id")),),
    NAMES_LAYER: lambda r: (str(r.get("section")), str(r.get("name"))),
    "signatures": lambda r: (str(r.get("symbol")),),
    "signature_changes": lambda r: (str(r.get("symbol")),),
    "flows": lambda f: (str(f.get("entry")),),
    "history": lambda r: (str(r.get("path")),),
    "co_change": lambda r: (str(r.get("path")), -int(r.get("commits") or 0),
                            str(r.get("partner"))),
    # Newest fix first, as the fixer reads them.
    "test_fixes": lambda r: (str(r.get("test")), -_epoch(r.get("date")), str(r.get("sha"))),
    # Strongest rule first: house rule, guard, doc (repo_index_history.KIND_RANK).
    "rules": lambda r: (str(r.get("path")), _RULE_RANK.get(str(r.get("kind")), 9),
                        -float(r.get("confidence") or 0), str(r.get("source")),
                        str(r.get("evidence")), int(r.get("line") or 0)),
    "cannot_push": lambda r: (str(r.get("pattern")),),
    "test_runners": lambda r: (str(r.get("test")),),
    # The document layer (docs/design/document-layer.md, "The shard format is
    # the existing one"): sections by (path, first line); edges by (to, from,
    # line) where they are keyed by target, and by (from, to, line) where they
    # are keyed by source, as `callers` and `callees` are. Equal keys fall back
    # to the canonical line (`encode_shard`), so the order is total.
    "sections": lambda r: (str(r.get("path")), _first_line(r)),
    "doc_edges": lambda e: (str(e.get("to")), str(e.get("from")), _int(e.get("line"))),
    "doc_out": lambda e: (str(e.get("from")), str(e.get("to")), _int(e.get("line"))),
    # The overview: a page's lines in their numbered order, never by text.
    "overview": lambda r: (str(r.get("page")), _int(r.get("line"))),
}


def _index_layers(document: dict) -> dict[str, dict[str, list[dict]]]:
    """Format 3's layers: each graph list by the key its readers look it up by."""
    grouped: dict[str, dict[str, list[dict]]] = {layer: {} for layer in INDEX_LAYERS}
    for row in document.get("communities") or []:
        grouped["communities"].setdefault(WHOLE, []).append(row)
    for row in document.get("terms") or []:
        grouped["terms"].setdefault(term_bucket(str(row.get("term"))), []).append(row)
    for layer in ("signatures", "signature_changes"):
        for row in document.get(layer) or []:
            grouped[layer].setdefault(module_of(str(row.get("symbol"))), []).append(row)
    for row in document.get("flows") or []:
        grouped["flows"].setdefault(module_of(str(row.get("entry"))), []).append(row)
    return grouped


def context_key(layer: str, row: dict) -> str:
    """The shard a context row is stored in: the directory a reader looks it up by.

    A file's rows go under the file's directory, a directory rule under the
    directory it names, and `cannot_push` under `WHOLE`: a reader of a path
    reads `context_keys(path)` and finds every rule that reaches it.
    """
    if layer == "cannot_push":
        return WHOLE
    if layer == "rules" and row.get("target") == "dir":
        return str(row.get("path") or ".")
    return module_of(str(row.get("test") if layer in ("test_fixes", "test_runners")
                         else row.get("path")))


def context_keys(path: str) -> list[str]:
    """The shard keys a reader of `path` reads: its directory, each ancestor, then `.`."""
    keys = []
    current = posixpath.dirname(path.strip("/"))
    while current:
        keys.append(current)
        current = posixpath.dirname(current)
    return keys + ["."]


def rule_reaches(row: dict, path: str) -> bool:
    """Whether a `rules` row applies to `path`: its own file, or a directory above it."""
    if row.get("target") != "dir":
        return row.get("path") == path
    root = str(row.get("path") or ".")
    return root == "." or path == root or path.startswith(root + "/")


def _context_layers(layers: dict[str, list[dict]]) -> dict[str, dict[str, list[dict]]]:
    grouped: dict[str, dict[str, list[dict]]] = {}
    for layer in CONTEXT_LAYERS:
        if layer not in layers:
            continue
        grouped[layer] = {}
        for row in layers[layer]:
            grouped[layer].setdefault(context_key(layer, row), []).append(row)
    return grouped


def _layers(document: dict, edges: list[dict]) -> dict[str, dict[str, list[dict]]]:
    grouped: dict[str, dict[str, list[dict]]] = {layer: {} for layer in LAYERS}
    for symbol in document["symbols"]:
        grouped["symbols"].setdefault(module_of(str(symbol.get("path") or symbol.get("id"))),
                                      []).append(symbol)
    for edge in edges:
        grouped["callers"].setdefault(module_of(str(edge.get("to"))), []).append(edge)
        grouped["callees"].setdefault(module_of(str(edge.get("from"))), []).append(edge)
    for row in document["symbol_test_map"]:
        grouped["tests"].setdefault(module_of(str(row.get("symbol"))), []).append(row)
    for row in document["files"]:
        grouped["files"].setdefault(module_of(str(row.get("path"))), []).append(row)
    return grouped


def encode_shard(layer: str, rows: Iterable[dict]) -> tuple[bytes, int, int]:
    """(stored bytes, raw bytes, records): sorted canonical JSON lines, gzip mtime 0.

    The `document` layer's rows keep their given order: the document is
    already deterministic, and its order is part of what it says.
    """
    if layer == DOCUMENT_LAYER:
        lines = [canonical(row) for row in rows]
    else:
        lines = [line for _key, line in sorted(((_ORDER[layer](row), canonical(row))
                                                for row in rows),
                                               key=lambda pair: (pair[0], pair[1]))]
    raw = b"".join(line + b"\n" for line in lines)
    return gzip.compress(raw, compresslevel=9, mtime=0), len(raw), len(lines)


def _encode_layers(grouped: dict[str, dict[str, list[dict]]], blobs: dict[str, bytes]
                   ) -> dict[str, dict[str, dict]]:
    table: dict[str, dict[str, dict]] = {}
    for layer, modules in grouped.items():
        table[layer] = {}
        for module in sorted(modules):
            stored, raw_bytes, records = encode_shard(layer, modules[module])
            hexdigest = hashlib.sha256(stored).hexdigest()
            blobs[hexdigest] = stored
            table[layer][module] = {"blob": "sha256:" + hexdigest, "records": records,
                                    "bytes": len(stored), "raw_bytes": raw_bytes}
    return table


def _shard_all(document: dict, edges: list[dict], context: dict[str, list[dict]],
               sections: dict[str, list[dict]],
               markdown: dict[str, dict[str, list[dict]]] | None = None
               ) -> tuple[dict, dict, dict, dict, dict, dict[str, bytes], int, int]:
    """(manifest shards, index shards, context shards, document shards, markdown
    shards, blobs by hex digest, stored bytes, raw bytes). `markdown` is
    `_markdown_layers`' answer, already within its caps and split into parts."""
    blobs: dict[str, bytes] = {}
    table = _encode_layers(_layers(document, edges), blobs)
    index_table = _encode_layers(_index_layers(document), blobs)
    context_table = _encode_layers(_context_layers(context), blobs)
    document_table = _encode_layers(
        {DOCUMENT_LAYER: {name: rows for name, rows in sections.items() if rows}}
        if sections else {}, blobs)
    markdown_table = _encode_layers(markdown or {}, blobs)
    stored_total = sum(len(b) for b in blobs.values())
    raw_total = sum(entry["raw_bytes"]
                    for tab in (table, index_table, context_table, document_table,
                                markdown_table)
                    for layer in tab.values() for entry in layer.values())
    return (table, index_table, context_table, document_table, markdown_table, blobs,
            stored_total, raw_total)


def _context_meta(context: dict | None) -> tuple[dict[str, list[dict]], dict]:
    """(layers, the manifest's `context`) from `repo_index_history.build_context`'s answer."""
    if context is None:
        return {}, {"version": CONTEXT_VERSION, "available": False,
                    "reason": "no clone was given to the writer; history and rules are not known"}
    layers = {layer: list(rows) for layer, rows in (context.get("layers") or {}).items()
              if layer in CONTEXT_LAYERS and isinstance(rows, list)}
    meta = dict(context.get("meta") or {})
    meta["version"] = CONTEXT_VERSION
    meta.setdefault("available", bool(layers))
    meta.setdefault("reason", None)
    return layers, meta


def _document_meta(index: Any, commit_sha: str) -> tuple[dict[str, list[dict]], dict]:
    """(sections, the manifest's `document`) from a `swarm.repo-index/v1` document.

    A document that cannot be stored whole is not stored at all, and the
    reason says why: a reader is told the document is missing, never handed
    part of one.
    """
    def missing(reason: str) -> tuple[dict[str, list[dict]], dict]:
        return {}, {"available": False, "reason": reason, "counts": {}, "truncated": []}

    if index is None:
        return missing("no repo-index document was given to the writer")
    if not isinstance(index, dict) or index.get("schema") != INDEX_SCHEMA:
        return missing(f"the repo-index document is not a {INDEX_SCHEMA} document")
    if index.get("commit_sha") != commit_sha:
        return missing("the repo-index document describes another commit than the graph's")
    sections: dict[str, list[dict]] = {}
    for name in DOCUMENT_SECTIONS:
        rows = index.get(name)
        if rows is None:
            rows = []
        if not isinstance(rows, list):
            return missing(f"the repo-index document's {name} is not a list")
        if not all(isinstance(row, dict) for row in rows):
            return missing(f"the repo-index document's {name} holds a row that is not an "
                           "object")
        sections[name] = list(rows)
    size = len(canonical(sections))
    if size > MAX_DOCUMENT_BYTES:
        return missing(f"the repo-index document's sections are {size} bytes, over the "
                       f"{MAX_DOCUMENT_BYTES}-byte budget of docs/repo-index.md §2.2")
    truncated = index.get("truncated")
    return sections, {"available": True, "reason": None,
                      "counts": {name: len(rows) for name, rows in sections.items()},
                      "truncated": sorted(str(t) for t in truncated)
                      if isinstance(truncated, list) else []}


def _markdown_meta(markdown: dict | None) -> tuple[dict[str, list[dict]], dict]:
    """(rows, the manifest's `markdown`) from `markdown_rows`' (or `mine_markdown`'s) answer.

    Like `_context_meta`: without an answer, or with one that says the layer
    is not available, nothing is stored and the block says why.
    """
    base: dict[str, Any] = {"version": MARKDOWN_VERSION, "available": False, "reason": None,
                            "rebuilt": None, "full_reason": None, "truncated": [],
                            "dropped": {}, "stability": None}
    if markdown is None:
        return {}, {**base, "reason": "no clone was given to the writer; the document layer "
                                      "is not known"}
    meta = {**base, **dict(markdown.get("meta") or {}), "version": MARKDOWN_VERSION}
    rows = markdown.get("rows") or {}
    sections, edges = rows.get("sections"), rows.get("edges")
    if meta.get("available") is not True or not isinstance(sections, list) \
            or not isinstance(edges, list):
        meta["available"] = False
        meta["reason"] = meta.get("reason") or "the document layer's rows are malformed"
        return {}, meta
    # Body terms and names are optional: an extractor from before them gives none.
    optional = {name: rows.get(name) for name in ("terms", "names")}
    return {"sections": list(sections), "edges": list(edges),
            **{name: [r for r in given if isinstance(r, dict)]
               if isinstance(given, list) else []
               for name, given in optional.items()}}, meta


#: The layers still stored after the first n groups of `MARKDOWN_DROP` went.
_MARKDOWN_KEPT = (("sections", "doc_edges", "doc_out"), ("sections", "doc_edges", "doc_out"),
                  ("sections", "doc_edges", "doc_out"), ("sections", "doc_edges", "doc_out"),
                  ("sections",), ())


def _row_bytes(row: dict) -> int:
    """A row's raw bytes in a shard: its canonical line and the newline."""
    return len(canonical(row)) + 1


#: The field whose file part (before any `#`) names the document a row
#: belongs to, per layer the shard cap splits: a section's doc, an edge's
#: target (`doc_edges`) or source (`doc_out`).
_MARKDOWN_DOCUMENT = {"sections": "path", "doc_edges": "to", "doc_out": "from",
                      TERMS_LAYER: "id", NAMES_LAYER: "section"}
#: A part key: `<key>#<n>`, n from 2. `module_of` never answers a key with a
#: `#` in it (it cuts the id there), so a part can never be taken for a key.
_PART_KEY = re.compile(r"^(.*)#([1-9][0-9]*)$")


def part_key(key: str, part: int) -> str:
    """The manifest key of a shard key's `part`th shard (1-based): the first is
    the key itself, so a reader that knows no parts still finds it; the rest
    are `<key>#<n>`."""
    return key if part == 1 else f"{key}#{part}"


def shard_parts(entries: Mapping[str, Any]) -> dict[str, list[str]]:
    """{shard key: its manifest keys, in part order} over one layer's entries.

    A key that is not `<key>#<n>` (n >= 2) is its own first part. A part whose
    first is missing is still read, after the parts before it: the rows are
    the layer's whichever shard holds them.
    """
    found: dict[str, list[tuple[int, str]]] = {}
    for name in entries:
        match = _PART_KEY.match(name)
        if match is not None and int(match.group(2)) >= 2:
            found.setdefault(match.group(1), []).append((int(match.group(2)), name))
        else:
            found.setdefault(name, []).append((1, name))
    return {key: [name for _n, name in sorted(parts)] for key, parts in sorted(found.items())}


def _split_shard(layer: str, rows: list[dict]) -> list[list[dict]]:
    """One shard key's rows as consecutive parts of at most
    `MAX_MARKDOWN_SHARD_BYTES` raw each, in document path order.

    Every row is kept. A document's rows go into one part: a part is closed
    when the next document would take it over the cap. A document over the
    cap on its own starts a part of its own and runs over as many as it needs,
    its rows in stored order, cut at a row; the next document starts a new
    part. Deterministic: the same rows give the same parts on every build.
    """
    field = _MARKDOWN_DOCUMENT[layer]
    documents: dict[str, list[dict]] = {}
    for row in rows:
        documents.setdefault(str(row.get(field)).split("#", 1)[0], []).append(row)
    parts: list[list[dict]] = [[]]
    size = 0
    for path in sorted(documents):
        ordered = sorted(documents[path], key=lambda r: (_ORDER[layer](r), canonical(r)))
        weight = sum(_row_bytes(row) for row in ordered)
        if parts[-1] and size + weight > MAX_MARKDOWN_SHARD_BYTES:
            parts.append([])
            size = 0
        if weight <= MAX_MARKDOWN_SHARD_BYTES:
            parts[-1].extend(ordered)
            size += weight
            continue
        for row in ordered:
            row_bytes = _row_bytes(row)
            if parts[-1] and size + row_bytes > MAX_MARKDOWN_SHARD_BYTES:
                parts.append([])
                size = 0
            parts[-1].append(row)
            size += row_bytes
        # The next document starts clean: a split document shares no part.
        parts.append([])
        size = 0
    return [part for part in parts if part]


def _markdown_layers(rows: dict[str, list[dict]], level: int
                     ) -> dict[str, dict[str, list[dict]]]:
    """The layer's shards with the first `level` groups of `MARKDOWN_DROP` dropped.

    Each shard is held to `MAX_MARKDOWN_SHARD_BYTES` raw by SPLITTING, never by
    dropping: a key whose rows are over the cap is stored as consecutive
    parts, `<key>`, `<key>#2`, `<key>#3`... (`_split_shard`, `shard_parts`).
    The first part keeps the key, so a reader from before parts still reads
    it; every reader that knows parts reads the key's parts as one shard. A
    layer with no rows names no shard.
    """
    terms = [] if level >= 1 else rows.get("terms") or []
    names = [] if level >= 2 else rows.get("names") or []
    edges = [] if level >= 4 else rows.get("edges") or []
    if level == 3:
        edges = [e for e in edges if _confidence(e) >= MARKDOWN_HEURISTIC]
    sections = [] if level >= 5 else rows.get("sections") or []
    grouped: dict[str, dict[str, list[dict]]] = {}
    for row in sections:
        grouped.setdefault("sections", {}).setdefault(module_of(str(row.get("path"))),
                                                      []).append(row)
    # Keyed as the section's own row is: its id's file part's `module_of`.
    for layer, given in ((TERMS_LAYER, terms), (NAMES_LAYER, names)):
        for row in given:
            section = str(row.get(_MARKDOWN_DOCUMENT[layer]))
            grouped.setdefault(layer, {}).setdefault(
                module_of(section.split("#", 1)[0]), []).append(row)
    for edge in edges:
        grouped.setdefault("doc_edges", {}).setdefault(module_of(str(edge.get("to"))),
                                                       []).append(edge)
        grouped.setdefault("doc_out", {}).setdefault(module_of(str(edge.get("from"))),
                                                     []).append(edge)
    split: dict[str, dict[str, list[dict]]] = {}
    for layer, shards in grouped.items():
        split[layer] = {}
        for key, shard in shards.items():
            for number, part in enumerate(_split_shard(layer, shard), start=1):
                split[layer][part_key(key, number)] = part
    return split


def _markdown_group_rows(rows: dict[str, list[dict]], level: int) -> int:
    """The rows group `level` of `MARKDOWN_DROP` holds, counted from the layer's rows.

    Terms: the body terms' rows; names: the names index's; heuristic: the edges
    under `MARKDOWN_HEURISTIC`; edges: the rest of the edges; sections: the
    sections. Dropping a group of none cuts nothing, so the writer names it in
    no `truncated`.
    """
    edges = rows.get("edges") or []
    if level == 0:
        return len(rows.get("terms") or [])
    if level == 1:
        return len(rows.get("names") or [])
    if level == 2:
        return sum(1 for e in edges if _confidence(e) < MARKDOWN_HEURISTIC)
    if level == 3:
        return sum(1 for e in edges if _confidence(e) >= MARKDOWN_HEURISTIC)
    return len(rows.get("sections") or [])


def _confidence(edge: dict) -> float:
    value = edge.get("confidence")
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) \
        else 0.0


#: What a render that cannot finish raises: the module not beside this file
#: (`_sibling`'s OSError) or a row of a shape it did not expect. Narrow on
#: purpose: the overview is never worth the graph, and nothing else is caught.
_OVERVIEW_FAILURES = (OSError, ImportError, ValueError, TypeError, KeyError, AttributeError,
                      IndexError, RecursionError)


def _overview_layer(document: dict, repo_id: str, context: dict[str, list[dict]],
                    index: dict[str, list[dict]], rows: dict[str, list[dict]]
                    ) -> tuple[dict[str, dict[str, list[dict]]], dict[str, int], bool]:
    """(the `overview` layer by page key, its cuts by name, whether it failed).

    The one call to `repo_index_overview.render` (docs/design/document-layer.md,
    "The overview"). It reads the rows `build` already holds and nothing else.
    A row whose page key the checker would refuse fails the whole overview:
    a manifest naming such a key would stop every sweep that reads it.
    """
    try:
        result = _overview_module().render(repo=repo_id, graph=document, index=index,
                                           context=context, markdown=rows)
        cuts = {str(name): int(count) for name, count in dict(result["truncated"]).items()}
        pages: dict[str, list[dict]] = {}
        for row in result["rows"]:
            key = row["page"]
            if not isinstance(key, str) or not OVERVIEW_KEY.match(key):
                raise ValueError(f"the overview wrote a page key {key!r} the checker refuses")
            pages.setdefault(key, []).append(row)
    except _OVERVIEW_FAILURES:
        return {}, {}, True
    return ({"overview": pages} if pages else {}), cuts, False


def _markdown_raw(grouped: dict[str, dict[str, list[dict]]]) -> int:
    return sum(_row_bytes(row) for shards in grouped.values() for rows in shards.values()
               for row in rows)


def build(document: dict, *, tenant_id: str, repo_id: str,
          max_commit_bytes: int = MAX_COMMIT_BYTES,
          graph_digest: str | None = None,
          context: dict | None = None,
          index: dict | None = None,
          markdown: dict | None = None) -> tuple[str, bytes, dict[str, bytes]]:
    """(manifest key, manifest bytes, blobs by hex digest). Writes nothing.

    `context` is `repo_index_history.build_context`'s answer, stored as
    `context_shards`; None stores none and says so in `context`. `index` is
    the commit's `swarm.repo-index/v1` document, stored as the `document`
    layer of `document_shards`; None, or one that cannot be stored, stores
    none and says why in `document`. `markdown` is `markdown_rows`' answer,
    stored as `markdown_shards` within its caps; None stores none and says so
    in `markdown`.

    Raises ValueError for a document that is not a graph, an unsafe tenant or
    repo id, or a graph still over the ceiling with only module-level edges.
    """
    _check_graph(document)
    key = manifest_key(tenant_id, repo_id, document["commit_sha"])
    edges = list(document["call_edges"])
    truncated = set(str(t) for t in document.get("truncated") or [])
    layers, context_meta = _context_meta(context)
    sections, document_meta = _document_meta(index, document["commit_sha"])
    md_rows, markdown_meta = _markdown_meta(markdown)
    markdown_truncated = set(str(t) for t in markdown_meta.get("truncated") or [])
    markdown_dropped = {str(k): v for k, v in dict(markdown_meta.get("dropped") or {}).items()}
    # The layer's own 32 MiB cap: heuristic edges, then all edges, then the
    # sections. Each shard's 1 MiB cap splits a shard and drops nothing.
    level = 0
    grouped = _markdown_layers(md_rows, level)
    while level < len(MARKDOWN_DROP) and _markdown_raw(grouped) > MAX_MARKDOWN_BYTES:
        if _markdown_group_rows(md_rows, level):
            markdown_truncated.add(MARKDOWN_DROP[level][0])
        level += 1
        grouped = _markdown_layers(md_rows, level)
    # The overview: rendered once, from the rows before any cap or drop, and
    # kept under all of them (document-layer.md, "Where it lives": "The
    # overview is kept"). Bounded by its own module, so it is not in the
    # layer's 32 MiB cap either. Only beside an available layer: a reader
    # (`_markdown_rows`) reads no markdown key of a block that is not.
    overview: dict[str, dict[str, list[dict]]] = {}
    if markdown_meta["available"] is True:
        overview, overview_cuts, overview_failed = _overview_layer(
            document, repo_id, layers, sections, md_rows)
        markdown_truncated.update(overview_cuts)
        markdown_dropped.update(overview_cuts)
        if overview_failed:
            markdown_truncated.add("markdown:overview")

    def shard() -> tuple[dict, dict, dict, dict, dict, dict[str, bytes], int, int]:
        return _shard_all(document, edges, layers, sections, {**grouped, **overview})

    table, index_table, context_table, document_table, markdown_table, blobs, stored, raw = \
        shard()
    # The document layer first, then the context layers: both advisory and
    # rebuilt on every run, and the document layer the newest and least
    # measured (docs/design/document-layer.md, "Where it lives").
    while stored > max_commit_bytes and level < len(MARKDOWN_DROP) and grouped:
        # Named only when the group held rows: an empty group cut nothing.
        if _markdown_group_rows(md_rows, level):
            truncated.add(MARKDOWN_DROP[level][0])
            markdown_truncated.add(MARKDOWN_DROP[level][0])
        level += 1
        grouped = _markdown_layers(md_rows, level)
        table, index_table, context_table, document_table, markdown_table, blobs, stored, \
            raw = shard()
    for name, dropped in CONTEXT_DROP:
        if stored <= max_commit_bytes:
            break
        if any(layer in layers for layer in dropped):
            layers = {k: v for k, v in layers.items() if k not in dropped}
            truncated.add(name)
            table, index_table, context_table, document_table, markdown_table, blobs, \
                stored, raw = shard()
    if stored > max_commit_bytes:
        edges = [e for e in edges if e.get("kind") == "import"
                 or float(e.get("confidence") or 0) >= CEILING_MIN_CONFIDENCE]
        truncated.add("call_edges:below_0.4")
        table, index_table, context_table, document_table, markdown_table, blobs, stored, \
            raw = shard()
    if stored > max_commit_bytes:
        edges = [e for e in edges if e.get("kind") == "import"]
        truncated.add("call_edges:symbol")
        table, index_table, context_table, document_table, markdown_table, blobs, stored, \
            raw = shard()
    if stored > max_commit_bytes:
        raise ValueError(
            f"the graph of {document['commit_sha']} is {stored} bytes stored with only "
            f"module-level edges, over the {max_commit_bytes}-byte ceiling; nothing written"
        )
    terms_table = {TERMS_LAYER: markdown_table.pop(TERMS_LAYER)} \
        if TERMS_LAYER in markdown_table else {}
    names_table = {NAMES_LAYER: markdown_table.pop(NAMES_LAYER)} \
        if NAMES_LAYER in markdown_table else {}
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "tenant_id": tenant_id,
        "repo_id": repo_id,
        "commit_sha": document["commit_sha"],
        "branch": document.get("branch"),
        "kind": document.get("kind"),
        "base_sha": document.get("base_sha"),
        "graph_digest": graph_digest or digest_of(canonical(document) + b"\n"),
        "languages": document.get("languages") or [],
        "extractor": document.get("extractor") or {},
        "writer": {"name": TOOL_NAME, "version": TOOL_VERSION},
        "format_version": FORMAT_VERSION,
        "counts": {"symbols": len(document["symbols"]), "call_edges": len(edges),
                   "symbol_test_map": len(document["symbol_test_map"]),
                   "files": len(document["files"]),
                   **{key: len(document.get(key) or []) for key in INDEX_LAYERS.values()}},
        # What a `terms` reader needs besides the postings (`bm25_search`).
        "term_stats": document.get("term_stats") or {},
        "truncated": sorted(truncated),
        "compression": COMPRESSION,
        "blob_suffix": BLOB_SUFFIX,
        "max_commit_bytes": max_commit_bytes,
        "bytes": {"stored": stored, "raw": raw},
        "shards": table,
        "index_shards": index_table,
        # Counted after the ceiling: a dropped layer is absent, not zero.
        "context": {**context_meta,
                    "counts": {layer: len(rows) for layer, rows in sorted(layers.items())}},
        "context_shards": context_table,
        "document": document_meta,
        "document_shards": document_table,
        # Counted after the caps and the ceiling, as `context` is: a dropped
        # layer is absent, not zero.
        "markdown": {**markdown_meta,
                     "counts": {} if not markdown_meta["available"] else {
                         layer: sum(len(rows) for rows in {**grouped, **overview}.get(
                             layer, {}).values())
                         for layer in (*_MARKDOWN_KEPT[level],
                                       *(("overview",) if overview else ()))},
                     "truncated": sorted(markdown_truncated),
                     "dropped": {k: markdown_dropped[k] for k in sorted(markdown_dropped)}},
        "markdown_shards": markdown_table,
    }
    if md_rows.get("terms"):
        # The body terms, under their own key (`TERMS_KEY` says why); only when
        # the extractor gave some, so a manifest with none is byte-identical to
        # one written before them.
        manifest["markdown_terms"] = {
            "layer": TERMS_LAYER,
            "rows": sum(len(rows) for rows in grouped.get(TERMS_LAYER, {}).values()),
            **_extractor_caps(max_terms="MAX_BODY_TERMS", max_bytes="MAX_BODY_TERM_BYTES")}
        manifest[TERMS_KEY] = terms_table
    if md_rows.get("names"):
        # As the terms: under its own key, and only when there are some. The
        # rows the extractor's caps cut are in `markdown.dropped`.
        manifest["markdown_names"] = {
            "layer": NAMES_LAYER,
            "rows": sum(len(rows) for rows in grouped.get(NAMES_LAYER, {}).values()),
            **_extractor_caps(max_sections="MAX_NAME_SECTIONS", max_chars="MAX_NAME_CHARS",
                              max_rows="MAX_NAME_ROWS")}
        manifest[NAMES_KEY] = names_table
    return key, canonical(manifest) + b"\n", blobs


def _md5s(store: Store, prefix: str) -> dict[str, str | None]:
    md5s = getattr(store, "md5s", None)
    if callable(md5s):
        return md5s(prefix)
    return {key: None for key, _ in store.list(prefix)}


def _get_many(store: Store, keys: list[str],
              progress: Callable[[int, int], None] | None = None) -> dict[str, bytes]:
    get_many = getattr(store, "get_many", None)
    if callable(get_many):
        return get_many(keys) if progress is None else get_many(keys, progress=progress)
    out = {key: store.get(key) for key in keys}
    if progress is not None:
        progress(len(out), len(out))
    return out


def _put_many(store: Store, items: dict[str, bytes]) -> None:
    put_many = getattr(store, "put_many", None)
    if callable(put_many):
        put_many(items, no_clobber=True)
        return
    for key in sorted(items):
        store.put(key, items[key], no_clobber=True)


def _check_present(store: Store, expected: dict[str, bytes], listed: dict[str, str | None]
                   ) -> list[str]:
    """The keys of `expected` that are NOT in the store; raises on any holding other bytes.

    By the listing's MD5 where it gives one, else by reading the object back:
    a blob's name is the sha256 of its bytes, so one that reads back as ours
    is ours, whoever put it.
    """
    absent = sorted(key for key in expected if key not in listed)
    unknown = sorted(key for key in expected if key in listed and listed[key] is None)
    conflicts = sorted(key for key in expected if listed.get(key) is not None
                       and listed[key] != md5_of(expected[key]))
    if unknown:
        fetched = _get_many(store, unknown)
        conflicts += [key for key in unknown if fetched.get(key) != expected[key]]
    if conflicts:
        raise ConflictError(
            f"{len(conflicts)} write-once path(s) already hold different content, first "
            f"{sorted(conflicts)[0]}; nothing was overwritten and no manifest was written"
        )
    return absent


def _carried_shards(store: Store, manifest: bytes, *, tenant_id: str, repo_id: str,
                    base_commit: str) -> tuple[dict[str, tuple[int, int]], set[str]]:
    """({key: (shards carried, shards rewritten)}, the base's blob digests)
    against a base commit, for `shards` and `index_shards` apart.

    A shard is CARRIED when the base manifest names the same blob for the
    same layer and module: an incremental run's unchanged modules (§2.5).
    A base manifest that cannot be read carries nothing; the write itself
    never depends on it.
    """
    try:
        base = json.loads(store.get(manifest_key(tenant_id, repo_id, base_commit)))
        base_blobs = referenced_blobs(base)
    except (StoreError, ValueError):
        return {}, set()
    ours = json.loads(manifest)
    counts: dict[str, tuple[int, int]] = {}
    for key in ("shards", "index_shards", "context_shards", "document_shards",
                "markdown_shards"):
        carried = rewritten = 0
        for layer, modules in (ours.get(key) or {}).items():
            before = (base.get(key) or {}).get(layer) or {}
            for module, entry in modules.items():
                if (before.get(module) or {}).get("blob") == entry["blob"]:
                    carried += 1
                else:
                    rewritten += 1
        counts[key] = (carried, rewritten)
    return counts, base_blobs


def write_graph(document: dict, store: Store, *, tenant_id: str, repo_id: str,
                max_commit_bytes: int = MAX_COMMIT_BYTES,
                graph_digest: str | None = None, base_commit: str | None = None,
                context: dict | None = None, index: dict | None = None,
                measure_latency_hours: float | None = None,
                markdown: dict | None = None) -> dict:
    """Shard `document` into `store`: blobs first (never clobbered), manifest last.

    MEASURED (`measure_latency_hours`, archived issue 1840): after the manifest, the CI
    gate's answer battery (`agent_worker.graphmcp.battery`) is run on a fresh
    stdio server over the blobs still in memory and `latency.json` is put
    beside the manifest, unless this registration has one younger than that
    many hours (`write_latency`). The report's `latency` says which; a failed
    measurement is reported there and never fails the write.

    RESUMABLE: a blob already at its path with our bytes counts as written
    (`blobs_reused`), so a run interrupted after any number of blobs
    completes when it is run again; one with other bytes raises
    `ConflictError` and the manifest is not written.

    INCREMENTAL (`base_commit`, §2.5): the shards whose blob the base
    manifest already names are the unchanged modules' and are counted
    `shards_carried`; a listed blob the base names is taken as ours without
    reading it back, since a manifest is written only after its blobs and
    the sweep never deletes a blob a manifest names. Only the rest is
    checked and uploaded.
    """
    key, manifest, blobs = build(document, tenant_id=tenant_id, repo_id=repo_id,
                                 max_commit_bytes=max_commit_bytes, graph_digest=graph_digest,
                                 context=context, index=index, markdown=markdown)
    blob_prefix = f"{graph_root(tenant_id, repo_id)}/blobs/"
    expected = {blob_key(tenant_id, repo_id, hexdigest): data
                for hexdigest, data in blobs.items()}
    counts: dict[str, tuple[int, int]] = {}
    base_blobs: set[str] = set()
    if base_commit is not None:
        counts, base_blobs = _carried_shards(
            store, manifest, tenant_id=tenant_id, repo_id=repo_id, base_commit=base_commit)
    listed = _md5s(store, blob_prefix)
    known = {blob_key(tenant_id, repo_id, hexdigest) for hexdigest in base_blobs}
    missing = _check_present(
        store, {k: v for k, v in expected.items() if not (k in known and k in listed)}, listed)
    reused = len(expected) - len(missing)
    todo = missing
    upload_error: StoreError | None = None
    for _round in range(UPLOAD_ROUNDS):
        if not todo:
            break
        upload_error = None
        try:
            _put_many(store, {k: expected[k] for k in todo})
        except StoreError as exc:
            # A 412 here is a blob that appeared since the listing, and it may
            # have stopped the rest of its batch: the check accepts it if it
            # is ours, and the next round puts what is still absent.
            upload_error = exc
        todo = _check_present(store, {k: expected[k] for k in todo}, _md5s(store, blob_prefix))
    if todo:
        raise StoreError(f"{len(todo)} blob(s) were not written, first {todo[0]}"
                         + (f": {upload_error}" if upload_error else ""))
    # The manifest is per commit and not write-once: a re-index of the same
    # commit may describe it differently. The same bytes are not put twice.
    current = _md5s(store, key)
    if current.get(key) is None or current[key] != md5_of(manifest):
        store.put(key, manifest, no_clobber=False)
    report = {
        "manifest": key,
        "manifest_digest": digest_of(manifest),
        "blobs_written": len(missing),
        "blobs_reused": reused,
        "stored_bytes": sum(len(b) for b in blobs.values()),
        "manifest_bytes": len(manifest),
    }
    stored_document = json.loads(manifest)["document"]
    report["document"] = {"available": stored_document["available"],
                          "reason": stored_document["reason"]}
    stored_markdown = json.loads(manifest)["markdown"]
    report["markdown"] = {"available": stored_markdown["available"],
                          "reason": stored_markdown["reason"]}
    if measure_latency_hours is not None:
        report["latency"] = write_latency(store, manifest, blobs, document, tenant_id=tenant_id,
                                          repo_id=repo_id, hours=measure_latency_hours)
    if base_commit is not None:
        # `shards_*` count the five format-2 layers, as they did before format
        # 3; the index layers are counted apart, so neither number changes
        # meaning for a reader of the report.
        carried, rewritten = counts.get("shards", (0, 0))
        index_carried, index_rewritten = counts.get("index_shards", (0, 0))
        context_carried, context_rewritten = counts.get("context_shards", (0, 0))
        document_carried, document_rewritten = counts.get("document_shards", (0, 0))
        markdown_carried, markdown_rewritten = counts.get("markdown_shards", (0, 0))
        report.update(base_commit=base_commit, shards_carried=carried,
                      shards_rewritten=rewritten, index_shards_carried=index_carried,
                      index_shards_rewritten=index_rewritten,
                      context_shards_carried=context_carried,
                      context_shards_rewritten=context_rewritten,
                      document_shards_carried=document_carried,
                      document_shards_rewritten=document_rewritten,
                      markdown_shards_carried=markdown_carried,
                      markdown_shards_rewritten=markdown_rewritten)
    return report


# --- reading a stored graph back (an incremental run's base, §3.4) ------------

#: The layers a graph document is rebuilt from, and the list each one fills.
#: Every edge is in `callees` exactly once (sharded by its caller's module),
#: so `callers`, the same edges by callee, is not read.
READ_LAYERS = {"symbols": "symbols", "callees": "call_edges", "tests": "symbol_test_map",
               "files": "files"}


def decode_shard(data: bytes) -> list[dict]:
    """A blob's rows: gzip, then one canonical JSON object per line."""
    rows = []
    for line in gzip.decompress(data).splitlines():
        if line.strip():
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("a shard line is not a JSON object")
            rows.append(row)
    return rows


def read_manifest(store: Store, *, tenant_id: str, repo_id: str, commit_sha: str,
                  manifest_digest: str | None = None) -> dict:
    """The commit's manifest, checked against the digest promotion recorded, when given."""
    if not _SHA.match(commit_sha or ""):
        raise ValueError("the commit to read is not a 40-hex commit sha")
    raw = store.get(manifest_key(tenant_id, repo_id, commit_sha))
    if manifest_digest is not None and digest_of(raw) != manifest_digest:
        raise ValueError(f"the manifest of {commit_sha} does not match the digest promotion "
                         "recorded for it; it was rewritten, so it is not read")
    manifest = json.loads(raw)
    referenced_blobs(manifest)
    for name, want in (("tenant_id", tenant_id), ("repo_id", repo_id),
                       ("commit_sha", commit_sha)):
        if manifest.get(name) != want:
            raise ValueError(f"the manifest at {commit_sha}'s path names another {name}")
    return manifest


def read_graph(store: Store, *, tenant_id: str, repo_id: str, commit_sha: str,
               manifest_digest: str | None = None,
               progress: Callable[[str], None] | None = None) -> dict:
    """The `swarm.repo-graph/v1` document a commit's shards hold.

    Every blob is checked against the digest its name is BEFORE it is
    decompressed, so a rewritten blob is refused, not read. `progress` is
    told each step as it ends, with the seconds since the read began: the
    worker records the last of them when the read runs out of its budget.
    """
    started = time.monotonic()

    def say(message: str) -> None:
        if progress is not None:
            progress(f"{message} in {time.monotonic() - started:.1f} s")

    manifest = read_manifest(store, tenant_id=tenant_id, repo_id=repo_id,
                             commit_sha=commit_sha, manifest_digest=manifest_digest)
    wanted: dict[str, list[str]] = {}
    for layer in READ_LAYERS:
        for entry in (manifest["shards"].get(layer) or {}).values():
            hexdigest = entry["blob"].split(":", 1)[1]
            wanted.setdefault(layer, []).append(hexdigest)
    # Format 3's layers; a format-2 manifest has none, and its graph is read
    # with those lists empty.
    for layer, entries in _index_shards(manifest).items():
        for entry in entries.values():
            wanted.setdefault("index:" + layer, []).append(entry["blob"].split(":", 1)[1])
    keys = sorted({blob_key(tenant_id, repo_id, h) for hs in wanted.values() for h in hs})
    stored = (manifest.get("bytes") or {}).get("stored")
    say(f"manifest of {commit_sha[:12]} read: {len(keys)} blobs to fetch of a graph "
        f"{stored} bytes stored")
    fetched = _get_many(store, keys,
                        lambda done, total: say(f"downloaded {done}/{total} blobs"))
    document: dict[str, Any] = {
        "schema": GRAPH_SCHEMA, "kind": manifest.get("kind"), "commit_sha": commit_sha,
        "branch": manifest.get("branch"), "base_sha": manifest.get("base_sha"),
        "languages": manifest.get("languages") or [],
        "truncated": list(manifest.get("truncated") or []),
        "extractor": manifest.get("extractor") or {},
    }
    if manifest_format(manifest) >= 3:
        document["term_stats"] = manifest.get("term_stats") or {}
    targets = [(layer, target) for layer, target in READ_LAYERS.items()]
    targets += [("index:" + layer, target) for layer, target in INDEX_LAYERS.items()]
    for layer, target in targets:
        rows: list[dict] = []
        for hexdigest in wanted.get(layer, []):
            data = fetched.get(blob_key(tenant_id, repo_id, hexdigest))
            if data is None or hashlib.sha256(data).hexdigest() != hexdigest:
                raise ValueError(f"blob {hexdigest} does not hold the bytes its name is the "
                                 "digest of; the graph is not read")
            rows.extend(decode_shard(data))
        document[target] = rows
    say(f"decoded {len(fetched)} blobs")
    document["symbols"].sort(key=lambda s: (str(s.get("path")), s.get("start_line") or 0,
                                            str(s.get("id"))))
    document["call_edges"].sort(key=lambda e: (str(e.get("from")), str(e.get("to")),
                                               str(e.get("kind"))))
    document["symbol_test_map"].sort(key=lambda t: (str(t.get("symbol")), str(t.get("test"))))
    document["files"].sort(key=lambda f: str(f.get("path")))
    for layer, target in INDEX_LAYERS.items():
        document[target].sort(key=_ORDER[layer])
    return document


def read_to_file(store: Store, *, tenant_id: str, repo_id: str, commit_sha: str,
                 manifest_digest: str | None, out: Path,
                 progress: Callable[[str], None] | None = None) -> dict:
    """`read`: the commit's graph document, written to `out`; the report it prints."""
    started = time.monotonic()
    graph = read_graph(store, tenant_id=tenant_id, repo_id=repo_id, commit_sha=commit_sha,
                       manifest_digest=manifest_digest, progress=progress)
    out.parent.mkdir(parents=True, exist_ok=True)
    data = canonical(graph) + b"\n"
    out.write_bytes(data)
    seconds = round(time.monotonic() - started, 1)
    if progress is not None:
        progress(f"wrote {len(data)} bytes in {seconds} s")
    return {"read": commit_sha, "symbols": len(graph["symbols"]),
            "call_edges": len(graph["call_edges"]), "files": len(graph["files"]),
            "communities": len(graph["communities"]), "bytes": len(data), "seconds": seconds}


def read_context(store: Store, *, tenant_id: str, repo_id: str, commit_sha: str,
                 layer: str, path: str | None = None,
                 manifest_digest: str | None = None) -> list[dict]:
    """A context layer's rows: every row, or those that reach `path`.

    For a path, the shards of its directory and each ancestor are read
    (`context_keys`), and `rules` keeps the rows `rule_reaches` says apply;
    the other per-path layers keep the rows naming the path itself. Each blob
    is checked against its name before it is decompressed, as `read_graph`
    does. A manifest without `context_shards` answers nothing.
    """
    if layer not in CONTEXT_LAYERS:
        raise ValueError(f"{layer!r} is not a context layer")
    manifest = read_manifest(store, tenant_id=tenant_id, repo_id=repo_id,
                             commit_sha=commit_sha, manifest_digest=manifest_digest)
    entries = _context_shards(manifest).get(layer) or {}
    keys = sorted(entries) if path is None or layer == "cannot_push" \
        else [k for k in context_keys(path) if k in entries]
    digests = [entries[k]["blob"].split(":", 1)[1] for k in keys]
    fetched = _get_many(store, [blob_key(tenant_id, repo_id, h) for h in digests])
    rows: list[dict] = []
    for hexdigest in digests:
        data = fetched.get(blob_key(tenant_id, repo_id, hexdigest))
        if data is None or hashlib.sha256(data).hexdigest() != hexdigest:
            raise ValueError(f"blob {hexdigest} does not hold the bytes its name is the "
                             "digest of; the context is not read")
        rows.extend(decode_shard(data))
    if path is None or layer == "cannot_push":
        return rows
    if layer == "rules":
        return [r for r in rows if rule_reaches(r, path)]
    name = "test" if layer in ("test_fixes", "test_runners") else "path"
    return [r for r in rows if r.get(name) == path]


def read_document(store: Store, *, tenant_id: str, repo_id: str, commit_sha: str,
                  section: str | None = None,
                  manifest_digest: str | None = None) -> dict[str, list[dict]]:
    """The repo-index document's sections a commit's `document` layer holds.

    Every section, or the one named, in the order it was written; a section
    with no rows is `[]`. A manifest without the layer, or one whose
    `document` says it is not available, answers `{}`. Each blob is checked
    against its name before it is decompressed, as `read_graph` does.
    """
    if section is not None and section not in DOCUMENT_SECTIONS:
        raise ValueError(f"{section!r} is not a section of the repo-index document")
    manifest = read_manifest(store, tenant_id=tenant_id, repo_id=repo_id,
                             commit_sha=commit_sha, manifest_digest=manifest_digest)
    meta = manifest.get("document")
    if not isinstance(meta, dict) or meta.get("available") is not True:
        return {}
    entries = _document_shards(manifest).get(DOCUMENT_LAYER) or {}
    names = [section] if section is not None else list(DOCUMENT_SECTIONS)
    digests = {name: entries[name]["blob"].split(":", 1)[1] for name in names if name in entries}
    fetched = _get_many(store, [blob_key(tenant_id, repo_id, h) for h in digests.values()])
    sections: dict[str, list[dict]] = {}
    for name in names:
        hexdigest = digests.get(name)
        if hexdigest is None:
            sections[name] = []
            continue
        data = fetched.get(blob_key(tenant_id, repo_id, hexdigest))
        if data is None or hashlib.sha256(data).hexdigest() != hexdigest:
            raise ValueError(f"blob {hexdigest} does not hold the bytes its name is the "
                             "digest of; the document is not read")
        sections[name] = decode_shard(data)
    return sections


class _Absent(Exception):
    """A markdown blob the store does not hold: the layer is unknown, not an error."""


def _markdown_rows(store: Store, manifest: dict, *, tenant_id: str, repo_id: str,
                   layer: str, path: str | None) -> list[dict]:
    """The rows of one markdown layer, or of those shards a reader of `path` reads.

    Raises `_Absent` for a layer the manifest does not hold or a blob the
    store does not, and ValueError for a blob that is not the bytes its name
    is the digest of.
    """
    meta = manifest.get("markdown")
    if not isinstance(meta, dict) or meta.get("available") is not True \
            or meta.get("version") != MARKDOWN_VERSION:
        # A version newer than this reader knows is the layer being absent.
        raise _Absent("the manifest holds no markdown layer this reader knows")
    entries = _markdown_shards(manifest).get(layer) or {}
    # A key's parts (`<key>`, `<key>#2`, ...) are read as its one shard.
    parts = shard_parts(entries)
    keys = [name for key in (parts if path is None else [module_of(path)])
            for name in parts.get(key, [])]
    digests = [entries[k]["blob"].split(":", 1)[1] for k in keys]
    try:
        fetched = _get_many(store, [blob_key(tenant_id, repo_id, h) for h in digests])
    except StoreError as exc:
        raise _Absent(str(exc)) from None
    rows: list[dict] = []
    for hexdigest in digests:
        data = fetched.get(blob_key(tenant_id, repo_id, hexdigest))
        if data is None:
            raise _Absent(f"blob {hexdigest} is not in the store")
        if hashlib.sha256(data).hexdigest() != hexdigest:
            raise ValueError(f"blob {hexdigest} does not hold the bytes its name is the "
                             "digest of; the markdown layer is not read")
        rows.extend(decode_shard(data))
    if path is None:
        return rows
    if layer == "sections":
        return [r for r in rows if r.get("path") == path]
    name = "to" if layer == "doc_edges" else "from"
    return [r for r in rows if str(r.get(name)) == path
            or str(r.get(name)).startswith(path + "#")]


def read_markdown(store: Store, *, tenant_id: str, repo_id: str, commit_sha: str,
                  layer: str, path: str | None = None,
                  manifest_digest: str | None = None) -> list[dict]:
    """A document layer's rows (docs/design/document-layer.md): every row, or a path's.

    For a path, the shard of its directory (`module_of`), every part of it,
    is read, and keeps
    the sections of that doc (`sections`), the edges into the path or a
    section or symbol of it (`doc_edges`), or the edges out of it (`doc_out`).
    Every blob is checked against its name before it is decompressed, as
    `read_document` does, and one that is not its bytes raises. A manifest
    without the layer, one whose `markdown` says it is not available or is a
    version newer than this reader, or a blob the store no longer holds (an
    older image's sweep deletes a layer it does not know) answers `[]`: the
    layer is unknown, never an error that fails the answer.
    """
    if layer not in MARKDOWN_LAYERS:
        raise ValueError(f"{layer!r} is not a markdown layer")
    manifest = read_manifest(store, tenant_id=tenant_id, repo_id=repo_id,
                             commit_sha=commit_sha, manifest_digest=manifest_digest)
    try:
        return _markdown_rows(store, manifest, tenant_id=tenant_id, repo_id=repo_id,
                              layer=layer, path=path)
    except _Absent:
        return []


def manifest_format(manifest: dict) -> int:
    """The shard format a manifest was written in: 2 when it does not say."""
    value = manifest.get("format_version")
    return value if isinstance(value, int) and not isinstance(value, bool) else 2


def _index_shards(manifest: dict) -> dict[str, dict]:
    """Format 3's layers, checked; `{}` for a format-2 manifest."""
    table = manifest.get("index_shards")
    if table is None:
        return {}
    if not isinstance(table, dict):
        raise ValueError("the manifest's index_shards is not an object")
    for layer, entries in table.items():
        if layer not in INDEX_LAYERS or not isinstance(entries, dict):
            raise ValueError(f"the manifest names an unknown index layer {layer!r}")
    return table


def _context_shards(manifest: dict) -> dict[str, dict]:
    """The context layers (lane CTXQ-H), checked; `{}` for a manifest without them."""
    table = manifest.get("context_shards")
    if table is None:
        return {}
    if not isinstance(table, dict):
        raise ValueError("the manifest's context_shards is not an object")
    for layer, entries in table.items():
        if layer not in CONTEXT_LAYERS or not isinstance(entries, dict):
            raise ValueError(f"the manifest names an unknown context layer {layer!r}")
    return table


def _document_shards(manifest: dict) -> dict[str, dict]:
    """The document layer (lane GS-INDEXDOC), checked; `{}` for a manifest without it."""
    table = manifest.get("document_shards")
    if table is None:
        return {}
    if not isinstance(table, dict):
        raise ValueError("the manifest's document_shards is not an object")
    for layer, entries in table.items():
        if layer != DOCUMENT_LAYER or not isinstance(entries, dict):
            raise ValueError(f"the manifest names an unknown document layer {layer!r}")
    return table


def _markdown_shards(manifest: dict) -> dict[str, dict]:
    """The document layer (docs/design/document-layer.md), checked; `{}` without it.

    Its own key and checker, NOT `document_shards`: that checker refuses any
    layer but `document`, so an image from before this layer would refuse
    every new manifest in `referenced_blobs`, and its sweep would stop.
    """
    table = manifest.get("markdown_shards")
    if table is None:
        return {}
    if not isinstance(table, dict):
        raise ValueError("the manifest's markdown_shards is not an object")
    for layer, entries in table.items():
        if layer not in MARKDOWN_LAYERS or not isinstance(entries, dict):
            raise ValueError(f"the manifest names an unknown markdown layer {layer!r}")
        if layer == "overview":
            for key in entries:
                if not isinstance(key, str) or not OVERVIEW_KEY.match(key):
                    raise ValueError(f"the manifest names an overview page key {key!r} "
                                     "that is neither the map's nor a community id")
    return table


def _own_key_shards(manifest: dict, key: str, only: str) -> dict[str, dict]:
    """The table of a layer stored under a key of its own (`TERMS_KEY`,
    `NAMES_KEY`), checked; `{}` for a manifest without it."""
    table = manifest.get(key)
    if table is None:
        return {}
    if not isinstance(table, dict):
        raise ValueError(f"the manifest's {key} is not an object")
    for layer, entries in table.items():
        if layer != only or not isinstance(entries, dict):
            raise ValueError(f"the manifest names an unknown layer {layer!r} under {key}")
    return table


def _extractor_caps(**names: str) -> dict[str, int]:
    """{manifest field: the extractor's constant of that name}, the caps a layer's
    rows were chosen under; `{}` when the extractor is not beside this file."""
    try:
        markdown = _markdown_module()
        return {field: int(getattr(markdown, name)) for field, name in names.items()}
    except (OSError, ImportError, AttributeError, TypeError, ValueError):
        return {}


# --- the sweep ----------------------------------------------------------------

def referenced_blobs(manifest: dict) -> set[str]:
    """Every blob hex digest a manifest names. Raises ValueError on a malformed one."""
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        raise ValueError(f"not a {MANIFEST_SCHEMA} manifest")
    shards = manifest.get("shards")
    if not isinstance(shards, dict):
        raise ValueError("the manifest has no shards")
    found: set[str] = set()
    # The sweep deletes what no manifest names: an index, context, document or
    # markdown layer's blob left out here would be deleted under a live manifest.
    for layer in [*shards.values(), *_index_shards(manifest).values(),
                  *_context_shards(manifest).values(), *_document_shards(manifest).values(),
                  *_markdown_shards(manifest).values(),
                  *_own_key_shards(manifest, TERMS_KEY, TERMS_LAYER).values(),
                  *_own_key_shards(manifest, NAMES_KEY, NAMES_LAYER).values()]:
        if not isinstance(layer, dict):
            raise ValueError("a manifest layer is not an object")
        for entry in layer.values():
            blob = entry.get("blob") if isinstance(entry, dict) else None
            if not isinstance(blob, str) or not re.match(r"^sha256:[0-9a-f]{64}$", blob):
                raise ValueError("a manifest shard names no sha256 blob")
            found.add(blob.split(":", 1)[1])
    return found


def _delete_many(store: Store, keys: list[str]) -> None:
    """One batched delete when the store has one (`GcsStore.delete_many`), else one by one."""
    if not keys:
        return
    many = getattr(store, "delete_many", None)
    if many is not None:
        many(keys)
        return
    for key in sorted(keys):
        store.delete(key)


def _commit_in(key: str, prefix: str, name: str) -> str | None:
    """The commit of `<prefix><commit_sha>/<name>`, or None for any other key."""
    if not key.startswith(prefix):
        return None
    commit, _, rest = key[len(prefix):].partition("/")
    return commit if rest == name and _SHA.match(commit) else None


def check_keep(commits: Iterable[str]) -> frozenset[str]:
    """`--keep-commit` values, each a 40-hex sha. Raises ValueError on any other."""
    kept = frozenset(commits)
    for commit in kept:
        if not _SHA.match(commit or ""):
            raise ValueError(f"--keep-commit {commit!r} is not a 40-hex commit sha")
    return kept


def _list_sized(store: Store, prefix: str) -> list[tuple[str, datetime | None, int | None]]:
    """(key, created, size) under `prefix`, only keys that ARE under it; a
    store that cannot say sizes gives None for each."""
    sized = getattr(store, "list_sized", None)
    rows = sized(prefix) if callable(sized) else \
        [(key, created, None) for key, created in store.list(prefix)]
    return [row for row in rows if isinstance(row[0], str) and row[0].startswith(prefix)]


def _total(sizes: Iterable[int | None]) -> int | None:
    """The sum, or None when any size is unknown: a total that leaves objects out
    would under-state what is held."""
    total = 0
    for size in sizes:
        if size is None:
            return None
        total += size
    return total


def _read_references(store: Store, keys: list[str]) -> tuple[set[str], str | None]:
    """Every blob the manifests at `keys` name, read SWEEP_READ_PROCESSES at a
    time, or (empty, why) for the first in key order that cannot be read."""
    def read(key: str) -> set[str] | Exception:
        try:
            return referenced_blobs(json.loads(store.get(key).decode("utf-8")))
        except (StoreError, ValueError, UnicodeDecodeError) as exc:
            return exc

    if not keys:
        return set(), None
    with ThreadPoolExecutor(max_workers=min(SWEEP_READ_PROCESSES, len(keys))) as pool:
        results = list(pool.map(read, keys))
    referenced: set[str] = set()
    for key, found in zip(keys, results):
        if isinstance(found, Exception):
            return set(), (f"{key} could not be read ({found}); a manifest the sweep "
                           "cannot read is references it cannot see")
        referenced |= found
    return referenced, None


def sweep(store: Store, *, tenant_id: str, repo_id: str, now: datetime | None = None,
          grace: timedelta = SWEEP_GRACE, keep: Iterable[str] | None = None,
          max_deletes: int = MAX_SWEEP_DELETES) -> dict:
    """Retire what no kept version names, then delete the blobs no manifest names.

    `keep` is the set of commits whose index versions swarm-api still holds
    (the repository's `keep_versions`, the promoted one and the run's own),
    which swarm-api names in the index task's signed prompt and the worker
    passes as `--keep-commit`. With it, every manifest and every index copy of
    a commit NOT in `keep` and older than `grace` is deleted first, and its
    references stop counting. Without it (None) no manifest or index copy is
    deleted: what the sweep did before lane IX3, and what a run given no keep
    set gets.

    Blobs: deleted only when no remaining manifest names them and older than
    `grace`. Deletes nothing at all, and says why in `refused`, if any
    manifest it keeps cannot be read. At most `max_deletes` objects go per
    sweep; a retired manifest past the bound is kept for the next sweep and
    its references still count, so the bound can only delay a deletion.

    Only keys under `tenants/<tenant_id>/repos/<repo_id>/` are listed and
    deleted, whatever the store's listing answers (invariant 9). The report
    says, besides the counts above, what was held before (`held_before`:
    copies -- manifests -- and bytes), what was deleted (`deleted_copies`,
    `deleted_bytes`) and what is held after (`held_copies`, `held_bytes`);
    a byte total is None when the store gave any object no size.
    """
    now = now or datetime.now(timezone.utc)
    kept = None if keep is None else check_keep(keep)
    root = graph_root(tenant_id, repo_id)
    blob_prefix = f"{root}/blobs/"
    index_prefix = f"{repo_root(tenant_id, repo_id)}/index/"

    def old(created: datetime | None) -> bool:
        return created is not None and now - created >= grace

    sizes: dict[str, int | None] = {}
    retire: list[str] = []
    readable: list[str] = []
    for key, created, size in _list_sized(store, f"{root}/"):
        sizes[key] = size
        if key.startswith(blob_prefix) or not key.endswith("/manifest.json"):
            continue
        commit = _commit_in(key, f"{root}/", "manifest.json")
        if kept is not None and commit is not None and commit not in kept and old(created):
            retire.append(key)
        else:
            readable.append(key)
    retire_index: list[str] = []
    kept_indexes = 0
    for key, created, size in _list_sized(store, index_prefix):
        sizes[key] = size
        commit = _commit_in(key, index_prefix, INDEX_NAME)
        if kept is None or commit is None:
            continue
        if commit in kept or not old(created):
            kept_indexes += 1
        else:
            retire_index.append(key)
    copies_before = len(readable) + len(retire)
    bytes_before = _total(sizes.values())
    budget = max(0, max_deletes)
    retiring = retire[:budget]
    readable += retire[budget:]
    budget -= len(retiring)
    retiring_index = retire_index[:budget]
    budget -= len(retiring_index)
    truncated = len(retiring) < len(retire) or len(retiring_index) < len(retire_index)
    report = {"manifests": len(readable), "retired_manifests": 0, "retired_indexes": 0,
              "kept_indexes": kept_indexes, "deleted": 0, "kept_referenced": 0,
              "kept_young": 0, "truncated": truncated, "refused": None,
              "kept_commits": len(kept) if kept is not None else 0,
              "held_before": {"copies": copies_before, "bytes": bytes_before},
              "deleted_copies": 0, "deleted_bytes": 0,
              "held_copies": copies_before, "held_bytes": bytes_before}
    deleted: list[str] = []

    def settle() -> dict:
        gone = _total(sizes.get(key) for key in deleted)
        report["deleted_copies"] = report["retired_manifests"]
        report["deleted_bytes"] = gone
        report["held_copies"] = copies_before - report["retired_manifests"]
        report["held_bytes"] = None if bytes_before is None or gone is None \
            else bytes_before - gone
        return report

    # Every manifest that stays is read BEFORE anything is deleted.
    referenced, refused = _read_references(store, readable)
    if refused is not None:
        report["refused"] = refused
        return settle()
    try:
        _delete_many(store, retiring + retiring_index)
    except StoreError as exc:
        report["refused"] = (f"retiring {len(retiring)} manifests and {len(retiring_index)} "
                             f"index copies failed ({exc}); no blob was swept")
        return settle()
    deleted += retiring + retiring_index
    report["retired_manifests"] = len(retiring)
    report["retired_indexes"] = len(retiring_index)
    doomed: list[str] = []
    for key, created, size in _list_sized(store, blob_prefix):
        sizes.setdefault(key, size)
        match = _BLOB_NAME.match(key[len(blob_prefix):])
        if match is None:
            continue
        if match.group(1) in referenced:
            report["kept_referenced"] += 1
            continue
        if not old(created):
            report["kept_young"] += 1
            continue
        if len(doomed) >= budget:
            report["truncated"] = True
            continue
        doomed.append(key)
    try:
        _delete_many(store, doomed)
    except StoreError as exc:
        report["refused"] = f"deleting {len(doomed)} unreferenced blobs failed ({exc})"
        return settle()
    deleted += doomed
    report["deleted"] = len(doomed)
    return settle()


# --- the CLI ------------------------------------------------------------------

def _sibling(name: str) -> Any:
    """A module installed beside this file.

    Loaded by path: the image runs this file as `python3.11 -I`, which puts
    no script directory on `sys.path`.
    """
    loaded = sys.modules.get(name)
    if loaded is not None:
        return loaded
    path = Path(__file__).resolve().with_name(name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None or not path.is_file():
        raise OSError(f"{path.name} is not installed beside the writer")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _history_module() -> Any:
    """repo_index_history, from beside this file."""
    return _sibling(HISTORY_MODULE)


def _markdown_module() -> Any:
    """repo_index_markdown (the document layer's extractor), from beside this file."""
    return _sibling(MARKDOWN_MODULE)


def _overview_module() -> Any:
    """repo_index_overview (the document layer's map and pages), from beside this file."""
    return _sibling(OVERVIEW_MODULE)


class _Tree(Mapping):
    """{path: bytes or None} over every tracked path, read when asked, never held.

    The extractor takes the whole tree as a mapping; this one reads a file
    each time it is looked up, so a pass holds one file at a time. A path
    `read` is not given (`wanted` says no) is tracked but not read: it still
    counts for link and path resolution.
    """

    def __init__(self, paths: list[str], read: Callable[[str], bytes | None],
                 wanted: Callable[[str], bool]) -> None:
        self._paths = paths
        self._set = set(paths)
        self._read = read
        self._wanted = wanted

    def __getitem__(self, path: str) -> bytes | None:
        if path not in self._set:
            raise KeyError(path)
        return self._read(path) if self._wanted(path) else None

    def __iter__(self) -> Iterator[str]:
        return iter(self._paths)

    def __len__(self) -> int:
        return len(self._paths)


def _source_edge(edge: dict) -> bool:
    """An edge from code that names a doc, not from a section."""
    return edge.get("kind") in ("names_doc", "names_section")


def _full_reason(base: Any, paths: list[str], blobs: dict[str, str]
                 ) -> tuple[str | None, set[str], set[str], set[str]]:
    """(why the layer is rebuilt in full or None, added, deleted, modified paths)."""
    none: tuple[set[str], set[str], set[str]] = (set(), set(), set())
    if base is None:
        return "no base was given", *none
    if not isinstance(base, dict) or base.get("version") != MARKDOWN_VERSION:
        version = base.get("version") if isinstance(base, dict) else None
        return (f"the base's markdown version {version!r} is not {MARKDOWN_VERSION}",
                *none)
    if base.get("available") is not True:
        return "the base has no markdown layer", *none
    if base.get("truncated"):
        return "the base's markdown layer was cut, so it cannot be carried", *none
    base_blobs = base.get("blobs")
    if not isinstance(base.get("sections"), list) or not isinstance(base.get("edges"), list) \
            or not isinstance(base_blobs, dict):
        return "the base's markdown rows could not be read", *none
    if not all(blobs.get(path) for path in paths) or not all(base_blobs.values()):
        return "a file has no blob id to compare with the base's", *none
    added = set(paths) - set(base_blobs)
    deleted = set(base_blobs) - set(paths)
    modified = {path for path in set(paths) & set(base_blobs)
                if blobs[path] != base_blobs[path]}
    changed = len(added) + len(deleted) + len(modified)
    if changed >= MAX_INCREMENTAL_CHANGES:
        return (f"{changed} files changed, at least the {MAX_INCREMENTAL_CHANGES} an "
                "incremental run takes"), *none
    return None, added, deleted, modified


def markdown_rows(read: Callable[[str], bytes | None], paths: Iterable[str], *,
                  symbols: Iterable[str], blobs: dict[str, str] | None = None,
                  base: dict | None = None,
                  withhold: Callable[[str], bool] | None = None) -> dict:
    """{"rows": {"sections", "edges", "terms", "names"}, "meta"} of the tracked
    tree, for `build(markdown=)`.

    `read(path)` gives a tracked file's bytes (None: not read, a symlink);
    `paths` is every tracked path; `symbols` the graph's symbol ids; `blobs`
    each path's git blob id; `base` is `base_markdown`'s answer for the run's
    base, or None. The rows are `repo_index_markdown.extract`'s.

    INCREMENTAL (docs/design/document-layer.md, "Incremental rebuild"). The
    Markdown is sectioned and its edges resolved again on every run, the way
    `mine_context` mines the rules layer again: it is the cheap half (the
    design's estimate is under 10 s for this repository's 282 docs), and it is
    the only way a link into a renamed heading, a path or a symbol that came
    or went, or a basename that turned ambiguous is re-resolved in every doc
    that names it, without a list of which docs those are. An unchanged doc
    gives the same rows, so its shards carry by content address; a changed one
    replaces its rows; a deleted one's are gone, and every edge into it with
    them. The code-names-doc scan, the other half, reads every tracked text
    file, so with a usable base it reads only the files that can have changed
    their answer -- a changed or added file, one whose base edges point into a
    doc that changed or went, and one whose text holds the basename of a doc
    that was added -- and carries the base's edges of every other file. With
    no usable base, a base of another `markdown.version` or one that was cut,
    or `MAX_INCREMENTAL_CHANGES` or more changed files, it is all rebuilt.

    A section id that disappeared from a changed doc while a new id in the
    same file has its digest gets that new row's `renamed_from`, so a pointer
    held across one index version can still be followed once.
    """
    markdown = _markdown_module()
    paths = sorted({str(p) for p in paths if p})
    blobs = dict(blobs or {})
    symbol_ids = sorted({str(s) for s in symbols})
    reason, added, deleted, modified = _full_reason(base, paths, blobs)

    def is_doc(path: str) -> bool:
        return path.lower().endswith(markdown.DOC_SUFFIXES)

    rescan: set[str] = set()
    carried: list[dict] = []
    if reason is None and base is not None:
        changed_docs = {p for p in added | deleted | modified if is_doc(p)}
        base_edges = [e for e in base["edges"] if isinstance(e, dict) and _source_edge(e)]
        rescan = {p for p in added | modified if not is_doc(p)}
        rescan |= {str(e.get("from")) for e in base_edges
                   if str(e.get("to")).split("#", 1)[0] in changed_docs}
        names = {posixpath.basename(p).encode("utf-8") for p in added if is_doc(p)}
        if names:
            for path in paths:
                if is_doc(path) or path in rescan:
                    continue
                data = read(path)
                if data is not None and any(name in data for name in names):
                    rescan.add(path)
        present = set(paths)
        carried = [e for e in base_edges if str(e.get("from")) not in rescan
                   and str(e.get("from")) in present]

    def wanted(path: str) -> bool:
        return reason is not None or is_doc(path) or path in rescan

    result = markdown.extract(_Tree(paths, read, wanted), symbols=symbol_ids,
                              withhold=withhold)
    edges = result["edges"]
    if reason is None:
        merged = {markdown._edge_key(e): e for e in [*edges, *carried]}
        edges = [merged[key] for key in sorted(merged)]
        if len(edges) > markdown.MAX_EDGES or set(result["truncated"]) & {
                "markdown:files", "markdown:sections", "markdown:edges"}:
            # A cut that depends on the whole tree is only right when the whole
            # tree was read.
            full = markdown_rows(read, paths, symbols=symbol_ids, blobs=blobs, base=None,
                                 withhold=withhold)
            full["meta"]["full_reason"] = "the rows were cut, so the whole tree is read"
            return full
    sections = result["sections"]
    stability = None
    if reason is None and base is not None:
        before = {str(r.get("id")): r for r in base["sections"] if isinstance(r, dict)}
        now = {str(r["id"]) for r in sections}
        stability = round(len(set(before) & now) / len(before), 4) if before else None
        gone = {(str(r.get("path")), str(r.get("digest"))): i for i, r in before.items()
                if i not in now}
        for row in sections:
            old = gone.get((row["path"], row["digest"]))
            if old is not None and row["id"] not in before:
                row["renamed_from"] = old
    return {"rows": {"sections": sections, "edges": edges,
                     "terms": list(result.get("terms") or []),
                     "names": list(result.get("names") or [])},
            "meta": {"available": True, "reason": None,
                     "rebuilt": "full" if reason is not None else "incremental",
                     "full_reason": reason, "stability": stability,
                     "truncated": list(result["truncated"]),
                     "dropped": dict(result["dropped"])}}


def base_markdown(store: Store, *, tenant_id: str, repo_id: str, base_commit: str
                  ) -> dict | None:
    """What `markdown_rows` builds on from a base commit's manifest, or None.

    The base's `markdown` block, its sections, its edges (from `doc_out`) and
    each file's blob id (from its `files` layer). Any blob that cannot be read
    is None, and the layer is rebuilt in full: carrying half a base would
    silently drop the other half's edges.
    """
    try:
        manifest = read_manifest(store, tenant_id=tenant_id, repo_id=repo_id,
                                 commit_sha=base_commit)
        meta = manifest.get("markdown")
        if not isinstance(meta, dict):
            return None
        rows = {layer: _markdown_rows(store, manifest, tenant_id=tenant_id, repo_id=repo_id,
                                      layer=layer, path=None)
                for layer in ("sections", "doc_out")}
        digests = [entry["blob"].split(":", 1)[1]
                   for entry in (manifest["shards"].get("files") or {}).values()]
        fetched = _get_many(store, [blob_key(tenant_id, repo_id, h) for h in digests])
        files: dict[str, str] = {}
        for hexdigest in digests:
            data = fetched.get(blob_key(tenant_id, repo_id, hexdigest))
            if data is None or hashlib.sha256(data).hexdigest() != hexdigest:
                return None
            for row in decode_shard(data):
                files[str(row.get("path"))] = str(row.get("blob") or "")
    except (StoreError, ValueError, KeyError, TypeError, AttributeError, _Absent):
        return None
    return {"version": meta.get("version"), "available": meta.get("available"),
            "truncated": list(meta.get("truncated") or []), "sections": rows["sections"],
            "edges": rows["doc_out"], "blobs": files}


def _withhold() -> Callable[[str], bool] | None:
    """The shared redaction rules' check, when this interpreter has them.

    `swarm_redaction` is not installed in the indexer image today, and
    without a check the extractor stores every lead empty: an unchecked lead
    never leaves it (repo_index_markdown, `lead`).
    """
    try:
        rules = importlib.import_module("swarm_redaction.rules")
    except ImportError:
        return None
    redact: Any = getattr(rules, "redact", None)
    if not callable(redact):
        return None
    return lambda text: getattr(redact(text), "count", 1) > 0


def mine_markdown(repo: Path, document: dict, *, base: dict | None = None) -> dict:
    """The document layer of the clone at `repo`, or why there is none.

    Never raises, as `mine_context`: a failed pass leaves `markdown.available`
    false with its reason and the graph is written exactly as before.
    """
    if not repo.is_dir():
        return {"rows": {}, "meta": {"available": False,
                                     "reason": f"no clone at {repo}; the document layer is "
                                               "not known"}}
    rows = [row for row in document.get("files") or [] if isinstance(row, dict)]
    paths = [str(row.get("path")) for row in rows if row.get("path")]
    blobs = {str(row.get("path")): str(row.get("blob") or "") for row in rows}
    try:
        markdown = _markdown_module()
        limit = markdown.MAX_SOURCE_BYTES
        root = repo.resolve()

        def read(path: str) -> bytes | None:
            full = root / path
            try:
                if full.is_symlink() or not full.is_file():
                    return None
                if not path.lower().endswith(markdown.DOC_SUFFIXES) \
                        and full.stat().st_size > limit:
                    return None  # the scan reads text files of at most MAX_SOURCE_BYTES
                return full.read_bytes()
            except OSError:
                return None

        return markdown_rows(read, paths, symbols=[str(s.get("id")) for s in
                                                   document.get("symbols") or []
                                                   if isinstance(s, dict)],
                             blobs=blobs, base=base, withhold=_withhold())
    except (OSError, ImportError, LookupError, ValueError, TypeError, AttributeError,
            RecursionError, StoreError) as exc:
        # A document layer is never worth the graph.
        return {"rows": {}, "meta": {"available": False,
                                     "reason": f"the document layer failed: "
                                               f"{type(exc).__name__}"}}


def mine_context(repo: Path, document: dict) -> dict:
    """The history and rules layers of the clone at `repo`, or why there are none.

    Never raises: the graph is written whatever happens here, and the
    manifest's `context` says what did.
    """
    if not repo.is_dir():
        return {"layers": {}, "meta": {"available": False,
                                       "reason": f"no clone at {repo}; history and rules "
                                                 "are not known"}}
    try:
        return _history_module().build_context(repo, commit_sha=document["commit_sha"],
                                               files=document.get("files") or [])
    except Exception as exc:  # noqa: BLE001 -- a context layer is never worth the graph
        return {"layers": {}, "meta": {"available": False,
                                       "reason": f"mining the clone failed: "
                                                 f"{type(exc).__name__}"}}


def self_test() -> int:
    """Shard and sweep a two-symbol graph in a scratch directory."""
    commit = hashlib.sha1(b"self-test").hexdigest()
    document = {
        "schema": GRAPH_SCHEMA, "kind": "full", "commit_sha": commit, "branch": "main",
        "base_sha": None, "languages": [], "truncated": [], "extractor": {},
        "symbols": [{"id": "a/b.py#f", "path": "a/b.py", "start_line": 1},
                    {"id": "c.py#g", "path": "c.py", "start_line": 1}],
        "call_edges": [{"from": "a/b.py#f", "to": "c.py#g", "kind": "call",
                        "confidence": 0.6}],
        "symbol_test_map": [], "files": [{"path": "a/b.py"}, {"path": "c.py"}],
        "terms": [{"term": "self", "postings": {"a/b.py": [["f", 1, 1]]}}],
        "term_stats": {"documents": 2, "average_length": 1.0, "k1": BM25_K1, "b": BM25_B,
                       "tokenizer": TOKENIZER_VERSION},
    }
    with tempfile.TemporaryDirectory(prefix="repo-graph-self-test-") as scratch:
        # The history module mines a two-file checkout: it is installed, and a
        # doc naming a path is a rule the sweep keeps.
        checkout = Path(scratch) / "repo"
        (checkout / "a").mkdir(parents=True)
        (checkout / "a" / "b.py").write_text("def f():\n    return 1\n")
        (checkout / "README.md").write_text("Start at `a/b.py`.\n")
        context = mine_context(checkout, {**document, "files": [
            {"path": "a/b.py"}, {"path": "README.md"}]})
        # The document layer's extractor is installed too: the README's
        # section names a/b.py.
        markdown = mine_markdown(checkout, {**document, "files": [
            {"path": "a/b.py"}, {"path": "README.md"}]})
        store = LocalStore(str(Path(scratch) / "store"))
        index = {"schema": INDEX_SCHEMA, "commit_sha": commit,
                 "notes": [{"text": "c.py is the entry", "source": "README.md"}]}
        first = write_graph(document, store, tenant_id="t", repo_id="r", context=context,
                            index=index, markdown=markdown)
        second = write_graph(document, store, tenant_id="t", repo_id="r", context=context,
                             index=index, markdown=markdown)
        swept = sweep(store, tenant_id="t", repo_id="r", grace=timedelta(0))
        back = read_graph(store, tenant_id="t", repo_id="r", commit_sha=commit)
        rules = read_context(store, tenant_id="t", repo_id="r", commit_sha=commit,
                             layer="rules", path="a/b.py")
        notes = read_document(store, tenant_id="t", repo_id="r", commit_sha=commit,
                              section="notes")
        named = read_markdown(store, tenant_id="t", repo_id="r", commit_sha=commit,
                              layer="doc_edges", path="a/b.py")
        # The overview's renderer is installed too: the README's section gives
        # the map something to say, so a missing module fails the build.
        pages = {row.get("page") for row in read_markdown(
            store, tenant_id="t", repo_id="r", commit_sha=commit, layer="overview")}
    if (notes != {"notes": index["notes"]} or first["manifest_digest"] != second["manifest_digest"] or second["blobs_written"]
            or swept["deleted"] or swept["refused"] or back["terms"] != document["terms"]
            or [r.get("source") for r in rules] != ["README.md"]
            or [e.get("from") for e in named] != ["README.md#"] or pages != {WHOLE}):
        print("repo-graph self-test: failed", file=sys.stderr)
        return 1
    print("repo-graph self-test: ok")
    return 0


#: Where the step's own configuration is read: PID 1's environment. Dispatch
#: sets `TENANT_ID` and `ARTIFACT_BUCKET` on the worker's container
#: (scheduler/dispatch.py `worker_env`), where no caller can reach them; the
#: agent this tool runs under gets an allowlisted environment without either
#: (runners/cliagent.py), and can set its own environment to anything, but not
#: PID 1's, which every process of the container can read (hardening.py, "what
#: it does not cover"). The process's own environment is the fallback, for a
#: run outside a worker.
CONTAINER_ENVIRON = Path("/proc/1/environ")
TENANT_ENV = "TENANT_ID"
BUCKET_ENV = "ARTIFACT_BUCKET"


def configuration(name: str) -> str | None:
    """`name` from the container's configuration, else this process's; None when neither has it."""
    try:
        raw = CONTAINER_ENVIRON.read_bytes()
    except OSError:
        raw = b""
    for entry in raw.split(b"\0"):
        key, sep, value = entry.partition(b"=")
        if sep and key.decode("utf-8", "replace") == name:
            text = value.decode("utf-8", "replace").strip()
            if text:
                return text
    return os.environ.get(name, "").strip() or None


def resolve_target(*, tenant: str | None, store: str | None, repo_id: str,
                   destination: str | None) -> tuple[str, str]:
    """(tenant, store spec) for one run, from the step's configuration.

    The indexer prompt names the repo_id and the destination; the tenant and
    the bucket are this step's own. A `--tenant` or `gs://` `--store` the
    configuration contradicts is refused, not preferred: the writer writes
    only under its own tenant's prefix (invariant 9), in its own bucket. A
    local `--store` is a directory standing in for the bucket and is allowed.
    A `--destination` must be exactly the registration's graph prefix under
    that tenant; anything else is outside it and refused before anything is
    read or written.
    """
    configured = configuration(TENANT_ENV)
    if tenant and configured and tenant != configured:
        raise ValueError(f"--tenant {tenant!r} is not this step's tenant; the configuration "
                         f"names another")
    tenant = configured or tenant
    if not tenant:
        raise ValueError(f"no tenant: {TENANT_ENV} is not in this step's configuration and "
                         "--tenant was not given")
    bucket = configuration(BUCKET_ENV)
    if store is None:
        if not bucket:
            raise ValueError(f"no store: {BUCKET_ENV} is not in this step's configuration and "
                             "--store was not given")
        store = f"gs://{bucket}"
    elif store.startswith("gs://") and bucket and store[len("gs://"):].rstrip("/") != bucket:
        raise ValueError(f"--store {store} is not this step's bucket; the configuration names "
                         "another")
    if destination is not None:
        expected = graph_root(tenant, repo_id)
        if destination.strip().rstrip("/") != expected:
            raise ValueError(f"--destination {destination!r} is outside this step's tenant "
                             f"prefix for {repo_id!r}: it must be {expected}")
    return tenant, store


# --- the answer latency measurement (graph-answer-cache.md §1.2, archived issue 1840) -------
#
# Opt-in per run (`--measure-latency-hours N`), at most once per N hours per
# registration. After the manifest is written the indexer still holds every
# blob it built in memory: it stages them as a snapshot directory and runs the
# CI gate's own battery over it (`agent_worker.graphmcp.battery`, shared with
# `test_graphmcp_budgets.py`), which asks its questions of a FRESH
# `python -m agent_worker.graphmcp` on stdio, cold, the way the agent's CLI
# runs it, and times a fixed reference workload after each answer, so a busy
# node can be told apart from a slower product (the CI gate's
# `P95_BUDGET_RATIO` relies on the same). The battery is one module, so this
# report's ratio and the CI gate's are the same measurement.
#
# The battery runs as a child process, not imported: this writer runs on the
# image's system interpreter in isolated mode (`swarm-repo-graph`), and
# `agent_worker` is installed only in the base image's venv
# (`BATTERY_PYTHON`).
#
# The result goes to `graph/<sha>/latency.json`, beside the manifest and NOT
# named in it: a manifest digest that depended on a timing would change on
# every re-index of one commit and churn every answer-cache key (§1.2, step 4).
# A measurement that fails is reported and never fails the write: the report
# measures the index and must never gate it.

LATENCY_FILE = "latency.json"
LATENCY_SCHEMA = "swarm.repo-graph-latency/v1"
#: Three runs; the reader takes the median run by p95 (swarm_api.graphreports).
LATENCY_RUNS = 3
#: The slowest answers each run names.
LATENCY_SLOWEST = 5
#: The battery's module, run with `-m`.
BATTERY_MODULE = "agent_worker.graphmcp.battery"
#: agent-runtime-base's venv, where `agent_worker` is installed
#: (images/agent-runtime-base/Dockerfile); used when this interpreter cannot
#: import it, as the indexer image's `swarm-repo-graph` cannot.
BATTERY_PYTHON = "/opt/venv/bin/python"
#: The whole battery's limit: three runs of 96 answers take seconds to tens of
#: seconds on a large snapshot, so ten minutes is a hung server, not a slow
#: one, and a hung server must not hold the write.
LATENCY_TIMEOUT_S = 600


def latency_key(tenant_id: str, repo_id: str, commit_sha: str) -> str:
    return f"{graph_root(tenant_id, repo_id)}/{commit_sha}/{LATENCY_FILE}"


def battery_python() -> str:
    """This interpreter when it can import `agent_worker`, else the base's venv."""
    return sys.executable if importlib.util.find_spec("agent_worker") else BATTERY_PYTHON


def measure_latency(manifest: bytes, blobs: dict[str, bytes], document: dict, *,
                    runs: int = LATENCY_RUNS, cpu_limit: float | None = None,
                    run: Callable[..., Any] = subprocess.run) -> dict:
    """latency.json's document: the shared battery run `runs` times over `blobs`
    staged as a snapshot, each run on a fresh stdio server."""
    with tempfile.TemporaryDirectory(prefix="swarm-graph-latency-") as scratch:
        snapshot = Path(scratch) / "snapshot"
        (snapshot / "blobs").mkdir(parents=True)
        (snapshot / "manifest.json").write_bytes(manifest)
        for hexdigest, data in blobs.items():
            (snapshot / "blobs" / f"{hexdigest}{BLOB_SUFFIX}").write_bytes(data)
        graph = Path(scratch) / "graph.json"
        graph.write_bytes(canonical(document))
        argv = [battery_python(), "-m", BATTERY_MODULE, "--snapshot", str(snapshot),
                "--document", str(graph), "--runs", str(max(1, runs)),
                "--slowest", str(LATENCY_SLOWEST)]
        done = run(argv, capture_output=True, text=True, timeout=LATENCY_TIMEOUT_S, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"the battery exited {done.returncode}: "
                           f"{(done.stderr or '').strip()[-500:]}")
    measured = json.loads(done.stdout)
    parsed = json.loads(manifest)
    return {
        "schema": LATENCY_SCHEMA,
        "tool_version": TOOL_VERSION,
        "commit_sha": parsed.get("commit_sha"),
        "questions": measured["questions"],
        "tools": measured["tools"],
        "runs": measured["runs"],
        "symbols": len(document.get("symbols") or []),
        "raw_bytes": (parsed.get("bytes") or {}).get("raw"),
        "cpu_limit": cpu_limit if cpu_limit is not None else _cpu_limit(),
    }


def _cpu_limit() -> float | None:
    """The cgroup's CPU limit in cores (`cpu.max`), else the host's count."""
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        if quota != "max":
            return round(int(quota) / int(period), 3)
    except (OSError, ValueError):
        pass
    count = os.cpu_count()
    return float(count) if count else None


def latency_due(store: Store, *, tenant_id: str, repo_id: str, hours: float,
                now: datetime) -> tuple[bool, str]:
    """(due, why): no latency.json of this registration is younger than `hours`."""
    prefix = f"{graph_root(tenant_id, repo_id)}/"
    newest: datetime | None = None
    for key, created in store.list(prefix):
        if key.endswith(f"/{LATENCY_FILE}") and created is not None:
            created = created if created.tzinfo else created.replace(tzinfo=timezone.utc)
            newest = created if newest is None or created > newest else newest
    if newest is not None and now - newest < timedelta(hours=hours):
        return False, f"measured {newest.isoformat()}, within {hours:g} h"
    return True, "no measurement" if newest is None else f"last measured {newest.isoformat()}"


def write_latency(store: Store, manifest: bytes, blobs: dict[str, bytes], document: dict, *,
                  tenant_id: str, repo_id: str, hours: float, now: datetime | None = None,
                  measure: Callable[..., dict] = measure_latency) -> dict:
    """The report's `latency`: measured and written, or why not. Never raises."""
    try:
        due, why = latency_due(store, tenant_id=tenant_id, repo_id=repo_id, hours=hours,
                               now=now or datetime.now(timezone.utc))
        if not due:
            return {"measured": False, "reason": why}
        parsed = json.loads(manifest)
        result = measure(manifest, blobs, document)
        key = latency_key(tenant_id, repo_id, parsed["commit_sha"])
        store.put(key, canonical(result) + b"\n", no_clobber=False)
        median = sorted(result["runs"], key=lambda r: r["p95_ms"] or 0)[(len(result["runs"]) - 1) // 2]
        return {"measured": True, "key": key, "p95_ms": median["p95_ms"],
                "reference_ms": median["reference_ms"], "questions": result["questions"]}
    except Exception as exc:  # noqa: BLE001 -- a measurement never fails the write
        return {"measured": False, "reason": f"the measurement failed ({type(exc).__name__})"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=TOOL_NAME,
        description="Graph shards and the blob sweep (docs/repo-index.md §2.5).",
    )
    parser.add_argument("--self-test", action="store_true")
    sub = parser.add_subparsers(dest="command")
    write = sub.add_parser("write", help="shard a swarm-repo-index --graph-out document")
    sweeper = sub.add_parser("sweep", help="delete blobs no manifest names")
    reader = sub.add_parser("read", help="rebuild a stored commit's graph document "
                                         "(an incremental run's base)")
    for command in (write, sweeper, reader):
        command.add_argument("--store",
                             help="gs://<bucket>, or a local directory standing in for it "
                                  f"(default: gs://${BUCKET_ENV} from the step's configuration)")
        command.add_argument("--tenant",
                             help=f"default: ${TENANT_ENV} from the step's configuration, "
                                  "which a different value contradicts")
        command.add_argument("--repo-id", required=True)
        command.add_argument("--destination",
                             help="tenants/<tenant>/repos/<repo_id>/graph, as the task names it; "
                                  "refused unless it is exactly this step's tenant's prefix")
    write.add_argument("--graph", required=True, help="the --graph-out file")
    write.add_argument("--index", help="repo-index.json: its graph.manifest_digest is set")
    write.add_argument("--max-commit-bytes", type=int, default=MAX_COMMIT_BYTES)
    write.add_argument("--no-sweep", action="store_true", help="skip the sweep after writing")
    write.add_argument("--base-commit",
                       help="incremental: the base's commit, to count the shards carried")
    write.add_argument("--measure-latency-hours", type=float, default=None, metavar="HOURS",
                       help="opt-in (#1840): time the answer battery over the new snapshot and "
                            "write latency.json beside the manifest, unless this registration "
                            "was measured within HOURS")
    write.add_argument("--repo",
                       help="the clone the graph was extracted from, mined for the history "
                            "and rules layers (default: repo/ beside the --graph file, the "
                            "worker's work/repo)")
    for command in (write, sweeper):
        command.add_argument("--keep-commit", action="append", metavar="SHA",
                             help="a commit whose index version is kept (repeat it); with any, "
                                  "the sweep retires every other commit's manifest and index "
                                  "copy older than a day (§2.3). The written commit is kept too")
    reader.add_argument("--commit", required=True, help="the commit whose graph to read")
    reader.add_argument("--manifest-digest",
                        help="sha256:<hex> promotion recorded; a manifest that differs is refused")
    reader.add_argument("--out", required=True, help="where to write the graph document")
    args = parser.parse_args(argv)
    if args.self_test:
        return self_test()
    if args.command is None:
        parser.print_usage(sys.stderr)
        return 2
    try:
        tenant, spec = resolve_target(tenant=args.tenant, store=args.store,
                                      repo_id=args.repo_id, destination=args.destination)
        store = open_store(spec)
        keep = None if args.command == "read" or args.keep_commit is None \
            else check_keep(args.keep_commit)
        if args.command == "sweep":
            report: dict = {"sweep": sweep(store, tenant_id=tenant, repo_id=args.repo_id,
                                           keep=keep)}
        elif args.command == "read":
            # Each step on stderr as it ends: the worker names the last one
            # when the read runs out of its budget (archived issue 1469).
            report = read_to_file(
                store, tenant_id=tenant, repo_id=args.repo_id, commit_sha=args.commit,
                manifest_digest=args.manifest_digest, out=Path(args.out),
                progress=lambda message: print(f"{TOOL_NAME} read: {message}",
                                               file=sys.stderr, flush=True))
        else:
            raw = Path(args.graph).read_bytes()
            document = json.loads(raw)
            _check_graph(document)
            repo = Path(args.repo) if args.repo else Path(args.graph).resolve().parent / "repo"
            context = mine_context(repo, document)
            # Built on the base's layer when there is one (`base_markdown`
            # answers None for a base it cannot use, and the layer is then
            # rebuilt in full).
            markdown = mine_markdown(repo, document, base=None if args.base_commit is None
                                     else base_markdown(store, tenant_id=tenant,
                                                        repo_id=args.repo_id,
                                                        base_commit=args.base_commit))
            # Read before the write: its sections are the `document` layer. The
            # `graph` block it gains below is not one of them.
            index_path = Path(args.index) if args.index else None
            index = json.loads(index_path.read_bytes()) if index_path is not None else None
            report = write_graph(document, store, tenant_id=tenant,
                                 repo_id=args.repo_id, max_commit_bytes=args.max_commit_bytes,
                                 graph_digest=digest_of(raw), base_commit=args.base_commit,
                                 context=context, index=index,
                                 measure_latency_hours=args.measure_latency_hours,
                                 markdown=markdown)
            report["context"] = {"available": bool(context["meta"].get("available")),
                                 "reason": context["meta"].get("reason")}
            if index_path is not None and isinstance(index, dict):
                graph = index.get("graph") if isinstance(index.get("graph"), dict) else {}
                graph["manifest_digest"] = report["manifest_digest"]
                index["graph"] = graph
                index_path.write_bytes(canonical(index) + b"\n")
            if not args.no_sweep:
                if keep is not None:
                    # The commit just written is never retired by its own run.
                    keep = keep | {document["commit_sha"]}
                report["sweep"] = sweep(store, tenant_id=tenant, repo_id=args.repo_id,
                                        keep=keep)
    except (ValueError, StoreError, OSError) as exc:
        print(f"{TOOL_NAME}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
