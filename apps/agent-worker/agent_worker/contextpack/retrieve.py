"""Retrieval: every candidate row a step's seeds reach (§4.2), before ranking.

THE LAYERS, and where each is read from today:

| layer | read from |
|---|---|
| S symbols and edges | the staged snapshot: callers N hops, callees 1 hop, the module's siblings |
| T test map | the snapshot's `tests` layer and its file-level test edges |
| H history | the snapshot's `history` and `co_change` context layers when the indexer wrote them (lane CTXQ-H), and the checkout's own `git log` |
| R rules | the snapshot's `rules` and `cannot_push` context layers when there are some, and the checkout's tracked Markdown and test files that NAME a seed path |
| D documents | the snapshot's `doc_edges` and `sections` markdown layers, as POINTERS to the sections linked to a seed, and its `overview` (`documents`); when they are readable, they replace the checkout's Markdown scan |
| I in-flight | the stager's `inflight.json` (phase 2's route); absent is UNKNOWN |
| cannot-push | `.github/workflows/**` always, the stager's `cannot_push` and `hard_stop_paths`, and R rows marked so |

WHY THE CHECKOUT AS WELL AS THE SHARDS. A guard that polices a path by naming
it (`changed-guards.sh` selects by exactly that) and a doc that restates a
fact about it are read straight from the files the agent is about to edit, so
they are never older than the checkout. The clone is usually shallow, so
`git log` finds little history in production: the indexer's H layer is what
carries it there, and this reads both.

THE H AND R SHARD ROWS this reader takes are the indexer's, read where it
writes them: under the manifest key `context_shards` (never `index_shards`:
`repo_graph_shards.build` writes them there and nothing ever wrote them
elsewhere, so there is no older shape to read), each layer sharded by
`repo_graph_shards.context_key`. The rows are `repo_index_history`'s; unknown
fields are ignored:

    history:     {"path", "changes": [{"pr", "sha", "title", "date", "fix", "files"}]},
                 by the module of "path"
    co_change:   {"path", "partner", "partner_kind", "commits", "support"}, likewise
    rules:       one FLAT row per mention, {"path", "target": "file"|"dir",
                 "kind": "house_rule"|"guard"|"doc", "source", "section",
                 "evidence", "commits"}: a file's rules under its directory, a
                 directory rule under the directory it names, so a seed path
                 reads its directory, every ancestor and "." (`context_keys`)
                 and keeps the rows that reach it (`rule_reaches`)
    cannot_push: {"pattern", "why", "source", "line"}, one shard keyed "*"

What they add is still bounded by the pack's own limits: the writer keeps at
most 20 rules a path, and every row goes through the same quotas
(`rank.QUOTAS`), byte budget and never-cut section as the checkout's.

THE D ROWS (docs/design/document-layer.md, "In the context pack, by
pointer"). When the staged snapshot has the document layer, `documents` takes
`doc` and `rule` candidates from `doc_edges` for the seed paths and symbols,
instead of the checkout's Markdown scan, which stays only for a snapshot
without the layer. The rows are `repo_index_markdown.extract`'s, read through
`Snapshot.markdown`:

    doc_edges: {"kind", "from", "to", "line", "evidence", "confidence"}, by the
               module of "to"; only the kinds whose "from" is a section
               (`SECTION_EDGE_KINDS`) at `DOC_MIN_CONFIDENCE` or more
    sections:  {"id", "path", "heading": [outermost first], "lines": [first,
               last], ...}, by the module of the doc

A row is a POINTER: the section's path, its own line range and its heading
path as the ref, and why naming the edge and its evidence. The section's
text is never copied, not even its lead (a pointer is opened with the lookup's
`section` subcommand, which reads the checkout), and nothing is summarised
(owner, 2026-12-06). One row per section, ranked by confidence, then the
count of its edges into the seeds, then path and line, and at most
`MAX_DOC_POINTERS` of them; the pack's doc quota and byte budget then bound
what is shown (`render`: pointers are fitted last, so they never push out a
row the pack carries without the layer). Every repository string in a pointer
is made printable here (`printable`) and clipped by the renderer, so a heading
or path holding a newline, a control character or the pack's own framing
cannot forge a line. Only the staged snapshot is read. A layer that is
absent, unstaged, unreadable or corrupt, or a store fault, leaves the pool as
it was: the pack is then the one it is without the layer.

Every walk is bounded and none recurses: tracked files come from
`git ls-files`, which never follows a link, and each read is capped.
"""

from __future__ import annotations

import posixpath
import re
import subprocess
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from ..graphmcp.snapshot import WHOLE, Snapshot, SnapshotError, module_of, path_of
from .seeds import Seeds

KINDS = ("symbol", "caller", "callee", "test", "guard", "rule", "doc", "similar_pr",
         "in_flight", "cannot_push", "overview")
#: Rows that are never ranked (§4.3): P and W are the costliest misses, never
#: cut; the overview pointer is the header's one line (`render`), not a row.
ALWAYS = ("in_flight", "cannot_push", "overview")
#: Workflow files: the forge credential cannot push them, for any repository
#: (`swarm_api.repositories.HARD_STOP_PATHS_DEFAULT` says why).
WORKFLOW_GLOB = ".github/workflows/**"
#: How far callers are walked, per type (§4.5: implement "callers 2 hops").
CALLER_HOPS = {"implement": 2, "review": 2, "fix": 1, "test": 1, "design": 1, "plan": 2}
#: Bounds on what one pack walks, so a hub symbol cannot make it slow.
MAX_GRAPH_NODES = 300
MAX_SIBLINGS = 4
MAX_TRACKED_FILES = 6000
MAX_SCANNED_BYTES = 512 * 1024
MAX_SCANNED_TOTAL = 64 * 1024 * 1024
MAX_HISTORY_COMMITS = 200
#: A commit touching more files than this is a sweep, not a similar change.
MAX_COMMIT_FILES = 40
GIT_TIMEOUT_SECONDS = 10.0
RULE_DOCS = ("CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md")
#: Base names too common to mean one file when a doc or test names them alone.
GENERIC_BASENAMES = frozenset({
    "__init__.py", "__main__.py", "main.py", "main.go", "main.tf", "conftest.py",
    "setup.py", "utils.py", "util.py", "helpers.py", "config.py", "models.py",
    "schemas.py", "types.py", "constants.py", "index.ts", "index.tsx", "index.js",
    "api.ts", "types.ts", "utils.ts", "variables.tf", "outputs.tf", "README.md",
})
_PR = re.compile(r"\(#(\d+)\)\s*$")
_FIX = re.compile(r"\b(?:fix|fixes|fixed|repair|repairs|revert|reverts)\b", re.I)
_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
#: The document layer's edges whose `from` is a section
#: (`repo_index_markdown`'s kinds); code naming a doc starts at a file.
SECTION_EDGE_KINDS = frozenset({"links_file", "links_section", "names_file", "names_symbol"})
#: The design's "The context pack shows only edges of confidence 0.8 or more";
#: lower ones are the lookup's, labelled heuristic.
DOC_MIN_CONFIDENCE = 0.8
#: Section pointers one pack's pool holds, best first: the doc quota (5, or 12
#: for a design step) shows a few, docs-for pages them all, and pack.json
#: carries these, so a doc set naming a hub file cannot bloat it.
MAX_DOC_POINTERS = 40
#: Characters of a heading part or path kept in a pointer before the
#: renderer's own clip (`render._FIELD_CHARS`); the writer clips a heading part
#: to 120 already.
MAX_POINTER_CHARS = 300
#: Unicode categories written as a visible escape in a pointer: controls (a
#: newline, ESC, DEL, C1), format characters and the line and paragraph
#: separators, as the graph tools escape repository text.
_UNPRINTABLE = frozenset({"Cc", "Cf", "Zl", "Zp"})


@dataclass
class Candidate:
    """One row of the pack: `{kind, ref, why, score, evidence, stale}` (§4.3)."""

    kind: str
    ref: str
    path: str
    why: str
    score: float = 0.0
    hops: int | None = None
    confidence: float | None = None
    support: int | None = None
    bm25: float | None = None
    age_days: float | None = None
    evidence: str | None = None
    stale: str | None = None
    pr: int | None = None
    fix: bool | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def key(self) -> tuple[str, str]:
        return self.kind, self.ref

    def as_row(self) -> dict[str, Any]:
        row = {k: v for k, v in asdict(self).items() if v is not None and k != "extra"}
        row.update(self.extra)
        return row


class Pool:
    """Candidates by (kind, ref), merged: the best evidence of each, every reason."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str], Candidate] = {}

    def add(self, cand: Candidate) -> None:
        have = self._rows.get(cand.key())
        if have is None:
            self._rows[cand.key()] = cand
            return
        if cand.why and cand.why not in have.why:
            have.why = f"{have.why}; {cand.why}"
        if cand.hops is not None and (have.hops is None or cand.hops < have.hops):
            have.hops = cand.hops
        for name in ("confidence", "support", "bm25"):
            new, old = getattr(cand, name), getattr(have, name)
            if new is not None and (old is None or new > old):
                setattr(have, name, new)

    def discard(self, keep: Any) -> None:
        """Drop every candidate for which `keep(candidate)` is false."""
        self._rows = {key: cand for key, cand in self._rows.items() if keep(cand)}

    def has(self, kind: str, ref: str) -> bool:
        return (kind, ref) in self._rows

    def rows(self) -> list[Candidate]:
        return list(self._rows.values())


# --- S and T: the graph ---------------------------------------------------------

def _is_test_symbol(snap: Snapshot, symbol_id: str) -> bool:
    row = snap.symbol(symbol_id)
    if row is not None and row.get("kind") == "test":
        return True
    file = snap.file(path_of(symbol_id))
    return bool(file and file.get("test"))


def _roots(snap: Snapshot, seeds: Seeds, task_type: str) -> list[str]:
    roots: list[str] = list(seeds.symbols)
    if task_type != "review":  # a review's roots are the changed symbols alone
        for path in seeds.files:
            for row in snap.symbols_in(path):
                if row.get("kind") != "local" and str(row.get("id")) not in roots:
                    roots.append(str(row.get("id")))
    return roots[:MAX_GRAPH_NODES]


def _test_rows(pool: Pool, snap: Snapshot, symbol: str, why: str) -> None:
    for row in snap.tests(symbol):
        test = str(row.get("test"))
        pool.add(Candidate(kind="test", ref=test, path=path_of(test), why=why,
                           hops=row.get("depth") if isinstance(row.get("depth"), int) else 1,
                           confidence=float(row.get("confidence") or 0),
                           evidence=row.get("evidence")))


def graph(pool: Pool, snap: Snapshot, seeds: Seeds, task_type: str) -> None:
    roots = _roots(snap, seeds, task_type)
    for symbol in roots:
        sig = snap.signature(symbol)
        why = ("BM25 hit for the brief" if seeds.searched and symbol in seeds.symbols
               else "changed by the diff" if task_type == "review"
               else "named by the step" if symbol in seeds.symbols
               else "defined in a file the step touches")
        # A symbol the step names (or changes, or searched for) is the centre of
        # the pack; the rest of a seed file's symbols are in the file the agent
        # opens anyway, so they rank below its callers and tests.
        named = symbol in seeds.symbols
        pool.add(Candidate(kind="symbol", ref=symbol, path=path_of(symbol), why=why,
                           hops=0 if named else 1, confidence=1.0 if named else None,
                           bm25=seeds.bm25.get(symbol),
                           extra={"signature": sig.get("signature")} if sig else {}))
        _test_rows(pool, snap, symbol, f"covers {symbol}")
    for path in seeds.files:
        file = snap.file(path)
        for row in (file or {}).get("tests") or []:
            test = str(row.get("test"))
            pool.add(Candidate(kind="test", ref=test, path=path_of(test),
                               why=f"tests {path}", hops=1,
                               confidence=float(row.get("confidence") or 0),
                               evidence=row.get("evidence")))
    _callers(pool, snap, seeds, roots, CALLER_HOPS.get(task_type, 1), task_type)
    if task_type in ("implement", "test", "design"):
        for symbol in roots:
            for edge in snap.callees(symbol):
                callee = str(edge.get("to"))
                if edge.get("kind") == "import" or callee in roots or "#" not in callee:
                    continue
                pool.add(Candidate(kind="callee", ref=callee, path=path_of(callee),
                                   why=f"called by {symbol}", hops=1,
                                   confidence=float(edge.get("confidence") or 0),
                                   evidence=edge.get("evidence")))
    if task_type == "fix":
        _tested_code(pool, snap, seeds)
    if task_type == "review":
        _siblings(pool, snap, seeds, roots, "sibling in the same module: compare its idiom")
    if task_type == "test":
        _sibling_tests(pool, snap)


def _callers(pool: Pool, snap: Snapshot, seeds: Seeds, roots: list[str], depth: int,
             task_type: str) -> None:
    seen = set(roots)
    frontier = list(roots)
    for level in range(1, depth + 1):
        following: list[str] = []
        for node in frontier:
            for edge in sorted(snap.callers(node), key=lambda e: str(e.get("from"))):
                caller = str(edge.get("from"))
                if edge.get("kind") == "import" or caller in seen:
                    continue
                if len(seen) >= MAX_GRAPH_NODES:
                    return
                seen.add(caller)
                confidence = float(edge.get("confidence") or 0)
                if _is_test_symbol(snap, caller):
                    pool.add(Candidate(kind="test", ref=caller, path=path_of(caller),
                                       why=f"calls {node}", hops=level, confidence=confidence,
                                       evidence=edge.get("evidence")))
                    continue
                why = f"calls {node}"
                if task_type == "review" and not _in_diff(seeds, caller, snap):
                    why += ", outside the diff: check it still holds"
                pool.add(Candidate(kind="caller", ref=caller, path=path_of(caller), why=why,
                                   hops=level, confidence=confidence,
                                   evidence=edge.get("evidence")))
                following.append(caller)
        frontier = following


def _in_diff(seeds: Seeds, symbol_id: str, snap: Snapshot) -> bool:
    lines = seeds.changed_lines.get(path_of(symbol_id))
    if not lines:
        return False
    row = snap.symbol(symbol_id) or {}
    start, end = row.get("start_line") or 0, row.get("end_line") or 0
    return any(start <= n <= end for n in lines)


def _tested_code(pool: Pool, snap: Snapshot, seeds: Seeds) -> None:
    """What a red test exercises: KG6's TESTED CODE, from the test's callees."""
    for test_path in seeds.tests:
        for test in snap.symbols_in(test_path):
            for edge in snap.callees(str(test.get("id"))):
                code = str(edge.get("to"))
                if edge.get("kind") == "import" or "#" not in code or \
                        _is_test_symbol(snap, code):
                    continue
                pool.add(Candidate(kind="symbol", ref=code, path=path_of(code),
                                   why=f"exercised by the red test {test_path}", hops=0,
                                   confidence=float(edge.get("confidence") or 0)))
                _test_rows(pool, snap, code, f"also covers {code}")


def _siblings(pool: Pool, snap: Snapshot, seeds: Seeds, roots: list[str], why: str) -> None:
    for symbol in roots:
        row = snap.symbol(symbol) or {}
        kind = row.get("kind")
        found = 0
        for other in sorted(snap.shard("symbols", module_of(symbol)).rows,
                            key=lambda r: (str(r.get("path")), r.get("start_line") or 0)):
            ident = str(other.get("id"))
            if (other.get("kind") != kind or ident in roots
                    or other.get("path") == path_of(symbol)):
                continue
            pool.add(Candidate(kind="symbol", ref=ident, path=path_of(ident), why=why,
                               hops=1, confidence=0.5))
            found += 1
            if found >= MAX_SIBLINGS:
                break


def _sibling_tests(pool: Pool, snap: Snapshot) -> None:
    """The test files beside the ones already found: their layout and fixtures."""
    known = {c.path for c in pool.rows() if c.kind == "test"}
    for module in sorted({module_of(p) for p in known}):
        count = 0
        for row in sorted(snap.shard("files", module).rows, key=lambda r: str(r.get("path"))):
            path = str(row.get("path"))
            if not row.get("test") or path in known:
                continue
            pool.add(Candidate(kind="test", ref=path, path=path, hops=2, confidence=0.4,
                               why="sibling test file: follow its layout and fixtures"))
            count += 1
            if count >= MAX_SIBLINGS:
                break


# --- R: rules, guards and docs that name a path ---------------------------------

def _git(checkout: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", "--no-optional-locks", "-c", "core.quotepath=off",
                               "-C", str(checkout), *args], capture_output=True,
                              timeout=GIT_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    return done.stdout.decode("utf-8", "replace")


def tracked_files(checkout: Path) -> list[str]:
    out = _git(checkout, "ls-files", "-z", "--cached")
    if out is None:
        return []
    return sorted(p for p in out.split("\0") if p)[:MAX_TRACKED_FILES]


def is_test_path(path: str) -> bool:
    parts = path.split("/")
    base = parts[-1]
    return (any(p in ("tests", "test", "__tests__") for p in parts[:-1])
            or base.startswith("test_") or base.endswith(("_test.py", "_test.go"))
            or re.search(r"\.(?:test|spec)\.[cm]?[jt]sx?$", base) is not None)


def _section(text: str, offset: int) -> str:
    heading = ""
    for line in text[:offset].splitlines():
        match = _HEADING.match(line)
        if match:
            heading = match.group(1).strip()
    return heading


def _read_tracked(checkout: Path, rel: str, budget: list[int]) -> str | None:
    path = checkout / rel
    try:
        if path.is_symlink() or not path.is_file():
            return None
        size = path.stat().st_size
        if size > MAX_SCANNED_BYTES or budget[0] < size:
            return None
        budget[0] -= size
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:4096]:
        return None
    return data.decode("utf-8", "replace")


def _needles(targets: list[str]) -> list[tuple[str, re.Pattern[str]]]:
    """What counts as naming a path: the path itself, or its base name when
    that is distinctive -- `changed-guards.sh` selects by both, and a guard
    that reads `children.py` as text names it by base name. A name that is
    part of a longer one (`old_children.py`) is not a mention."""
    out: list[tuple[str, re.Pattern[str]]] = []
    for target in targets:
        out.append((target, re.compile(re.escape(target))))
        base = posixpath.basename(target)
        if base != target and base not in GENERIC_BASENAMES and len(base) >= 6:
            out.append((base, re.compile(rf"(?<![\w.-]){re.escape(base)}(?!\w)")))
    return out


def rules(pool: Pool, checkout: Path, seeds: Seeds, extra_paths: Iterable[str],
          tracked: list[str]) -> None:
    """Docs, house rules and guard tests that NAME one of the seed paths."""
    targets = [p for p in dict.fromkeys([*seeds.paths(), *extra_paths]) if "/" in p
               or "." in p]
    if not targets:
        return
    needles = _needles(targets)
    budget = [MAX_SCANNED_TOTAL]
    seed_tests = set(seeds.tests)
    for rel in tracked:
        markdown = rel.endswith(".md")
        test = is_test_path(rel)
        if not (markdown or test) or rel in targets or rel in seed_tests:
            continue
        text = _read_tracked(checkout, rel, budget)
        if text is None:
            continue
        for target, needle in needles:
            match = needle.search(text)
            if match is None:
                continue
            at = match.start()
            if markdown:
                section = _section(text, at)
                rule = posixpath.basename(rel) in RULE_DOCS
                ref = f"{rel} § {section}" if section else rel
                pool.add(Candidate(kind="rule" if rule else "doc", ref=ref, path=rel,
                                   why=f"names {target}: keep it true",
                                   support=len(needle.findall(text))))
            else:
                pool.add(Candidate(kind="guard", ref=rel, path=rel,
                                   why=f"names {target}: it polices that file",
                                   support=len(needle.findall(text))))
            break


def context_keys(path: str) -> list[str]:
    """`repo_graph_shards.context_keys`: the shard keys a reader of `path` reads --
    its directory, each ancestor, then `.`."""
    keys = []
    current = posixpath.dirname(path.strip("/"))
    while current:
        keys.append(current)
        current = posixpath.dirname(current)
    return keys + ["."]


def rule_reaches(row: dict, path: str) -> bool:
    """`repo_graph_shards.rule_reaches`: a `rules` row's own file, or a directory above it."""
    if row.get("target") != "dir":
        return row.get("path") == path
    root = str(row.get("path") or ".")
    return root == "." or path == root or path.startswith(root + "/")


def _context_rows(snap: Snapshot, layer: str, keys: Iterable[str]) -> list[dict]:
    """The rows of a context layer's shards named `keys`, when the indexer wrote it.

    A shard that cannot be read is skipped: the checkout's own scan and
    `git log` still stand, and the pack never fails on an advisory layer.
    """
    if not snap.has_layer(layer):
        return []
    rows: list[dict] = []
    for key in sorted(set(keys)):
        try:
            rows.extend(snap.shard(layer, key).rows)
        except SnapshotError:
            continue
    return rows


def index_rules(pool: Pool, snap: Snapshot, seeds: Seeds) -> list[dict]:
    """Layer R from the snapshot. Returns its cannot-push rows for `cannot_push`."""
    paths = seeds.paths()
    from_rules: set[tuple[str, str]] = set()
    keys = {key for path in paths for key in context_keys(path)}
    for row in _context_rows(snap, "rules", keys):
        source = str(row.get("source") or "")
        target = next((p for p in paths if rule_reaches(row, p)), None)
        if not source or target is None:
            continue
        if row.get("kind") == "guard":
            commits = row.get("commits")
            pool.add(Candidate(kind="guard", ref=source, path=path_of(source),
                               why=f"polices {target}", evidence="index",
                               support=commits if isinstance(commits, int) else None))
            continue
        section = str(row.get("section") or "")
        rule = row.get("kind") == "house_rule" or posixpath.basename(source) in RULE_DOCS
        cand = Candidate(kind="rule" if rule else "doc",
                         ref=f"{source} § {section}" if section else source, path=source,
                         why=f"names {target}: keep it true", evidence="index")
        pool.add(cand)
        from_rules.add(cand.key())
    documents(pool, snap, seeds, from_rules)
    blocked: list[dict] = []
    for row in _context_rows(snap, "cannot_push", [WHOLE]):
        pattern = str(row.get("pattern") or "").strip()
        if pattern:
            blocked.append({"glob": pattern,
                            "why": str(row.get("why") or "a lane cannot push this path")})
    return blocked


# --- D: the document layer, by pointer ------------------------------------------

def printable(text: Any, limit: int = MAX_POINTER_CHARS) -> str:
    """Repository text as one printable line: every control, format or
    separator character written as a visible `\\uXXXX` escape (a newline
    among them), then clipped to `limit` characters."""
    out = "".join(f"\\u{ord(c):04x}" if unicodedata.category(c) in _UNPRINTABLE else c
                  for c in str(text)[: limit * 2])
    return out if len(out) <= limit else out[: limit - 1] + "…"


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _lines(row: dict) -> tuple[int, int] | None:
    lines = row.get("lines")
    if (isinstance(lines, list) and len(lines) == 2
            and all(isinstance(n, int) and not isinstance(n, bool) for n in lines)
            and 0 < lines[0] <= lines[1]):
        return lines[0], lines[1]
    return None


def _wanted(seeds: Seeds) -> list[tuple[str, frozenset[str] | None]]:
    """(path, the targets kept in it) for each seed path: a seed file or test
    keeps every edge into it or a section or symbol of it (None); a path only
    a seed symbol lives in keeps the edges to that symbol."""
    whole = set(seeds.files) | set(seeds.tests)
    out: list[tuple[str, frozenset[str] | None]] = []
    for path in seeds.paths():
        named = frozenset(s for s in seeds.symbols if path_of(s) == path)
        out.append((path, None if path in whole else named))
    return out


def _section_pointers(snap: Snapshot, seeds: Seeds) -> list[Candidate] | None:
    """The pointer candidates, best first; None when the layer cannot answer."""
    if not (snap.has_layer("doc_edges") and snap.has_layer("sections")):
        return None
    edges: dict[str, list[dict]] = {}
    for path, only in _wanted(seeds):
        for edge in snap.markdown("doc_edges", path=path):
            confidence = _number(edge.get("confidence"))
            source, target = edge.get("from"), edge.get("to")
            if (edge.get("kind") not in SECTION_EDGE_KINDS or confidence is None
                    or confidence < DOC_MIN_CONFIDENCE or not isinstance(source, str)
                    or not isinstance(target, str) or "#" not in source
                    or (only is not None and target not in only)):
                continue
            have = edges.setdefault(source, [])
            if edge not in have:
                have.append(edge)
    sections: dict[str, dict] = {}
    for doc in sorted({source.rpartition("#")[0] for source in edges}):
        for row in snap.markdown("sections", path=doc):
            if isinstance(row.get("id"), str):
                sections.setdefault(row["id"], row)
    # A shard refused while reading makes its layer absent (`Snapshot._drop`):
    # then the layer did not answer, and the pack stays as it is without it.
    if not (snap.has_layer("doc_edges") and snap.has_layer("sections")):
        return None
    found: list[tuple[tuple, Candidate]] = []
    for source, into in edges.items():
        row = sections.get(source)
        lines = _lines(row) if row is not None else None
        heading = row.get("heading") if row is not None else None
        doc = row.get("path") if row is not None else None
        if (row is None or lines is None or not isinstance(doc, str)
                or not isinstance(heading, list) or source.rpartition("#")[0] != doc):
            continue
        into.sort(key=lambda e: (-(_number(e.get("confidence")) or 0.0), str(e.get("to")),
                                 str(e.get("evidence"))))
        best = into[0]
        confidence = _number(best.get("confidence")) or 0.0
        title = " > ".join(printable(part) for part in heading if isinstance(part, str))
        ref = f"{printable(doc)}:{lines[0]}-{lines[1]}" + (f" {title}" if title else "")
        why = (f"names `{printable(best.get('to'))}` "
               f"({printable(best.get('evidence'), 40)} {round(confidence, 2)})")
        if len(into) > 1:
            why += f", {len(into)} edges into the seeds"
        kind = "rule" if posixpath.basename(doc) in RULE_DOCS else "doc"
        cand = Candidate(kind=kind, ref=ref, path=doc, why=why, confidence=confidence,
                         evidence=printable(best.get("evidence"), 40),
                         extra={"section": printable(source), "lines": list(lines),
                                "edges": len(into)})
        found.append(((-confidence, -len(into), doc, lines[0], ref), cand))
    found.sort(key=lambda pair: pair[0])
    return [cand for _key, cand in found[:MAX_DOC_POINTERS]]


def _deeper(label: str, files: list[str]) -> list[str]:
    """`label`, then each directory below it holding more than half of the
    community's files, one component at a time (the child holding most of
    them; shortest, then first, on a tie)."""
    chain, here = [label], label
    while True:
        prefix = "" if here == "." else here + "/"
        counts: dict[str, int] = {}
        for path in files:
            parts = path[len(prefix):].split("/") if path.startswith(prefix) else []
            if len(parts) >= 2 and parts[0]:
                counts[parts[0]] = counts.get(parts[0], 0) + 1
        child = min(counts, key=lambda c: (-counts[c], len(c), c)) if counts else ""
        if not child or counts[child] * 2 <= len(files):
            return chain
        here = prefix + child
        chain.append(here)


def _name_candidates(label: str, files: list[str]) -> list[str]:
    """`_deeper`'s directories, shortest first, then the files: those directly
    in the deepest directory first, each group in path order."""
    chain = _deeper(label, files)
    inside = sorted(f for f in files if (posixpath.dirname(f) or ".") == chain[-1])
    rest = sorted(f for f in files if (posixpath.dirname(f) or ".") != chain[-1])
    return list(dict.fromkeys([*chain, *inside, *rest]))


def community_names(rows: list[dict]) -> dict[str, str]:
    """community id -> the name its overview page goes by (document-layer.md,
    "How communities get names without a model"), always a path in the tree:
    the community's `label` when no other community has it; else the first
    of its `_name_candidates` no other community's candidates hold, which is
    the deepest directory holding more than half of its files when that tells
    it apart, else the first of its own files in path order (directly in that
    directory first). No counter, no bracket; unique for every community with
    a file of its own, and independent of row order. A row with no id is
    skipped; a namesake with no file of its own keeps its label. The
    indexer's `repo_index_overview.community_names` names the pages by the
    same rule; a test holds the two equal."""
    found: list[tuple[str, str, list[str]]] = []
    for row in rows:
        ident = row.get("id") if isinstance(row.get("id"), str) else ""
        if not ident:
            continue
        files = row.get("files")
        members = sorted({f for f in files if isinstance(f, str) and f}) \
            if isinstance(files, list) else []
        label = row.get("label") if isinstance(row.get("label"), str) else ""
        found.append((ident, label or ".", members))
    shared: dict[str, int] = {}
    for _ident, label, _members in found:
        shared[label] = shared.get(label, 0) + 1
    tried = {ident: _name_candidates(label, members) if shared[label] > 1 else [label]
             for ident, label, members in found}
    held: dict[str, int] = {}
    for paths in tried.values():
        for path in paths:
            held[path] = held.get(path, 0) + 1
    return {ident: next((p for p in tried[ident] if held[p] == 1), label)
            for ident, label, _members in found}


def _overview_pointer(snap: Snapshot, seeds: Seeds) -> Candidate | None:
    """The overview pointer when the snapshot stores a map (`WHOLE`), naming
    the community of the first seed path that has a page of its own, by the
    name the overview gives that page (`community_names`)."""
    if not snap.has_layer("overview") or snap.entry("overview", WHOLE) is None:
        return None
    if not snap.markdown("overview", path=WHOLE):
        return None  # an empty or refused map is no map
    extra: dict[str, Any] = {}
    for path in seeds.paths():
        community = snap.community_of(path)
        if not isinstance(community, dict):
            continue
        ident, label = str(community.get("id") or ""), community.get("label")
        if (ident and ident != WHOLE and isinstance(label, str) and label
                and snap.entry("overview", ident) is not None
                and snap.markdown("overview", path=ident)):
            name = community_names(snap.shard("communities", WHOLE).rows).get(ident, label)
            extra = {"community": printable(name), "page": printable(ident)}
            break
    if not snap.has_layer("overview"):
        return None
    return Candidate(kind="overview", ref=WHOLE, path="", extra=extra,
                     why="the repository's map, generated from the graph")


def documents(pool: Pool, snap: Snapshot, seeds: Seeds,
              from_rules: frozenset[tuple[str, str]] | set[tuple[str, str]] = frozenset()
              ) -> bool:
    """Layer D: section pointers for the seeds and the overview pointer.

    Returns whether the pointers came from the layer. When they did, the
    checkout scan's `doc` and `rule` rows are dropped: the design keeps that
    scan only for a snapshot without the layer. A row the rules layer also
    produced (`from_rules`, by key) is not the scan's: `Pool.add` kept the
    scan's copy with no evidence when it merged them, so it takes the rules
    layer's evidence back and stays. A store fault, like an absent or corrupt layer, changes nothing.
    """
    try:
        pointers = _section_pointers(snap, seeds)
        overview = _overview_pointer(snap, seeds)
    except SnapshotError:
        return False
    if overview is not None:
        pool.add(overview)
    if pointers is None:
        return False
    for cand in pool.rows():
        if cand.key() in from_rules and cand.evidence is None:
            cand.evidence = "index"
    pool.discard(lambda c: not (c.kind in ("doc", "rule") and c.evidence is None))
    for cand in pointers:
        pool.add(cand)
    return True


# --- H: history ---------------------------------------------------------------

def history(pool: Pool, snap: Snapshot, checkout: Path, seeds: Seeds) -> None:
    paths = seeds.paths()
    if not paths:
        return
    wanted = set(paths)
    keys = {module_of(p) for p in paths} | {WHOLE}
    for row in _context_rows(snap, "history", keys):
        target = str(row.get("path"))
        if target not in wanted:
            continue
        for change in row.get("changes") or []:
            if isinstance(change, dict):
                _similar(pool, target, change.get("pr"), str(change.get("sha") or ""),
                         str(change.get("title") or ""), change.get("age_days"),
                         bool(change.get("fix")) or bool(_FIX.search(str(change.get("title")
                                                                         or ""))),
                         evidence="index")
    for row in _context_rows(snap, "co_change", keys):
        target, partner = str(row.get("path")), str(row.get("partner") or "")
        if target in wanted and partner and is_test_path(partner):
            commits = row.get("commits")
            pool.add(Candidate(kind="guard", ref=partner, path=partner, evidence="co-change",
                               why=f"changed together with {target} before",
                               support=commits if isinstance(commits, int) else 1))
    _git_history(pool, checkout, paths)


def _similar(pool: Pool, target: str, pr: Any, sha: str, title: str, age: Any, fix: bool,
             evidence: str) -> None:
    number = pr if isinstance(pr, int) else None
    ref = f"#{number}" if number else sha[:12]
    if not ref:
        return
    pool.add(Candidate(kind="similar_pr", ref=ref, path=target,
                       why=f"{'a fix that ' if fix else ''}touched {target}: {title[:140]}",
                       pr=number, fix=fix, evidence=evidence,
                       age_days=round(float(age), 2) if isinstance(age, (int, float)) else None))


def _git_history(pool: Pool, checkout: Path, paths: list[str]) -> None:
    head = _git(checkout, "log", "-1", "--format=%ct")
    if not head or not head.strip().isdigit():
        return
    now = int(head.strip())
    out = _git(checkout, "log", "--no-merges", "--full-diff", "--name-only",
               f"-n{MAX_HISTORY_COMMITS}", "--format=%x00%H%x1f%P%x1f%ct%x1f%s", "--",
               *paths)
    if not out:
        return
    for record in out.split("\0")[1:]:
        head_line, _, body = record.partition("\n")
        parts = head_line.split("\x1f")
        if len(parts) != 4 or not parts[1].strip():
            continue  # the root commit adds everything; it is not a similar change
        sha, _parents, when, subject = parts
        files = [f for f in body.splitlines() if f.strip()]
        if len(files) > MAX_COMMIT_FILES:
            continue
        touched = [p for p in paths if p in files]
        if not touched:
            continue
        match = _PR.search(subject)
        age = max(now - int(when), 0) / 86_400 if when.isdigit() else None
        _similar(pool, touched[0], int(match.group(1)) if match else None, sha, subject, age,
                 bool(_FIX.search(subject)), evidence="git")
        for other in files:
            if other not in paths and is_test_path(other) and not pool.has("test", other):
                pool.add(Candidate(kind="guard", ref=other, path=other, evidence="co-change",
                                   why=f"changed together with {touched[0]} before",
                                   support=1))


# --- I and W: never cut -----------------------------------------------------------

def _overlaps(path: str, territory: Iterable[str]) -> str | None:
    clean = path.rstrip("/")
    for held in territory:
        if held == clean or held.startswith(clean + "/") or clean.startswith(held + "/"):
            return held
    return None


def in_flight(pool: Pool, staged: Any, territory: list[str]) -> str | int:
    """Layer I rows overlapping this step's territory; "UNKNOWN" when none was staged."""
    if not isinstance(staged, dict) or not isinstance(staged.get("rows"), list):
        return "UNKNOWN"
    listed = 0
    for row in staged["rows"]:
        if not isinstance(row, dict):
            continue
        files = [str(f) for f in row.get("files") or [] if isinstance(f, str)]
        hits = [h for h in (_overlaps(f, territory) for f in files) if h]
        if not hits:
            continue
        ref = str(row.get("ref") or row.get("title") or "")[:120]
        title = str(row.get("title") or "")[:160]
        pool.add(Candidate(kind="in_flight", ref=ref, path=hits[0],
                           why=f"{title}: edits {', '.join(sorted(set(hits))[:4])}"))
        listed += 1
    return listed


def cannot_push(pool: Pool, stage: dict, from_index: list[dict]) -> None:
    rows = [{"glob": WORKFLOW_GLOB,
             "why": "the forge credential cannot push workflow files: say so, do not try"}]
    for glob in stage.get("cannot_push") or []:
        if isinstance(glob, str) and glob.strip():
            rows.append({"glob": glob.strip(), "why": "a lane cannot push this path"})
    rows.extend(from_index)
    for glob in stage.get("hard_stop_paths") or []:
        if isinstance(glob, str) and glob.strip():
            rows.append({"glob": glob.strip(),
                         "why": "a hard-stop path: a change here is held for a human"})
    for row in rows:
        pool.add(Candidate(kind="cannot_push", ref=row["glob"][:200], path=row["glob"][:200],
                           why=row["why"]))


def normalise_bm25(pool: Pool) -> None:
    top = max((c.bm25 for c in pool.rows() if c.bm25), default=0.0)
    if top > 0:
        for cand in pool.rows():
            if cand.bm25:
                cand.bm25 = round(cand.bm25 / top, 4)

