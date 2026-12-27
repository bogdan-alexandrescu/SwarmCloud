#!/usr/bin/env python3
"""The document-layer benchmark's run: one command reproduces every number.

    python3 benchmarks/document-layer/run.py [--python PY] [--scratch DIR] [--keep]

It carries out METHOD.md as written, with no judgement during the run and no
language model anywhere:

  1. a standalone clone of the gold commit README.md names, holding its whole
     ancestry, in a scratch directory outside the repository (see `clone`);
  2. the REAL indexer on it (repo_index_extract.py, then repo_graph_shards.py
     write, which runs the markdown extractor and the overview renderer);
  3. the written snapshot staged and read through the REAL worker reader by
     the REAL `swarm-lookup` launcher (agent_worker.graphmcp.lookup);
  4. every question answered by the subcommand METHOD.md names, with
     arguments derived from the question's own fields, and the grep-and-read
     baseline answered by the fixed script below;
  5. score.py run over both; the overview measured; 300 edges sampled for a
     person to judge.

This file is standard library only. It runs the indexer and the lookup with
the repository's .venv interpreter (`--python`), which carries the pinned
tree-sitter grammars and the agent_worker package.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import importlib
import json
import math
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
INDEXER = REPO / "images" / "agent-runtime-indexer" / "repo-index"
sys.path.insert(0, str(HERE))
# score.py beside this file: its commit reader and heading lister.
score = importlib.import_module("score")

QUESTIONS = HERE / "questions.jsonl"
SEED = 20261207
SAMPLE_SIZE = 300
MAX_PAGES = 20
REPO_ID = "bench"
EXPLAINS_LIMIT = 3
BASELINE_HITS = 20
BASELINE_SECTIONS = 3
OVERVIEW_TOKENS = 1500
#: Lookups run four at a time. Each is its own `swarm-lookup` process over the
#: same read-only snapshot, so its output does not depend on the others; only
#: the wall time of the whole run does.
WORKERS = 4

# The baseline's fixed stopword list (METHOD.md section 5): words of four or
# more letters that carry no topic.
STOPWORDS = frozenset("""
about above after again against also another anything because been before being
below between both cannot could does doing done down during each either every
from further have having here how into itself just like many more most much must
need needs never next only other over same should since some still such than that
their them then there these they this those through under until upon very want
what when where whether which while whom whose will with within without would
your yours doc docs document documented written section explain explained
explains reasoning happens happen does says stated says
""".split())

_DOC = re.compile(r"(?:[\w.-]+/)*[\w.-]+\.mdx?")
_QUOTED = re.compile(r"(?:^|(?<=[\s(]))'(.+?)'(?=$|[\s).,?;:])")
_ROW = re.compile(r"^(\S+?):(\d+)(?:-(\d+))?  ")
_CUT = re.compile(r"^cut (\d+) of (\d+); next page: (.+)$")
_WORD = re.compile(r"[A-Za-z0-9_]+")


def tokens(size: int) -> int:
    return math.ceil(size / 4)


def run(argv: list[str], **kw: Any) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, check=False, **kw)


def must(argv: list[str], **kw: Any) -> subprocess.CompletedProcess:
    done = run(argv, **kw)
    if done.returncode != 0:
        raise SystemExit(f"run.py: {' '.join(argv[:3])} ... exited {done.returncode}:\n"
                         f"{done.stderr[-2000:]}")
    return done


# --------------------------------------------------------------- the index


def ensure_commit(sha: str) -> None:
    if run(["git", "-C", str(REPO), "cat-file", "-e", f"{sha}^{{commit}}"]).returncode != 0:
        must(["git", "-C", str(REPO), "fetch", "--depth=1", "origin", sha])


def _is_shallow(repo: Path) -> bool:
    done = must(["git", "-C", str(repo), "rev-parse", "--is-shallow-repository"])
    return done.stdout.strip() == "true"


def clone(tree: Path, sha: str) -> dict:
    """A standalone clone of `sha` with its WHOLE ancestry, checked out detached.

    The writer's history and rules layers (repo_index_history: `git log` over
    the 90 days before the indexed commit) feed the overview and the context
    shards. Indexed from a worktree of the running clone, they depended on how
    deep that clone's history happened to be (a `--depth=1` clone gives one
    commit, a full one gives the window), so the overview rows and the graph's
    bytes changed from one clone to another. A commit's ancestry is fixed by
    its sha, so a clone holding all of it makes the build a function of the
    gold commit alone. Objects come from the running clone when it is complete
    (not shallow) and holds the commit, else from its `origin`.
    """
    local = (not _is_shallow(REPO)
             and run(["git", "-C", str(REPO), "cat-file", "-e", f"{sha}^{{commit}}"]).returncode == 0)
    source = str(REPO) if local else must(["git", "-C", str(REPO), "remote", "get-url", "origin"]).stdout.strip()
    must(["git", "init", "-q", str(tree)])
    must(["git", "-C", str(tree), "fetch", "-q", "--no-tags", source, sha])
    must(["git", "-C", str(tree), "-c", "advice.detachedHead=false", "checkout", "-q", "--detach", sha])
    if _is_shallow(tree):
        raise SystemExit("run.py: the clone of the gold commit is shallow; its history layers would vary")
    commits = int(must(["git", "-C", str(tree), "rev-list", "--count", sha]).stdout.strip())
    # The source is recorded as a kind, never as a URL or a path.
    return {"shallow": False, "ancestor_commits": commits,
            "objects_from": "the running clone" if local else "its origin remote"}


_MARKDOWN_ALONE = """
import json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import repo_graph_shards as writer
document = json.loads(Path(sys.argv[2]).read_bytes())
start = time.perf_counter()
mined = writer.mine_markdown(Path(sys.argv[3]), document)
seconds = time.perf_counter() - start
print(json.dumps({"seconds": round(seconds, 2), "meta": mined.get("meta")}, sort_keys=True,
                 default=str))
"""

_LAUNCHER = """
import json, sys
from agent_worker.graphmcp.lookup import write_launcher
print(write_launcher(sys.argv[1], {"snapshot": sys.argv[2], "workdir": sys.argv[3]}))
"""

# The worker reader, every row of a markdown layer (lookup's own `_layer` and
# `_all_rows` over `Graph`, the `index` tool's pages).
_READ_LAYERS = """
import json, sys
from pathlib import Path
from agent_worker.graphmcp import lookup
graph = lookup.Graph(Path(sys.argv[1]))
out = {}
for layer in sys.argv[2:]:
    _block, keys = lookup._layer(graph, layer)
    rows, omitted = lookup._all_rows(graph, layer, keys)
    out[layer] = {"keys": len(keys), "rows": rows, "omitted": omitted}
print(json.dumps(out))
"""


def build(python: str, scratch: Path, tree: Path, sha: str) -> dict:
    out: dict[str, Any] = {"commit": sha, "lsp": "off (--no-lsp)"}
    index, graph = scratch / "repo-index.json", scratch / "repo-graph.json"
    start = time.perf_counter()
    must([python, str(INDEXER / "repo_index_extract.py"), "--repo", str(tree), "--out", str(index),
          "--graph-out", str(graph), "--no-lsp"])
    out["extract_seconds"] = round(time.perf_counter() - start, 1)
    store = scratch / "store"
    argv = [python, str(INDEXER / "repo_graph_shards.py"), "write", "--store", str(store),
            "--repo-id", REPO_ID, "--graph", str(graph), "--index", str(index),
            "--repo", str(tree), "--no-sweep"]
    if not _configured_tenant():
        argv[4:4] = ["--tenant", "bench"]
    start = time.perf_counter()
    done = must(argv)
    out["write_seconds"] = round(time.perf_counter() - start, 1)
    report = json.loads(done.stdout)
    out["writer_report_markdown"] = report.get("markdown") if isinstance(report, dict) else None
    alone = must([python, "-c", _MARKDOWN_ALONE, str(INDEXER), str(graph), str(tree)])
    out["markdown_alone"] = json.loads(alone.stdout)
    manifests = list(store.glob(f"tenants/*/repos/{REPO_ID}/graph/{sha}/manifest.json"))
    if len(manifests) != 1:
        raise SystemExit(f"run.py: expected one manifest for {sha}, found {len(manifests)}")
    snapshot = scratch / "snapshot"
    shutil.rmtree(snapshot, ignore_errors=True)
    (snapshot / "blobs").mkdir(parents=True)
    shutil.copyfile(manifests[0], snapshot / "manifest.json")
    blobs = manifests[0].parents[1] / "blobs"
    for blob in blobs.iterdir():
        shutil.copyfile(blob, snapshot / "blobs" / blob.name)
    manifest = json.loads((snapshot / "manifest.json").read_text())
    out["markdown_block"] = manifest.get("markdown")
    out["markdown_bytes"] = _layer_bytes(manifest.get("markdown_shards"), snapshot / "blobs")
    # Two layers stored under manifest keys of their own (METHOD.md, fourth run).
    for name in ("markdown_terms", "markdown_names"):
        out[f"{name}_bytes"] = _layer_bytes(manifest.get(f"{name}_shards"), snapshot / "blobs")
    out["graph_bytes"] = (manifest.get("bytes") or {})
    return out


def _configured_tenant() -> bool:
    try:
        raw = Path("/proc/1/environ").read_bytes()
    except OSError:
        raw = b""
    return any(e.startswith(b"TENANT_ID=") and len(e) > len(b"TENANT_ID=") for e in raw.split(b"\0")) \
        or bool(os.environ.get("TENANT_ID", "").strip())


def _layer_bytes(shards: Any, blobs: Path) -> dict:
    """Stored and raw bytes of every blob the markdown_shards block names, per layer."""
    out: dict[str, dict] = {}
    if not isinstance(shards, dict):
        return out
    for layer, entry in shards.items():
        digests = set(re.findall(r"[0-9a-f]{64}", json.dumps(entry)))
        stored = raw = 0
        for d in digests:
            for blob in blobs.glob(f"{d}*"):
                data = blob.read_bytes()
                stored += len(data)
                try:
                    raw += len(gzip.decompress(data))
                except OSError:
                    raw += len(data)
        out[layer] = {"blobs": len(digests), "stored_bytes": stored, "raw_bytes": raw}
    out["total"] = {k: sum(v[k] for v in out.values()) for k in ("blobs", "stored_bytes", "raw_bytes")}
    return out


# --------------------------------------------------------------- the lookups


class Lookup:
    def __init__(self, launcher: Path, tree: Path) -> None:
        self.launcher, self.tree = launcher, tree
        self.log: list[dict] = []

    def ask(self, argv: list[str]) -> tuple[int, str]:
        start = time.perf_counter()
        done = run([str(self.launcher), *argv], cwd=str(self.tree))
        seconds = round(time.perf_counter() - start, 2)
        text = done.stdout + done.stderr
        self.log.append({"argv": argv, "exit": done.returncode, "output": text,
                         "seconds": seconds})
        return done.returncode, text

    def paged(self, argv: list[str]) -> tuple[int, str]:
        code, text = self.ask(argv)
        whole = text
        for _ in range(MAX_PAGES - 1):
            last = text.rstrip("\n").rsplit("\n", 1)[-1]
            m = _CUT.match(last)
            if not m or int(m.group(1)) == 0:
                break
            words = shlex.split(m.group(3))[1:]
            code, text = self.ask(words)
            whole += text
        return code, whole


def rows_of(text: str) -> list[dict]:
    out = []
    for line in text.split("\n"):
        m = _ROW.match(line)
        if m:
            first = int(m.group(2))
            out.append({"path": m.group(1), "lines": [first, int(m.group(3) or first)],
                        "rest": line[m.end():]})
    return out


def parse_says(question: str) -> tuple[str | None, str | None]:
    doc = _DOC.search(question)
    name = _QUOTED.search(question)
    nm = name.group(1) if name else None
    if nm and " > " in nm:
        nm = nm.rsplit(" > ", 1)[-1]
    return (doc.group(0) if doc else None), nm


def answer_layer(q: dict, launcher: Path, tree: Path) -> tuple[dict, dict]:
    look = Lookup(launcher, tree)
    kind, extra = q["kind"], {}
    pointers: list[dict] = []
    output = None
    if kind in ("explains", "undocumented"):
        _code, text = look.ask(["doc-search", q["question"], "--limit", str(EXPLAINS_LIMIT)])
        pointers = [{"path": r["path"], "lines": r["lines"]} for r in rows_of(text)]
    elif kind == "says":
        doc, name = parse_says(q["question"])
        extra["parsed"] = {"doc": doc, "name": name}
        if doc is None and name is not None:
            _c, text = look.ask(["doc-search", name, "--limit", str(EXPLAINS_LIMIT)])
            found = rows_of(text)
            doc = found[0]["path"] if found else None
        elif name is None and doc is not None:
            _c, text = look.ask(["doc-search", q["question"], "--limit", str(EXPLAINS_LIMIT)])
            mine = [r for r in rows_of(text) if r["path"] == doc]
            if mine:
                title = mine[0]["rest"].split("  score ", 1)[0]
                name = title.rsplit(" > ", 1)[-1]
        extra["asked"] = {"doc": doc, "name": name}
        if doc and name:
            code, text = look.paged(["section", doc, name])
            if code == 0:
                printed = [(r["path"], r["lines"][0], line.split("  ", 1)[1] if "  " in line else "")
                           for line in text.split("\n") for r in rows_of(line + "\n")
                           if r["path"] == doc]
                if printed:
                    nums = [n for _p, n, _t in printed]
                    pointers = [{"path": doc, "lines": [min(nums), max(nums)]}]
                    output = "\n".join(t for _p, _n, t in printed)
                    extra["line_check"] = check_lines(look.tree, doc, printed)
            extra["section_exit"] = code
    elif kind == "names":
        subject = q["subject"]
        if "::" in subject:
            path, name = subject.split("::", 1)
            code, text = look.paged(["docs-for", name])
            if code == 3:
                cands = [r for r in rows_of(text) if r["path"] == path or r["path"].endswith("/" + path)]
                if len(cands) == 1:
                    code, text = look.paged(["docs-for", f"{cands[0]['path']}#{name}"])
                else:
                    text = ""
        else:
            code, text = look.paged(["docs-for", subject])
        extra["docs_for_exit"] = code
        pointers = [{"path": r["path"], "lines": r["lines"]} for r in rows_of(text)]
    size = sum(len(e["output"].encode("utf-8")) for e in look.log)
    ans: dict[str, Any] = {"id": q["id"], "pointers": pointers, "output_bytes": size}
    extra["seconds"] = round(sum(e["seconds"] for e in look.log), 2)
    if output is not None:
        ans["output"] = output
    if extra.get("line_check", {}).get("mismatched"):
        # METHOD.md section 3: a wrong line number makes the answer wrong.
        ans["pointers"] = []
    return ans, {"id": q["id"], "lookups": look.log, **extra}


def check_lines(tree: Path, doc: str, printed: list[tuple[str, int, str]]) -> dict:
    lines = (tree / doc).read_text(encoding="utf-8", errors="replace").split("\n")
    mismatched, withheld = [], []
    for _p, n, text in printed:
        if text.startswith(f"line {n} withheld"):
            withheld.append(n)
        elif n > len(lines) or lines[n - 1] != text:
            if n <= len(lines) and any(ord(c) < 32 and c != "\t" for c in lines[n - 1] + "\t"):
                continue
            if n <= len(lines) and text == lines[n - 1].replace("\t", "\\t"):
                continue
            mismatched.append(n)
    return {"printed": len(printed), "mismatched": mismatched, "withheld": withheld}


# --------------------------------------------------------------- the baseline


class Docs:
    """The tracked Markdown at the gold commit, with score.py's heading lister."""

    def __init__(self, tree: Path) -> None:
        listed = must(["git", "-C", str(tree), "ls-files", "--", "*.md", "*.mdx"]).stdout.split("\n")
        self.paths = sorted(p for p in listed if p and (tree / p).is_file())
        self.text = {p: (tree / p).read_text(encoding="utf-8", errors="replace") for p in self.paths}
        self.lines = {p: t.split("\n") for p, t in self.text.items()}
        self._heads: dict[str, list] = {}

    def heads(self, path: str) -> list:
        if path not in self._heads:
            self._heads[path] = score.headings(self.text[path])
        return self._heads[path]

    def section(self, path: str, line: int) -> tuple[int, int]:
        hs = self.heads(path)
        inside = [h for h in hs if h.line <= line <= h.own_end]
        if inside:
            return inside[-1].line, inside[-1].own_end
        first = hs[0].line - 1 if hs else len(self.lines[path])
        return 1, max(first, 1)

    def read(self, path: str, first: int, last: int) -> str:
        return "".join(f"{n}\t{self.lines[path][n - 1]}\n" for n in range(first, last + 1)
                       if n <= len(self.lines[path]))

    def grep(self, patterns: list[re.Pattern], paths: list[str] | None = None) -> list[tuple[str, int, int]]:
        """(path, line, distinct patterns matched) for every line matching any."""
        out = []
        for p in paths or self.paths:
            for i, line in enumerate(self.lines[p], 1):
                n = sum(1 for pat in patterns if pat.search(line))
                if n:
                    out.append((p, i, n))
        return out

    def hit(self, path: str, line: int) -> str:
        return f"{path}:{line}:{self.lines[path][line - 1]}\n"


def key_terms(question: str) -> list[str]:
    seen: list[str] = []
    for w in _WORD.findall(question):
        w = w.lower()
        if len(w) >= 4 and w not in STOPWORDS and w not in seen:
            seen.append(w)
    return seen


def _bounded(term: str, flags: int = re.I) -> re.Pattern:
    return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?![A-Za-z0-9_])", flags)


def answer_baseline(q: dict, docs: Docs) -> dict:
    kind = q["kind"]
    read: list[str] = []
    pointers: list[dict] = []
    output = None
    if kind in ("explains", "undocumented"):
        pats = [_bounded(t) for t in key_terms(q["question"])]
        hits = sorted(docs.grep(pats), key=lambda h: (-h[2], h[0], h[1]))[:BASELINE_HITS]
        read += [docs.hit(p, n) for p, n, _ in hits]
        gold = [(g["path"], g["lines"]) for g in q["gold"]]
        seen: list[tuple[str, int, int]] = []
        for p, n, _ in hits:
            a, b = docs.section(p, n)
            if (p, a, b) in seen:
                continue
            seen.append((p, a, b))
            read.append(docs.read(p, a, b))
            pointers.append({"path": p, "lines": [a, b]})
            # The brief's stopping rule: stop once a read section overlaps gold.
            if any(p == gp and a <= gl[1] and gl[0] <= b for gp, gl in gold):
                break
            if len(seen) >= BASELINE_SECTIONS:
                break
    elif kind == "says":
        doc, name = parse_says(q["question"])
        if doc is None and name is not None:
            hits = docs.grep([re.compile(re.escape(name), re.I)])[:BASELINE_HITS]
            read += [docs.hit(p, n) for p, n, _ in hits]
            doc = hits[0][0] if hits else None
        if doc is not None and doc in docs.text:
            if name is None:
                pats = [_bounded(t) for t in key_terms(q["question"])]
                hits = sorted(docs.grep(pats, [doc]), key=lambda h: (-h[2], h[0], h[1]))[:BASELINE_HITS]
                read += [docs.hit(p, n) for p, n, _ in hits]
                if hits:
                    a, b = docs.section(doc, hits[0][1])
                    read.append(docs.read(doc, a, b))
                    pointers = [{"path": doc, "lines": [a, b]}]
                    output = "\n".join(docs.lines[doc][a - 1:b])
            else:
                hits = docs.grep([re.compile(re.escape(name), re.I)], [doc])[:BASELINE_HITS]
                read += [docs.hit(p, n) for p, n, _ in hits]
                heading_lines = {h.line for h in docs.heads(doc)}
                at = next((n for _p, n, _ in hits if n in heading_lines), hits[0][1] if hits else None)
                if at is not None:
                    a, b = docs.section(doc, at)
                    read.append(docs.read(doc, a, b))
                    pointers = [{"path": doc, "lines": [a, b]}]
                    output = "\n".join(docs.lines[doc][a - 1:b])
    elif kind == "names":
        subject = q["subject"]
        name = subject.split("::", 1)[1] if "::" in subject else subject.rsplit("/", 1)[-1]
        hits = docs.grep([_bounded(name, 0)])
        read += [docs.hit(p, n) for p, n, _ in hits]
        seen_sections: list[tuple[str, int, int]] = []
        for p in sorted({h[0] for h in hits}):
            read += [f"{i}:{line}\n" for i, line in enumerate(docs.lines[p], 1) if line.startswith("#")]
        for p, n, _ in sorted(hits, key=lambda h: (h[0], h[1])):
            a, b = docs.section(p, n)
            if (p, a, b) not in seen_sections:
                seen_sections.append((p, a, b))
        pointers = [{"path": p, "lines": [a, b]} for p, a, b in seen_sections]
    ans: dict[str, Any] = {"id": q["id"], "pointers": pointers,
                           "output_bytes": sum(len(r.encode("utf-8")) for r in read)}
    if output is not None:
        ans["output"] = output
    return ans


# --------------------------------------------------------------- overview, edges


_NAMED = re.compile(r"  named ('(?:[^']|'\\'')*'|\S+) as \d+ other")


def listed_pages(listing: str) -> list[tuple[str, str]]:
    """(community id, page name) of every `overview --all` row. A row whose
    name another community shares opens by id and carries the name in its
    `named '<name>' as N other...` note (METHOD.md, "Second run")."""
    out = []
    for line in listing.split("\n"):
        if line.startswith("swarm-lookup overview "):
            cmd, rest = line.split("  ", 1)
            named = _NAMED.search("  " + rest)
            name = shlex.split(named.group(1))[0] if named else " ".join(shlex.split(cmd)[2:])
            out.append((rest.split()[0], name))
    return out


def measure_overview(look: Lookup, tree: Path) -> dict:
    look.log = []
    code, text = look.paged(["overview"])
    size = len(text.encode("utf-8"))
    map_log = list(look.log)
    look.log = []
    code_all, listing = look.paged(["overview", "--all"])
    names = [name for _ident, name in listed_pages(listing)]
    tracked = set(must(["git", "-C", str(tree), "ls-files"]).stdout.split("\n"))
    dirs = {"/".join(p.split("/")[:i]) for p in tracked for i in range(1, p.count("/") + 1)}
    missing = [n for n in names if n.rstrip("/") not in tracked and n.rstrip("/") not in dirs]
    # The names the map itself prints, checked the same way.
    in_map = [m.group(1) for m in map(_MAP_NAME.match, text.split("\n")) if m]
    map_missing = [n for n in in_map if n.rstrip("/") not in tracked and n.rstrip("/") not in dirs]
    return {"map_exit": code, "map_bytes": size, "map_tokens": tokens(size),
            "map_within_bar": tokens(size) <= OVERVIEW_TOKENS, "map": text,
            "map_lookups": [e["argv"] for e in map_log],
            "all_exit": code_all, "names": names, "names_not_paths": missing,
            "map_names": in_map, "map_names_not_paths": map_missing,
            "listing": listing}


def sample_edges(edges: list[dict], tree: Path) -> list[dict]:
    by_kind: dict[str, list[dict]] = {}
    for e in edges:
        by_kind.setdefault(str(e.get("evidence")), []).append(e)
    for k in by_kind:
        by_kind[k].sort(key=lambda e: (str(e.get("from")), str(e.get("to")), int(e.get("line") or 0)))
    share = {k: 0 for k in by_kind}
    left = SAMPLE_SIZE
    open_kinds = sorted(by_kind)
    while left > 0 and open_kinds:
        each, extra = divmod(left, len(open_kinds))
        placed = 0
        for i, k in enumerate(open_kinds):
            want = each + (1 if i < extra else 0)
            take = min(want, len(by_kind[k]) - share[k])
            share[k] += take
            placed += take
        left -= placed
        open_kinds = [k for k in open_kinds if share[k] < len(by_kind[k])]
        if placed == 0:
            break
    rng = random.Random(SEED)
    picked: list[dict] = []
    for k in sorted(by_kind):
        picked += rng.sample(by_kind[k], share[k])
    cache: dict[str, list[str]] = {}
    out = []
    for n, e in enumerate(picked, 1):
        src = str(e.get("from")).split("#", 1)[0]
        line = int(e.get("line") or 0)
        if src not in cache:
            f = tree / src
            cache[src] = f.read_text(encoding="utf-8", errors="replace").split("\n") if f.is_file() else []
        text = cache[src][line - 1] if 0 < line <= len(cache[src]) else ""
        target = str(e.get("to"))
        token = target.split("#", 1)[1] if "#" in target else target
        token = re.split(r"[/.]", token.rstrip("/"))[-1] if "#" in target else token.rstrip("/").rsplit("/", 1)[-1]
        if "#" in target and str(e.get("kind")) == "names_symbol":
            token = target.split("#", 1)[1].split("@", 1)[0].rsplit(".", 1)[-1]
        out.append({"n": n, "evidence": e.get("evidence"), "kind": e.get("kind"),
                    "confidence": e.get("confidence"), "from": e.get("from"), "to": target,
                    "line": line, "source_line": text.strip()[:300],
                    "automated_check": "target-named" if token and token.lower() in text.lower()
                    else "target-not-literal"})
    return out


#: The columns a reader of the sample fills, never this harness.
VERDICTS = ("person_verdict", "agent_verdict", "agent_reason")
#: What makes a drawn row the same edge as a committed one (METHOD.md, fourth run).
SAME_EDGE = ("evidence", "kind", "from", "to", "line", "source_line")


def cell(v: Any) -> str:
    return str("" if v is None else v).replace("\t", " ").replace("\n", " ")


def keep_verdicts(path: Path, rows: list[dict]) -> dict:
    """Give each drawn row the verdicts the file at `path` holds for the same
    edge, and count the rows that kept an agent's verdict and those with none."""
    held: dict[tuple[str, ...], dict[str, str]] = {}
    if path.is_file():
        head, *lines = path.read_text(encoding="utf-8").rstrip("\n").split("\n")
        for line in lines:
            old = dict(zip(head.split("\t"), line.split("\t")))
            held[tuple(old.get(c, "") for c in SAME_EDGE)] = old
    for row in rows:
        old = held.get(tuple(cell(row.get(c)) for c in SAME_EDGE), {})
        row.update({c: old.get(c, "") for c in VERDICTS})
    kept = sum(1 for row in rows if row["agent_verdict"])
    return {"rows": len(rows), "agent_verdict_kept": kept, "no_agent_verdict": len(rows) - kept}


def write_tsv(path: Path, rows: list[dict]) -> None:
    cols = ["n", "evidence", "kind", "confidence", "from", "to", "line", "source_line",
            "person_verdict", "automated_check", "agent_verdict", "agent_reason"]

    body = ["\t".join(cols)] + ["\t".join(cell(r.get(c, "")) for c in cols) for r in rows]
    path.write_text("\n".join(body) + "\n", encoding="utf-8")


# --------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the document-layer benchmark (METHOD.md).")
    parser.add_argument("--python", default=str(REPO / ".venv" / "bin" / "python"),
                        help="the interpreter with tree-sitter and agent_worker (default: .venv)")
    parser.add_argument("--scratch", default=str(Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
                                                 / "doc-layer-bench"))
    parser.add_argument("--keep", action="store_true", help="keep the scratch directory")
    args = parser.parse_args(argv)
    sha = score._commit_from_readme()
    scratch = Path(args.scratch).resolve()
    if scratch == REPO or REPO in scratch.parents:
        raise SystemExit("run.py: the scratch directory must be outside the repository")
    tree = scratch / "tree"
    # score.py reads the gold commit's files from this repository (`git show`).
    ensure_commit(sha)
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    try:
        history = clone(tree, sha)
        built = build(args.python, scratch, tree, sha)
        built["clone"] = history
        launcher = Path(must([args.python, "-c", _LAUNCHER, str(scratch / "agent"),
                              str(scratch / "snapshot"), str(tree)]).stdout.strip())
        questions = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]
        with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
            reading = pool.submit(must, [args.python, "-c", _READ_LAYERS,
                                         str(scratch / "agent" / "graph-lookup.json"),
                                         "sections", "doc_edges"])
            overview = pool.submit(measure_overview, Lookup(launcher, tree), tree)
            futures = [pool.submit(answer_layer, q, launcher, tree) for q in questions]
            pairs = [f.result() for f in futures]
            layers = json.loads(reading.result().stdout)
            built["overview"] = overview.result()
        answers = [a for a, _log in pairs]
        logs = [log for _a, log in pairs]
        sections, edges = layers["sections"]["rows"], layers["doc_edges"]["rows"]
        evidence: dict[str, int] = {}
        for e in edges:
            evidence[str(e.get("evidence"))] = evidence.get(str(e.get("evidence")), 0) + 1
        built["read_back"] = {"sections": len(sections), "edges": len(edges),
                              "sections_omitted": layers["sections"]["omitted"],
                              "edges_omitted": layers["doc_edges"]["omitted"],
                              "edges_by_evidence": dict(sorted(evidence.items())),
                              "documents": len({s.get("path") for s in sections})}
        docs = Docs(tree)
        baseline = [answer_baseline(q, docs) for q in questions]
        timings: dict[str, list[float]] = {}
        for log in logs:
            for e in log["lookups"]:
                timings.setdefault(e["argv"][0], []).append(e["seconds"])
        built["lookup_seconds"] = {k: {"calls": len(v), "median": sorted(v)[len(v) // 2],
                                       "max": max(v)} for k, v in sorted(timings.items())}
        built["line_checks"] = {log["id"]: log["line_check"] for log in logs if "line_check" in log}
        write_jsonl(HERE / "answers-layer.jsonl", answers)
        write_jsonl(HERE / "answers-baseline.jsonl", baseline)
        write_jsonl(HERE / "lookups.jsonl", logs)
        sample = sample_edges(edges, tree)
        built["edge_sample"] = keep_verdicts(HERE / "edge-sample.tsv", sample)
        write_tsv(HERE / "edge-sample.tsv", sample)
        (HERE / "build.json").write_text(json.dumps(built, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        scorer = [sys.executable, str(HERE / "score.py"), "score", "--answers", str(HERE / "answers-layer.jsonl"),
                  "--baseline", str(HERE / "answers-baseline.jsonl")]
        (HERE / "score-layer.txt").write_text(must(scorer).stdout, encoding="utf-8")
        (HERE / "score-layer.json").write_text(must([*scorer, "--json"]).stdout, encoding="utf-8")
        (HERE / "score-baseline.txt").write_text(
            must([sys.executable, str(HERE / "score.py"), "score", "--answers",
                  str(HERE / "answers-baseline.jsonl")]).stdout, encoding="utf-8")
        scored = json.loads((HERE / "score-layer.json").read_text(encoding="utf-8"))
        (HERE / "diagnosis.json").write_text(json.dumps(
            diagnose(questions, scored, answers, logs, sections, built), indent=2,
            sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
        print((HERE / "score-layer.txt").read_text(encoding="utf-8").split("\n\n", 1)[-1])
        print(json.dumps({k: built[k] for k in ("extract_seconds", "write_seconds", "read_back")}, indent=2))
        ov = built["overview"]
        print(f"edge sample: {built['edge_sample']}")
        print(f"overview: {ov['map_tokens']} tokens (bar {OVERVIEW_TOKENS}); "
              f"{len(ov['names'])} page names, {len(ov['names_not_paths'])} not a path")
    finally:
        if not args.keep:
            shutil.rmtree(scratch, ignore_errors=True)
    return 0


_EVIDENCE = re.compile(r"names (it|`[^`]*`) \(([a-z-]+) ([0-9.]+)\)")
_MAP_NAME = re.compile(r"^overview/\*:\d+  - `([^`]+)` `(c\d+)`")


def diagnose(questions: list[dict], scored: dict, answers: list[dict], logs: list[dict],
             sections: list[dict], built: dict) -> dict:
    """Why each design question the layer got wrong was wrong, read mechanically
    from the index's rows and what the lookups printed (no judgement)."""
    indexed_docs = {str(s.get("path")) for s in sections}
    starts = {(str(s.get("path")), (s.get("lines") or [0])[0]) for s in sections}
    by_id = {q["id"]: q for q in questions}
    ans = {a["id"]: a for a in answers}
    log = {entry["id"]: entry for entry in logs}
    out: dict[str, Any] = {"questions": {}}
    gold_total = gold_indexed = 0
    for q in questions:
        for g in q["gold"]:
            gold_total += 1
            gold_indexed += (g["path"], g["heading_line"]) in starts
    out["gold_sections_in_index"] = {"indexed": gold_indexed, "total": gold_total}
    for row in scored["questions"]:
        q = by_id[row["id"]]
        if row["correct"] or q["kind"] == "undocumented":
            continue
        gold = [{"path": g["path"], "heading_line": g["heading_line"],
                 "heading": " > ".join(g["heading"]),
                 "doc_indexed": g["path"] in indexed_docs,
                 "section_indexed": (g["path"], g["heading_line"]) in starts,
                 "evidence": g["evidence"]} for g in q["gold"]]
        entry: dict[str, Any] = {"kind": q["kind"], "gold": gold}
        printed = "".join(e["output"] for e in log[q["id"]]["lookups"])
        if q["kind"] == "explains":
            entry["printed_rows"] = [f"{r['path']}:{r['lines'][0]}-{r['lines'][1]}  {r['rest'][:160]}"
                                     for r in rows_of(printed)][:3]
            entry["cause"] = ("gold document has no section in the index" if not all(g["doc_indexed"] for g in gold)
                              else "gold section indexed but not in doc-search's first three")
        elif q["kind"] == "says":
            entry["asked"] = log[q["id"]].get("asked")
            entry["section_exit"] = log[q["id"]].get("section_exit")
            last = [line for line in printed.split("\n") if line.startswith(("unknown", "ambiguous"))]
            entry["printed_note"] = last[:2]
            g = gold[0]
            if entry["asked"] and entry["asked"].get("name") is None:
                entry["cause"] = "no section name in the question; the doc-search fallback found no row in the document"
            elif not g["doc_indexed"]:
                entry["cause"] = "gold document has no section in the index"
            elif entry["section_exit"] == 4:
                entry["cause"] = "document indexed; the section name as the question gives it matched no heading"
            else:
                entry["cause"] = "printed, but not the gold lines"
        else:
            rows = rows_of(printed)
            gold_pointers = [(g["path"], g["lines"]) for g in q["gold"]]
            missed = [g for g, gp in zip(gold, q["gold"])
                      if not any(p["path"] == gp["path"] and p["lines"][0] <= gp["lines"][1]
                                 and gp["lines"][0] <= p["lines"][1] for p in ans[q["id"]]["pointers"])]
            false_rows = [r for r in rows if not any(r["path"] == gpath and r["lines"][0] <= gl[1]
                                                     and gl[0] <= r["lines"][1] for gpath, gl in gold_pointers)]
            kinds: dict[str, int] = {}
            for r in false_rows:
                m = _EVIDENCE.search(r["rest"])
                key = ("text match" if "  text match: " in r["rest"] else "unparsed") if not m else (("the subject" if m.group(1) == "it" else "another target")
                                                + f", {m.group(2)}")
                kinds[key] = kinds.get(key, 0) + 1
            entry["docs_for_exit"] = log[q["id"]].get("docs_for_exit")
            entry["missed"] = missed
            entry["false_pointers_by_edge"] = dict(sorted(kinds.items()))
            entry["false_rows"] = [f"{r['path']}:{r['lines'][0]}-{r['lines'][1]}  {r['rest'][:160]}"
                                   for r in false_rows][:8]
        out["questions"][q["id"]] = entry
    names_missed = [g for e in out["questions"].values() if e["kind"] == "names" for g in e["missed"]]
    out["names_missed_by_cause"] = {
        "gold document has no section in the index": sum(1 for g in names_missed if not g["doc_indexed"]),
        "gold document indexed": sum(1 for g in names_missed if g["doc_indexed"]),
    }
    totals: dict[str, int] = {}
    for e in out["questions"].values():
        for k, v in (e.get("false_pointers_by_edge") or {}).items():
            totals[k] = totals.get(k, 0) + v
    out["names_false_pointers_by_edge"] = dict(sorted(totals.items()))
    causes: dict[str, dict[str, int]] = {}
    for e in out["questions"].values():
        if "cause" in e:
            causes.setdefault(e["kind"], {})
            causes[e["kind"]][e["cause"]] = causes[e["kind"]].get(e["cause"], 0) + 1
    out["causes"] = causes
    ov = built["overview"]
    map_rows = [line for line in ov["map"].split("\n") if line.startswith("overview/*:")]
    map_names = [(m.group(1), m.group(2)) for m in map(_MAP_NAME.match, map_rows) if m]
    listed = dict(listed_pages(ov["listing"]))
    heading = re.search(r"(\d+) communities", ov["map"])
    out["overview"] = {
        "map_row_text_bytes": sum(len(r.split("  ", 1)[1].encode("utf-8")) + 1 for r in map_rows),
        "map_row_text_tokens": tokens(sum(len(r.split("  ", 1)[1].encode("utf-8")) + 1 for r in map_rows)),
        "communities_in_map_heading": int(heading.group(1)) if heading else None,
        "pages_listed_by_all": len(listed),
        "map_names_not_listed_by_all": [f"{n} {c}" for n, c in map_names if c not in listed],
        "map_and_all_disagree": [f"{c}: map {n!r}, --all {listed[c]!r}" for n, c in map_names
                                 if c in listed and listed[c] != n],
    }
    return out


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows),
                    encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
