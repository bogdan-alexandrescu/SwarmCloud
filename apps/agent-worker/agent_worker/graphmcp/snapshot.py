"""Reading a staged graph snapshot: the manifest, its blobs, lazily (§5.1).

THE FORMAT IS KG2's. `images/agent-runtime-indexer/repo-index/repo_graph_shards.py`
writes a manifest naming one content-addressed blob per (layer, module):
`shards` holds the five format-2 layers (symbols, callers, callees, tests,
files) and `index_shards` format 3's (communities, terms, signatures,
signature_changes, flows). A format-2 manifest is read with the index layers
empty, so `search` says it has no term index rather than finding nothing.

LAYERS H AND R (docs/design/context-quality.md §4.2; written by lane CTXQ-H,
read by `similar_changes` and `rules_for`). The indexer stores them under
their own manifest key, `context_shards`, NOT `index_shards`
(`repo_graph_shards.build`; swarm-api's `territory._index_table` and the
writer's own checker refuse an `index_shards` layer they do not know, so no
manifest ever carried them there and there is no older shape to fall back
to). Six layers, each sharded by `repo_graph_shards.context_key`: a file's
rows under its directory, a directory rule under the directory it names,
`cannot_push` under `WHOLE`. Until an index carries them they are absent, and
the tools answer UNKNOWN, never "no precedent" or "unconstrained".

The writer's rows (`repo_index_history.build_context`) are read as written
and handed to the tools in the shape they take (`history`, `rules`):

  history      {path, changes: [{pr, sha, title, date, fix, fix_round,
               files, files_total}]}, by the module of `path`
  co_change    {path, partner, partner_kind, commits, support, confidence}
  test_fixes   {test, sha, pr, subject, date, why}, by the module of `test`
  rules        ONE FLAT ROW PER MENTION: {path, target (file|dir), kind
               (house_rule|guard|doc), source, line, section, evidence,
               confidence, commits}
  cannot_push  {pattern, why, source, line}, one shard keyed `WHOLE`

`history(path)` gives the tools one row per fact, `kind` one of change
{path, pr, title, sha, merged_at, fix_round, files}, fix {path, sha, subject,
pr, test} and co_change {path, other, support (the commit count),
confidence}. `rules()` gives one row per (glob, rule), {glob, kind, ref, why,
evidence, confidence}: a file rule's glob is the path, a directory rule's the
directory with a trailing `/` (`**` for the root), a cannot-push row's its
pattern; `ref` is the mentioning doc or guard; a house rule is a `doc` whose
ref is CLAUDE.md or AGENTS.md.

THE DOCUMENT LAYER (docs/design/graph-service.md §2.3; written by lane
GS-INDEXDOC). repo-index.md §2.1's document, under its own manifest key
`document_shards`, keyed by section (`DOCUMENT_SECTIONS`), so the manifest
digest a graph ticket pins covers it too. Its rows are the section's, in
stored order; this reader only names the layer and pages it
(`tools.tool_index`).

THE MARKDOWN LAYERS (docs/design/document-layer.md, "Where it lives"; the
build plan's "Reader" lane over the "Writer" lane's
`repo_graph_shards.build`). Under a fifth manifest key, `markdown_shards`,
with a `markdown` block beside it, NOT `document_shards`:

  sections   one row per Markdown section, by `module_of` of the doc: {id,
             path, heading, level, anchor, number, lines, subtree_end,
             digest, lead, counts, ambiguous[, renamed_from]}
  doc_edges  every edge, by `module_of` of its target (a section's or a
             symbol's file), as `callers` is keyed by the callee: {kind,
             from, to, line, evidence, confidence}
  doc_out    the same edges, by `module_of` of where they start
  overview   the overview lane's map (`WHOLE`) and one page per community,
             "rows of lines". Nothing writes it yet: until a manifest names
             it, it reads as absent, and its rows are paged as stored, with
             no shape assumed beyond the design's.

The rows are `repo_index_markdown.extract`'s, read as written (`markdown`).
The layer is read only when the `markdown` block says it is `available` and
at `MARKDOWN_VERSION`, as the writer's own `read_markdown` reads it: a newer
version is the layer being absent. A DOCUMENT LAYER NEVER FAILS A TASK. Any
shard of it that cannot be read -- not staged, its bytes not its name, a blob
name that is not a digest, a staged file that resolves outside the
snapshot's `blobs/`, bytes that do not decode -- makes THAT layer absent
(named in `unreadable` with why), and every other layer and tool answers as
before. The code layers keep their stricter rule (a bad blob is refused and
the question errors): they are the graph, and this layer is advisory.

A SPLIT KEY IS ONE KEY. The writer holds a markdown shard to 1 MiB raw by
splitting a key's rows into parts, `<key>`, `<key>#2`, `<key>#3`, ... in
document path order, never by dropping rows. `keys`, `entry`, `shard` and
`markdown` present a key's parts as its one shard (`shard_parts`), so a
caller reads every row of a directory by its key, as it did before parts.
A part that cannot be read makes the layer absent, as one shard would; a
store fault on a part propagates and drops nothing. A manifest from before
parts has none, and reads exactly as it did.

A LAYER WHOSE BLOBS WERE NOT STAGED reads as absent, never as an error: a
staged directory that lacks any blob of a context or document layer (a
stager that stages only `shards` and `index_shards`) leaves that layer out of
`keys` and `has_layer`, and names it in `unstaged`, so the tools say the
layer is UNKNOWN rather than fail every question that touches it.

WHERE THE BLOBS COME FROM (graph-service.md §2.4, seam 1). A `Snapshot` reads
its shards through a `BlobSource`: `decoded(hexdigest)` gives one verified,
decoded shard. `Snapshot(root)` reads a staged directory (`DirectorySource`,
which keeps today's per-snapshot LRU); the shared graph service builds
`Snapshot.from_manifest(raw, manifest_digest=..., source=...)` over its own
tenant-scoped source. Every source decodes through `decode_blob`, so the
sha256-against-name check holds whichever one supplies the bytes.

LAZY, SHARD BY SHARD. A question about one symbol reads its module's shard
and nothing else, so memory stays near the size of the shards touched. Decoded
shards are kept in a cache bounded by their raw bytes (`CACHE_RAW_BYTES`);
the whole graph of this repository is about 70 MB of JSON, which decoded is
several times that, and the step's agent needs the memory more than we do.

CHECKED BEFORE IT IS READ. A blob is named by the sha256 of its stored bytes,
so it is checked against its name before it is decompressed, and a blob that
does not match is refused (`SnapshotError`), never answered from. A manifest
digest the stager recorded (`freshness.json`'s `manifest_digest`) is checked
the same way.

THE TOKENIZER IS RESTATED HERE, AND HELD EQUAL BY A TEST. KG2 says
`repo_graph_shards.tokenize` is the one implementation the postings are built
with and queried with. That module ships in the indexer image; this one ships
in `agent-runtime-base`, which does not carry it, so the worker cannot import
it. `tokenize` and `bm25_search` below are a copy, and a test fails if a word
splits differently or a constant moves. The manifest records the tokenizer
version:
a snapshot built with another version is refused for search rather than
queried with a tokenizer that splits words differently.
"""

from __future__ import annotations

import functools
import gzip
import hashlib
import json
import math
import posixpath
import re
import zlib
from collections import OrderedDict
from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol

MANIFEST_SCHEMA = "swarm.repo-graph-manifest/v1"
MANIFEST_NAME = "manifest.json"
FRESHNESS_NAME = "freshness.json"
BLOBS_DIR = "blobs"
COMPRESSION = "gzip"
BLOB_SUFFIX = ".jsonl.gz"
#: The format-2 layers, under `shards`.
LAYERS = ("symbols", "callers", "callees", "tests", "files")
#: Format 3's layers, under `index_shards`.
INDEX_LAYERS = ("communities", "terms", "signatures", "signature_changes", "flows")
#: Layers H and R (context-quality.md §4.2) as `tools.tool_index` pages them.
CONTEXT_LAYERS = ("history", "rules")
#: Every layer the indexer stores under `context_shards`
#: (`repo_graph_shards.CONTEXT_LAYERS`, `repo_index_history.LAYERS`).
CONTEXT_SHARD_LAYERS = ("history", "co_change", "test_fixes", "rules", "cannot_push",
                        "test_runners")
#: repo-index.md §2.1's document, under `document_shards` keyed by section
#: (graph-service.md §2.3, lane GS-INDEXDOC writes it).
DOCUMENT_LAYER = "document"
DOCUMENT_SECTIONS = ("modules", "entry_points", "routes", "test_layout", "test_map",
                     "territory", "commands", "hot_spots", "notes")
#: The document layer (docs/design/document-layer.md), under `markdown_shards`
#: (`repo_graph_shards.MARKDOWN_LAYERS`, held equal by a test), and the version
#: of its row shapes this reader knows (`markdown.version`).
MARKDOWN_LAYERS = ("sections", "doc_edges", "doc_out", "overview")
MARKDOWN_VERSION = 1
#: The sections' body terms (`repo_graph_shards.TERMS_LAYER` under
#: `TERMS_KEY`, held equal by a test; added 2026-12-08). Read like a markdown
#: layer (parts, refusal makes it absent, staged or absent) and only beside an
#: offered markdown layer, but NOT in `ALL_LAYERS`: the `index` tool never
#: pages it, so no answer prints a term (`body_terms` is the lookup's only way in).
TERMS_LAYER = "section_terms"
TERMS_KEY = "markdown_terms_shards"
#: The names in sections' inline code that are no indexed symbol
#: (`repo_graph_shards.NAMES_LAYER` under `NAMES_KEY`, held equal by a test;
#: added 2026-12-27). Read as the body terms are, and not in `ALL_LAYERS`
#: either: `text_names` is the lookup's only way in.
NAMES_LAYER = "section_names"
NAMES_KEY = "markdown_names_shards"
#: Every layer read in parts and made absent when refused.
_PARTED = MARKDOWN_LAYERS + (TERMS_LAYER, NAMES_LAYER)
#: Every layer `tools.tool_index` pages, in the order it lists them. The
#: markdown layers are appended, so every earlier layer keeps its place.
ALL_LAYERS = LAYERS + INDEX_LAYERS + CONTEXT_LAYERS + (DOCUMENT_LAYER,) + MARKDOWN_LAYERS
#: The key of a layer stored as one shard (`repo_graph_shards.WHOLE`).
WHOLE = "*"
#: `repo_graph_shards.TERM_BUCKET_CHARS`: the hex characters of a term's bucket.
TERM_BUCKET_CHARS = 2
#: Decoded shards kept, by their raw (uncompressed) bytes. This repository's
#: largest shard is 6.8 MB raw (the `tests` layer of apps/swarm-mcp), so the
#: cache holds the few largest at once; a miss costs one decompress and parse.
CACHE_RAW_BYTES = 48 * 1024 * 1024

_HEX = re.compile(r"^sha256:([0-9a-f]{64})$")
#: A markdown shard key's later part, `<key>#<n>` with n from 2
#: (`repo_graph_shards._PART_KEY`, held equal by a test). `module_of` never
#: answers a key with a `#` in it, so a part is never taken for a key.
_PART_KEY = re.compile(r"^(.*)#([1-9][0-9]*)$")


class SnapshotError(Exception):
    """The snapshot cannot be read as it is. Never answered from."""


class CorruptBlob(SnapshotError):
    """A blob's own bytes are refused: not its name, not gzip, not JSON lines, a
    name that is not a digest, or a file outside the staged `blobs/`. Unlike a
    store fault (a `SnapshotError` subclass that is not this one: a 503, a
    missing object) it will be the same on every read, so a markdown layer
    holding one reads as absent for good."""


# --- the tokenizer and BM25, restated from repo_graph_shards ------------------
# Keep byte-for-byte equal in behaviour.

TOKENIZER_VERSION = "1"
BM25_K1 = 1.2
BM25_B = 0.75
_WORD = re.compile(r"[A-Za-z0-9]+")
_CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+[0-9]*|[A-Z]+[0-9]*|[0-9]+")
STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "if", "in", "into",
    "is", "it", "its", "of", "on", "or", "that", "the", "this", "to", "was", "were",
    "where", "which", "with", "what", "when", "how", "def", "self", "cls", "none",
    "return", "returns", "true", "false", "str", "int", "dict", "list", "any",
    "not", "no", "so", "one", "every", "but", "than", "then", "there", "these", "those",
    "has", "have", "can", "may", "must", "do", "does", "here", "only", "also", "all",
})


def _stem(token: str) -> str:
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
    out: list[str] = []
    for word in _WORD.findall(text or ""):
        out.extend(_word_terms(word))
    return out


def term_bucket(term: str) -> str:
    return hashlib.sha256(term.encode("utf-8")).hexdigest()[:TERM_BUCKET_CHARS]


def bm25_search(rows: Iterable[dict], stats: dict, query: str,
                limit: int = 20) -> list[tuple[str, float]]:
    """(symbol id, score), best first: `repo_graph_shards.bm25_search`."""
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


# --- naming -------------------------------------------------------------------

def path_of(symbol_id: str) -> str:
    """The file a symbol id (`<path>#<name>`) or a file id lives in."""
    return symbol_id.split("#", 1)[0]


def module_of(symbol_id: str) -> str:
    """`repo_graph_shards.module_of`: the file's directory, `.` at the root."""
    return posixpath.dirname(path_of(symbol_id)) or "."


def name_of(symbol_id: str) -> str:
    return symbol_id.split("#", 1)[1] if "#" in symbol_id else ""


def shard_parts(entries: Mapping[str, Any]) -> dict[str, list[str]]:
    """{shard key: its manifest keys, in part order}: `repo_graph_shards.shard_parts`.

    The writer splits a markdown key over its 1 MiB cap into `<key>`,
    `<key>#2`, ... ; a key that is not a later part is its own first part, and
    a manifest from before parts is every key alone.
    """
    found: dict[str, list[tuple[int, str]]] = {}
    for name in entries:
        match = _PART_KEY.match(name)
        if match is not None and int(match.group(2)) >= 2:
            found.setdefault(match.group(1), []).append((int(match.group(2)), name))
        else:
            found.setdefault(name, []).append((1, name))
    return {key: [name for _n, name in sorted(parts)] for key, parts in sorted(found.items())}


# --- the snapshot -------------------------------------------------------------

class _Shard:
    """One decoded shard and the lookups built over it on first use."""

    __slots__ = ("rows", "raw_bytes", "_by")

    def __init__(self, rows: list[dict], raw_bytes: int) -> None:
        self.rows = rows
        self.raw_bytes = raw_bytes
        self._by: dict[str, dict[str, list[dict]]] = {}

    def by(self, field: str) -> dict[str, list[dict]]:
        index = self._by.get(field)
        if index is None:
            index = {}
            for row in self.rows:
                index.setdefault(str(row.get(field)), []).append(row)
            self._by[field] = index
        return index


def blob_hexdigest(entry: dict) -> str:
    """The hex sha256 a manifest entry names its blob by; refused if it names none."""
    match = _HEX.match(str(entry.get("blob") or ""))
    if not match:
        raise CorruptBlob(f"the manifest names a blob {entry.get('blob')!r} that is "
                            "not a sha256 digest")
    return match.group(1)


def decode_blob(hexdigest: str, data: bytes) -> _Shard:
    """`data` checked against its name, decompressed and parsed: every source's reader."""
    if hashlib.sha256(data).hexdigest() != hexdigest:
        raise CorruptBlob(f"blob {hexdigest[:12]} does not match its name; refused")
    raw = gzip.decompress(data)
    # One parse of the whole shard as a JSON array: a line is a canonical
    # JSON object, which never holds a raw newline, and one `loads` over
    # the lot is about twice as fast as one per line on the largest shards.
    body = raw.strip()
    try:
        rows = json.loads(b"[" + body.replace(b"\n", b",") + b"]") if body else []
    except ValueError:
        raise CorruptBlob(f"blob {hexdigest[:12]} is not JSON lines") from None
    if not all(isinstance(row, dict) for row in rows):
        raise CorruptBlob(f"blob {hexdigest[:12]} holds a line that is not a JSON "
                            "object")
    return _Shard(rows, len(raw))


class BlobSource(Protocol):
    """Where a `Snapshot`'s shards come from (graph-service.md §2.4, seam 1).

    `decoded` returns the shard of the blob named `hexdigest`, checked against
    that name before it was decoded (`decode_blob`), or raises `SnapshotError`.
    A source may cache what it decodes; a blob's name is its content, so a
    cached shard is the right one for every manifest that names it.
    """

    def decoded(self, hexdigest: str) -> _Shard: ...


class DirectorySource:
    """A staged snapshot's `blobs/`, decoded on first use and kept in an LRU
    bounded by raw bytes (`CACHE_RAW_BYTES`)."""

    def __init__(self, root: Path | str, *, cache_raw_bytes: int = CACHE_RAW_BYTES) -> None:
        self.root = Path(root)
        self._cache: OrderedDict[str, _Shard] = OrderedDict()
        self._cache_bytes = 0
        self._cache_limit = cache_raw_bytes

    def has(self, hexdigest: str) -> bool:
        """Whether the blob was staged (not whether it is sound: `decoded` checks that)."""
        return (self.root / BLOBS_DIR / f"{hexdigest}{BLOB_SUFFIX}").is_file()

    def inside(self, hexdigest: str) -> bool:
        """Whether the staged blob is a regular file that resolves inside this
        snapshot's `blobs/`: a link out of it is not this task's snapshot."""
        blobs = self.root / BLOBS_DIR
        path = blobs / f"{hexdigest}{BLOB_SUFFIX}"
        try:
            return (not blobs.is_symlink() and not path.is_symlink() and path.is_file()
                    and blobs.resolve() == self.root.resolve() / BLOBS_DIR
                    and path.resolve().parent == blobs.resolve())
        except OSError:
            return False

    def decoded(self, hexdigest: str) -> _Shard:
        cached = self._cache.get(hexdigest)
        if cached is not None:
            self._cache.move_to_end(hexdigest)
            return cached
        path = self.root / BLOBS_DIR / f"{hexdigest}{BLOB_SUFFIX}"
        try:
            data = path.read_bytes()
        except OSError:
            raise CorruptBlob(f"blob {hexdigest[:12]} is named by the manifest but not "
                                "staged") from None
        shard = decode_blob(hexdigest, data)
        self._cache[hexdigest] = shard
        self._cache_bytes += shard.raw_bytes
        while self._cache_bytes > self._cache_limit and len(self._cache) > 1:
            _key, evicted = self._cache.popitem(last=False)
            self._cache_bytes -= evicted.raw_bytes
        return shard


def _table(manifest: dict, key: str, layer: str) -> dict:
    """The manifest's `key` table's `layer`: {shard key: entry}, empty when absent."""
    table = manifest.get(key)
    found = table.get(layer) if isinstance(table, dict) else None
    return dict(found) if isinstance(found, dict) else {}


def _markdown_offered(manifest: dict) -> str | None:
    """None when the manifest offers a markdown layer this reader knows, else why not
    (the writer's `_markdown_rows` refuses the same manifests)."""
    meta = manifest.get("markdown")
    if not isinstance(meta, dict):
        return "the manifest has no markdown block (indexed before the document layer)"
    if meta.get("version") != MARKDOWN_VERSION:
        return (f"the markdown layer is version {meta.get('version')!r}; this reader "
                f"knows {MARKDOWN_VERSION}")
    if meta.get("available") is not True:
        return f"the markdown layer is not available: {meta.get('reason') or 'no reason'}"
    return None


#: What reading a markdown shard can raise that makes the layer absent for good:
#: `CorruptBlob`, and bytes that match their name but are not gzip (`OSError`, `EOFError`, `zlib.error`).
_UNREADABLE = (CorruptBlob, OSError, EOFError, zlib.error)


def _staged(has: Any, entry: Any) -> bool:
    """Whether `entry`'s blob was staged; an entry naming no blob is left for
    `blob_hexdigest` to refuse when it is read."""
    if not isinstance(entry, dict):
        return True
    try:
        return bool(has(blob_hexdigest(entry)))
    except SnapshotError:
        return True


# --- the indexer's context rows, in the shape the tools take ------------------

def change_row(path: str, change: dict) -> dict:
    """A `history` row's merged PR, as one `change` fact about `path`."""
    return {"path": path, "kind": "change", "pr": change.get("pr"),
            "title": change.get("title"), "sha": change.get("sha"),
            "merged_at": change.get("date"), "fix_round": change.get("fix_round"),
            "files": list(change.get("files") or [])}


def fix_row(row: dict) -> dict:
    """A `test_fixes` row: an earlier commit that fixed the test it names."""
    test = row.get("test")
    out = {"path": test, "kind": "fix", "sha": row.get("sha"), "subject": row.get("subject"),
           "test": test}
    if row.get("pr") is not None:
        out["pr"] = row["pr"]
    return out


def co_change_row(row: dict) -> dict:
    """A `co_change` row; `support` is the count of commits the two shared."""
    commits = row.get("commits")
    return {"path": row.get("path"), "kind": "co_change", "other": row.get("partner"),
            "support": commits if isinstance(commits, int) else 0,
            "confidence": row.get("confidence")}


def rule_glob(row: dict) -> str:
    """A `rules` row's reach as a glob: the file, or the directory and all under it."""
    path = str(row.get("path") or "")
    if row.get("target") != "dir":
        return path
    return "**" if path in ("", ".") else path.rstrip("/") + "/"


def rule_row(row: dict) -> dict:
    """One flat `rules` row as the tools take it. A house rule (CLAUDE.md,
    AGENTS.md) is a `doc` whose ref names that file."""
    kind = str(row.get("kind") or "")
    why = row.get("section")
    if not why and row.get("evidence") == "co-change":
        why = f"changed together with it in {row.get('commits')} commits"
    elif not why and row.get("evidence") == "declared":
        why = "a guard the repository declares"
    return {"glob": rule_glob(row), "kind": "doc" if kind == "house_rule" else kind,
            "ref": row.get("source"), "why": why or "", "evidence": row.get("evidence"),
            "confidence": row.get("confidence")}


def cannot_push_row(row: dict) -> dict:
    """A `cannot_push` pattern as a rule of kind `cannot_push`, named by its pattern."""
    pattern = str(row.get("pattern") or "")
    return {"glob": pattern, "kind": "cannot_push", "ref": pattern,
            "why": row.get("why") or "a lane cannot push this path",
            "evidence": "house-rule" if row.get("source") else "platform",
            "confidence": 1.0}


def _verified_manifest(raw: bytes, manifest_digest: str | None) -> dict:
    if manifest_digest is not None:
        actual = "sha256:" + hashlib.sha256(raw).hexdigest()
        if actual != manifest_digest:
            raise SnapshotError("the manifest does not match the digest the stager "
                                "recorded; it is not read")
    try:
        manifest = json.loads(raw)
    except ValueError:
        raise SnapshotError("the manifest is not JSON") from None
    if not isinstance(manifest, dict) or manifest.get("schema") != MANIFEST_SCHEMA:
        raise SnapshotError(f"the manifest is not a {MANIFEST_SCHEMA} document")
    if manifest.get("compression", COMPRESSION) != COMPRESSION:
        raise SnapshotError(f"compression {manifest.get('compression')!r} is not "
                            f"{COMPRESSION!r}")
    if manifest.get("blob_suffix", BLOB_SUFFIX) != BLOB_SUFFIX:
        raise SnapshotError(f"blob suffix {manifest.get('blob_suffix')!r} is not "
                            f"{BLOB_SUFFIX!r}")
    return manifest


class Snapshot:
    """A snapshot's manifest, its shards read lazily from a `BlobSource`, checked
    blob by blob."""

    def __init__(self, root: Path | str, *, manifest_digest: str | None = None,
                 cache_raw_bytes: int = CACHE_RAW_BYTES) -> None:
        root = Path(root)
        try:
            raw = (root / MANIFEST_NAME).read_bytes()
        except OSError as exc:
            raise SnapshotError(f"no manifest in the snapshot: {exc.strerror}") from None
        self._load(_verified_manifest(raw, manifest_digest),
                   DirectorySource(root, cache_raw_bytes=cache_raw_bytes))
        self.root: Path | None = root

    @classmethod
    def from_manifest(cls, raw: bytes, *, manifest_digest: str | None,
                      source: BlobSource) -> "Snapshot":
        """A snapshot over manifest bytes the caller holds, checked against
        `manifest_digest` before they are parsed, with blobs from `source`."""
        snap = cls.__new__(cls)
        snap._load(_verified_manifest(raw, manifest_digest), source)
        snap.root = None
        return snap

    def _load(self, manifest: dict, source: BlobSource) -> None:
        self.manifest = manifest
        self.source = source
        self.commit_sha = str(manifest.get("commit_sha") or "")
        self.format_version = int(manifest.get("format_version") or 2)
        self._tables = {layer: _table(manifest, "shards", layer) for layer in LAYERS}
        if self.format_version >= 3:
            self._tables.update({layer: _table(manifest, "index_shards", layer)
                                 for layer in INDEX_LAYERS})
        else:
            self._tables.update({layer: {} for layer in INDEX_LAYERS})
        # Where `repo_graph_shards.build` writes them: their own keys, never
        # `index_shards` (the module docstring says why no other shape exists).
        self._tables.update({layer: _table(manifest, "context_shards", layer)
                             for layer in CONTEXT_SHARD_LAYERS})
        self._tables[DOCUMENT_LAYER] = _table(manifest, "document_shards", DOCUMENT_LAYER)
        offered = _markdown_offered(manifest)
        self._tables.update({layer: {} if offered else _table(manifest, "markdown_shards", layer)
                             for layer in MARKDOWN_LAYERS})
        # An index from before the body terms, or the names, names no such key: absent.
        self._tables.update({layer: {} if offered else _table(manifest, key, layer)
                             for key, layer in ((TERMS_KEY, TERMS_LAYER),
                                                (NAMES_KEY, NAMES_LAYER))})
        #: Markdown layers named by the manifest but refused when read, and why.
        self.unreadable: dict[str, str] = {}
        #: Context and document layers named by the manifest but not staged.
        self.unstaged: list[str] = []
        has = getattr(source, "has", None)
        if callable(has):
            for layer in CONTEXT_SHARD_LAYERS + (DOCUMENT_LAYER,) + _PARTED:
                if not all(_staged(has, entry) for entry in self._tables[layer].values()):
                    self._tables[layer] = {}
                    self.unstaged.append(layer)
        self._communities: dict[str, dict] | None = None
        #: Each markdown layer's keys and their parts, built on first use.
        self._parts: dict[str, dict[str, list[str]]] = {}

    # -- blobs and shards ----------------------------------------------------

    def _markdown_parts(self, layer: str) -> dict[str, list[str]]:
        """A markdown layer's {key: manifest keys of its parts}: a key the
        writer split (`<key>`, `<key>#2`, ...) is ONE key here."""
        cache = self.__dict__.setdefault("_parts", {})
        parts = cache.get(layer)
        if parts is None:
            parts = cache[layer] = shard_parts(self._tables.get(layer) or {})
        return parts

    def keys(self, layer: str) -> list[str]:
        """The modules (or buckets) a layer has a shard for. A markdown key the
        writer split into parts is listed once."""
        if layer in _PARTED:
            return list(self._markdown_parts(layer))
        return sorted(self._tables.get(layer) or {})

    def entry(self, layer: str, key: str) -> dict | None:
        """The manifest's entry for one shard (`blob`, `records`, ...), if any.

        A markdown key split into parts answers one entry: the first part's
        `blob`, `records`, `bytes` and `raw_bytes` summed over the parts, and
        `parts`, every part's own entry in order. An unsplit key answers its
        manifest entry unchanged.
        """
        table = self._tables.get(layer) or {}
        if layer not in _PARTED:
            entry = table.get(key)
            return entry if isinstance(entry, dict) else None
        names = self._markdown_parts(layer).get(key)
        if not names:
            return None
        entries = [table.get(name) for name in names]
        if len(entries) == 1:
            return entries[0] if isinstance(entries[0], dict) else None
        if not all(isinstance(entry, dict) for entry in entries):
            return None
        parts = [dict(entry) for entry in entries if isinstance(entry, dict)]
        merged = dict(parts[0])
        for field in ("records", "bytes", "raw_bytes"):
            values = [part.get(field) for part in parts]
            if all(isinstance(v, int) and not isinstance(v, bool) for v in values):
                merged[field] = sum(v for v in values if isinstance(v, int))
            else:
                merged.pop(field, None)
        merged["parts"] = parts
        return merged

    def shard(self, layer: str, key: str) -> _Shard:
        """The decoded shard of `layer` for `key`; an empty one if there is none.

        A markdown layer's shard whose bytes are refused makes the layer absent
        (`_drop`) and reads empty. A store fault (a `SnapshotError` that is not
        `CorruptBlob`) propagates and changes nothing: the snapshot is cached
        and the next read may succeed.
        """
        if layer not in _PARTED:
            entry = self.entry(layer, key)
            return _Shard([], 0) if entry is None else self._decode(entry)
        # A key the writer split is its parts' rows, in part order, read as one
        # shard; any part refused refuses the layer, as one shard would.
        table = self._tables.get(layer) or {}
        names = self._markdown_parts(layer).get(key) or []
        shards: list[_Shard] = []
        try:
            for name in names:
                entry = table.get(name)
                if not isinstance(entry, dict):
                    raise CorruptBlob(f"the manifest's {layer} entry {name!r} is not an object")
                hexdigest = blob_hexdigest(entry)
                inside = getattr(self.source, "inside", None)
                if callable(inside) and not inside(hexdigest):
                    raise CorruptBlob(f"blob {hexdigest[:12]} is not a file inside the staged "
                                      "snapshot; refused")
                shards.append(self.source.decoded(hexdigest))
        except _UNREADABLE as exc:
            self._drop(layer, str(exc) or type(exc).__name__)
            return _Shard([], 0)
        if not shards:
            return _Shard([], 0)
        if len(shards) == 1:
            return shards[0]
        return _Shard([row for shard in shards for row in shard.rows],
                      sum(shard.raw_bytes for shard in shards))

    def _drop(self, layer: str, why: str) -> None:
        """`layer` reads as absent from now on, and `unreadable` says why."""
        self._tables[layer] = {}
        self.__dict__.setdefault("_parts", {}).pop(layer, None)
        self.unreadable[layer] = why

    def _decode(self, entry: dict) -> _Shard:
        return self.source.decoded(blob_hexdigest(entry))

    # -- lookups ---------------------------------------------------------------

    def symbol(self, symbol_id: str) -> dict | None:
        rows = self.shard("symbols", module_of(symbol_id)).by("id").get(symbol_id)
        return rows[0] if rows else None

    def symbols_in(self, path: str) -> list[dict]:
        return list(self.shard("symbols", module_of(path)).by("path").get(path) or [])

    def file(self, path: str) -> dict | None:
        rows = self.shard("files", module_of(path)).by("path").get(path)
        return rows[0] if rows else None

    def callers(self, symbol_id: str) -> list[dict]:
        """Edges whose callee is `symbol_id` (a symbol or a file, for imports)."""
        return list(self.shard("callers", module_of(symbol_id)).by("to").get(symbol_id) or [])

    def callees(self, symbol_id: str) -> list[dict]:
        return list(self.shard("callees", module_of(symbol_id)).by("from").get(symbol_id)
                    or [])

    def tests(self, symbol_id: str) -> list[dict]:
        return list(self.shard("tests", module_of(symbol_id)).by("symbol").get(symbol_id)
                    or [])

    def signature(self, symbol_id: str) -> dict | None:
        rows = self.shard("signatures", module_of(symbol_id)).by("symbol").get(symbol_id)
        return rows[0] if rows else None

    def community_of(self, path: str) -> dict | None:
        """The community row whose files hold `path`, if the snapshot has communities."""
        if self._communities is None:
            self._communities = {}
            for row in self.shard("communities", WHOLE).rows:
                for member in row.get("files") or []:
                    self._communities[str(member)] = row
        return self._communities.get(path)

    def has_layer(self, layer: str) -> bool:
        """Whether the manifest names any shard of `layer`."""
        return bool(self._tables.get(layer))

    def _rows_for(self, layer: str, field: str, path: str) -> list[dict]:
        """`layer`'s rows whose `field` is `path`: its module's shard, then a `WHOLE` one."""
        rows = list(self.shard(layer, module_of(path)).by(field).get(path) or [])
        return rows + list(self.shard(layer, WHOLE).by(field).get(path) or [])

    def markdown(self, layer: str, path: str | None = None) -> list[dict]:
        """A markdown layer's rows as the writer stored them: every row, in key
        then stored order, or those a reader of `path` reads, as the writer's
        `read_markdown` gives them -- the shard of `module_of(path)`, keeping
        that doc's sections (`sections`), the edges into the path or a section
        or symbol of it (`doc_edges`), or the edges out of it (`doc_out`).
        The overview's `path` is its key: a community id, or `WHOLE` for the map.
        `[]` when the layer is absent or unreadable: unknown, never an error."""
        if layer not in MARKDOWN_LAYERS:
            raise SnapshotError(f"{layer!r} is not a markdown layer")
        if path is None:
            rows = [row for key in self.keys(layer) for row in self.shard(layer, key).rows]
        else:
            # The overview is keyed by community (`WHOLE` for the map), not by module.
            key = path if layer == "overview" else module_of(path)
            rows = list(self.shard(layer, key).rows)
        if not self.has_layer(layer):
            return []
        if path is None or layer == "overview":
            return rows
        if layer == "sections":
            return [row for row in rows if row.get("path") == path]
        name = "to" if layer == "doc_edges" else "from"
        return [row for row in rows if str(row.get(name)) == path
                or str(row.get(name)).startswith(path + "#")]

    def body_terms(self) -> dict[str, list[str]]:
        """{section id: its body terms, best first} from `TERMS_LAYER`; `{}`
        when the layer is absent, unstaged or refused (unknown, never an error).
        A store fault propagates, as every markdown read's does: the layer is
        never dropped for it, and the next read may succeed. Only the lookup's
        ranking reads these, and no answer prints them."""
        found: dict[str, list[str]] = {}
        for key in self.keys(TERMS_LAYER):
            for row in self.shard(TERMS_LAYER, key).rows:
                terms = row.get("terms") if isinstance(row, dict) else None
                if isinstance(row.get("id"), str) and isinstance(terms, list):
                    found[row["id"]] = [t for t in terms if isinstance(t, str)]
        return found if self.has_layer(TERMS_LAYER) else {}

    def text_names(self) -> dict[str, list[str]]:
        """{name: the ids of the sections whose inline code holds it} from
        `NAMES_LAYER`, for names that are no indexed symbol: a text index, not
        edges. `{}` when the layer is absent (an index from before it),
        unstaged or refused; a store fault propagates, as `body_terms`' does."""
        found: dict[str, list[str]] = {}
        for key in self.keys(NAMES_LAYER):
            for row in self.shard(NAMES_LAYER, key).rows:
                name, section = row.get("name"), row.get("section")
                if isinstance(name, str) and isinstance(section, str):
                    found.setdefault(name, []).append(section)
        return found if self.has_layer(NAMES_LAYER) else {}

    def text_names_cap(self) -> int | None:
        """The sections the index kept per name at most, as its manifest says;
        None when it does not."""
        block = self.manifest.get("markdown_names")
        cap = block.get("max_sections") if isinstance(block, dict) else None
        return cap if isinstance(cap, int) and not isinstance(cap, bool) else None

    def history(self, path: str) -> list[dict]:
        """Layer H's facts for one file, one row each (the module docstring's
        `change`, `fix` and `co_change`), from `history`, `co_change` and
        `test_fixes` as the indexer wrote them."""
        out: list[dict] = []
        for row in self._rows_for("history", "path", path):
            for change in row.get("changes") or []:
                if isinstance(change, dict):
                    out.append(change_row(path, change))
        out += [fix_row(row) for row in self._rows_for("test_fixes", "test", path)]
        out += [co_change_row(row) for row in self._rows_for("co_change", "path", path)]
        return out

    def rules(self) -> list[dict]:
        """Every rule of layer R as the tools take it (`rule_row`), then every
        cannot-push pattern (`cannot_push_row`), in key order: both tables are
        small and read whole."""
        return ([rule_row(row) for key in self.keys("rules")
                 for row in self.shard("rules", key).rows]
                + [cannot_push_row(row) for key in self.keys("cannot_push")
                   for row in self.shard("cannot_push", key).rows])

    @property
    def has_terms(self) -> bool:
        return bool(self._tables.get("terms"))

    @property
    def term_stats(self) -> dict:
        return dict(self.manifest.get("term_stats") or {})

    def search(self, query: str, limit: int) -> list[tuple[str, float]]:
        """BM25 over the buckets of the query's own terms, and nothing else."""
        if not self.has_terms:
            raise SnapshotError("this snapshot has no term index (a format-2 graph); "
                                "search is unavailable, the other tools are not")
        version = str(self.term_stats.get("tokenizer") or "")
        if version != TOKENIZER_VERSION:
            raise SnapshotError(f"the snapshot's term index was built with tokenizer "
                                f"{version!r}, this server's is {TOKENIZER_VERSION!r}; "
                                "search refuses rather than split words differently")
        terms = set(tokenize(query))
        rows: list[dict] = []
        for bucket in sorted({term_bucket(term) for term in terms}):
            rows.extend(r for r in self.shard("terms", bucket).rows if r.get("term") in terms)
        return bm25_search(rows, self.term_stats, query, limit=limit)


def load_freshness_record(root: Path | str) -> dict[str, Any] | None:
    """The stager's `freshness.json`, or None when it staged none."""
    path = Path(root) / FRESHNESS_NAME
    if not path.exists():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SnapshotError(f"{FRESHNESS_NAME} is not readable JSON") from None
    if not isinstance(record, dict):
        raise SnapshotError(f"{FRESHNESS_NAME} is not a JSON object")
    return record
