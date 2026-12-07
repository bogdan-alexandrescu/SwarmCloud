"""`swarm-lookup`: the code graph as a shell command (graph_shape `terse`).

    swarm-lookup def NAME
    swarm-lookup callers NAME [--depth N]
    swarm-lookup callees NAME
    swarm-lookup tests NAME|FILE
    swarm-lookup importers FILE|MODULE
    swarm-lookup outline FILE
    swarm-lookup section FILE NAME|START-END
    swarm-lookup affected FILE...
    (each takes --limit N and --offset N)

WHY. Measured on this platform: steps that had the code graph called it in 62
of 903 cases, while text searches were 53 to 71 percent of build-step tool
calls. The graph is precise (language-server edges) but reached the agent as a
JSON tool behind a skill, and agents work in the shell with grep and file
reads. This is the graph in that shape: a command, plain lines, the same
answers.

THE SAME HANDLERS, THE SAME DELIVERY. Every answer is `tools.HANDLERS
["lookup"]`, asked through the very servers the MCP tool uses: the staged
snapshot's `GraphServer`, or the pod's `ShimServer`, which posts the call to
the shared graph service with the step's own ticket and marks it from the
step's own checkout. No new network path, no other workspace's data.

WHERE IT READS FROM, AND NOTHING ELSE. The runner writes, beside the CLI's
settings (`claude_code.SETTINGS_DIR_NAME`, outside the checkout), the step's
delivery (`DELIVERY_NAME`: the snapshot, or the pin, ticket file and service
URL, and the checkout) and a launcher, `bin/swarm-lookup`, that finds that file
from its OWN location. No argument names a repository, snapshot, URL, ticket
or workspace, and no environment variable is read: `SWARM_GRAPH_URL` an agent
exports does not move the call, and `-I` drops PYTHONPATH (invariant 9: the
command reads only what the step's staged snapshot or ticket allows). The one
repository is the step's own; an additional repository's graph stays with the
MCP shim's `repo` argument.

OUTPUT, THE SAME FOR EVERY SUBCOMMAND:

    snapshot <sha12>; behind the checkout by N commits; changed since the index N; dirty N
    path:line  kind  name  [one short extra]  [heuristic: ast]  [stale: why]
    ...
    possibly incomplete: N of M edges are heuristic      (only when one is)
    cut K of TOTAL; next page: swarm-lookup ... --offset X

Rows are sorted by path, then line (the handler's order), so one snapshot
gives one answer. At most `DEFAULT_LIMIT` rows or `DEFAULT_CHARS` characters a
page by default (`--limit` scales both). Zero results print `unknown: not in
the index` and exit `EXIT_UNKNOWN`, never an empty success; a name several
symbols match prints them and exits `EXIT_AMBIGUOUS`. `section` prints exact
source lines from the step's checkout, numbered, and a line naming the ranges
of the file it did not print; `outline` prints the file's symbols with their
line ranges and nothing else. A row on a path changed since the index or
dirtied in this step says `stale`, as the tools' rows do.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

from agent_worker.graphmcp import shim, tools
from agent_worker.graphmcp.freshness import Freshness
from agent_worker.graphmcp.server import GraphServer
from agent_worker.graphmcp.snapshot import Snapshot, SnapshotError, load_freshness_record

#: The command's name on the agent's PATH (the owner's question in the step's
#: questions.json; `swarm-` as `swarm-handoff` and `swarm-test-browsers`).
COMMAND = "swarm-lookup"
#: The runner's delivery file and the launcher's directory, both beside the
#: CLI's settings, never in the checkout.
DELIVERY_NAME = "graph-lookup.json"
BIN_DIR_NAME = "bin"
#: The delivery's only keys: a staged snapshot, or a served pin, ticket file
#: and URL; and the checkout the rows are marked from.
DELIVERY_KEYS = ("snapshot", "workdir", "pin", "ticket_file", "url")
#: A page: 60 rows or 6,000 characters by default; `--limit N` allows N rows
#: and N * 100 characters.
DEFAULT_LIMIT = 60
DEFAULT_CHARS = 6000
MAX_LIMIT = 1000
#: A page is read from the server 4 KiB at a time; never more than this many
#: server pages for one page of output.
MAX_SERVER_PAGES = 400
#: One extra on a row is cut to this many characters.
EXTRA_CHARS = 120

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_AMBIGUOUS = 3
EXIT_UNKNOWN = 4
EXIT_UNAVAILABLE = 5

UNKNOWN = "unknown: not in the index"
NO_GRAPH = "no code graph for this step: {why}"
_RANGE = re.compile(r"^(\d+)(?:-(\d+))?$")

Transport = Callable[[str, bytes, dict[str, str], float], tuple[int, bytes]]


class Unavailable(Exception):
    """The graph could not answer; said, never an empty success."""


class Usage(Exception):
    """An argument the command does not take."""


# --- the launcher the runner writes ---------------------------------------------

def _replace(path: Path, text: str, mode: int) -> None:
    """Write `path` by rename, never through a link an agent left there."""
    if path.is_symlink() or path.is_dir():
        raise OSError(f"{path.name} is not a regular file")
    tmp = path.with_name(f".{path.name}.tmp")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


LAUNCHER = '''#!{python} -I
"""{command}: the code graph as a shell command (agent_worker.graphmcp.lookup).
Reads this step's graph delivery beside this directory; takes no path."""
import sys

from agent_worker.graphmcp.lookup import launch

sys.exit(launch(__file__, sys.argv[1:]))
'''


def write_launcher(directory: Path | str, delivery: Mapping[str, Any]) -> Path:
    """Write the step's delivery and `bin/swarm-lookup` under `directory`;
    return the launcher. Only `DELIVERY_KEYS` are kept."""
    directory = Path(directory)
    if directory.is_symlink():
        directory.unlink()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    kept = {k: str(delivery[k]) for k in DELIVERY_KEYS if delivery.get(k)}
    _replace(directory / DELIVERY_NAME, json.dumps(kept, indent=2) + "\n", 0o600)
    bin_dir = directory / BIN_DIR_NAME
    if bin_dir.is_symlink() or bin_dir.is_file():
        bin_dir.unlink()
    bin_dir.mkdir(mode=0o700, exist_ok=True)
    launcher = bin_dir / COMMAND
    _replace(launcher, LAUNCHER.format(python=sys.executable, command=COMMAND), 0o500)
    return launcher


def remove_launcher(directory: Path | str) -> None:
    """Remove what `write_launcher` wrote (a checkpoint carries `work/`)."""
    directory = Path(directory)
    for path in (directory / DELIVERY_NAME, directory / BIN_DIR_NAME / COMMAND):
        if path.is_symlink() or path.is_file():
            path.unlink()


def launch(script: str, argv: list[str]) -> int:
    """The launcher's entry: the delivery beside the launcher's own directory."""
    delivery = Path(script).resolve().parent.parent / DELIVERY_NAME
    return main(argv, delivery_file=delivery)


# --- asking the graph -------------------------------------------------------------

class Graph:
    """The step's graph server, asked in process: `GraphServer` over the staged
    snapshot or `ShimServer` in front of the service."""

    def __init__(self, delivery_file: Path, *, transport: Transport | None = None) -> None:
        try:
            raw = Path(delivery_file).read_text(encoding="utf-8")
            delivery = json.loads(raw)
        except (OSError, ValueError):
            raise Unavailable(NO_GRAPH.format(why="the worker staged or served none")) from None
        if not isinstance(delivery, dict):
            raise Unavailable(NO_GRAPH.format(why="its delivery is unreadable"))
        workdir = delivery.get("workdir") or None
        self.workdir = Path(workdir) if workdir else None
        self._next = 0
        if delivery.get("snapshot"):
            try:
                record = load_freshness_record(delivery["snapshot"])
                snap = Snapshot(delivery["snapshot"],
                                manifest_digest=(record or {}).get("manifest_digest"))
            except SnapshotError as exc:
                raise Unavailable(NO_GRAPH.format(why=str(exc)[:200])) from None
            freshness = Freshness.establish(snap.commit_sha, workdir=self.workdir, record=record)
            self.server: Any = GraphServer(snap, freshness)
        elif delivery.get("pin") and delivery.get("ticket_file"):
            try:
                pin = shim.load_pin(delivery["pin"])
                # The worker's URL from the delivery, never the environment.
                url = shim.service_url({shim.URL_ENV: str(delivery.get("url") or "")})
            except ValueError as exc:
                raise Unavailable(NO_GRAPH.format(why=str(exc)[:200])) from None
            freshness = Freshness.establish(pin["index_sha"], workdir=self.workdir, record=pin)
            self.server = shim.ShimServer(freshness, ticket=shim.TicketFile(delivery["ticket_file"]),
                                          index_sha=pin["index_sha"], url=url,
                                          transport=transport or shim.http_transport)
        else:
            raise Unavailable(NO_GRAPH.format(why="its delivery names no graph"))

    def ask(self, arguments: dict) -> dict:
        """One page of the `lookup` handler's answer. Raises Unavailable."""
        self._next += 1
        response = self.server.handle({"jsonrpc": "2.0", "id": self._next,
                                       "method": "tools/call",
                                       "params": {"name": "lookup", "arguments": arguments}})
        try:
            if "error" in response:
                raise Unavailable(str(response["error"].get("message"))[:300])
            answer = json.loads(response["result"]["content"][0]["text"])
        except (TypeError, KeyError, IndexError, ValueError, AttributeError):
            raise Unavailable("the graph's answer could not be read") from None
        if not isinstance(answer, dict):
            raise Unavailable("the graph's answer could not be read")
        if "error" in answer:
            self.freshness = answer.get("freshness") or {}
            raise Unavailable(str(answer["error"])[:300])
        return answer


# --- formatting ---------------------------------------------------------------------

def visible(text: Any) -> str:
    """`text` with every control character (newline, carriage return, C0, C1,
    DEL, the Unicode line and paragraph separators) as a visible escape, so a
    field from the repository can never start a line of its own."""
    return "".join(
        f"\\x{ord(c):02x}" if ord(c) < 0x100 and (ord(c) < 0x20 or 0x7f <= ord(c) < 0xa0)
        else f"\\u{ord(c):04x}" if c in "\u2028\u2029" else c
        for c in str(text))


def header(block: Mapping[str, Any], head: Mapping[str, Any] | None = None) -> str:
    """The first line: the snapshot's commit and whether it is behind the checkout."""
    sha = str(block.get("index_sha") or "unknown")[:12]
    behind = block.get("behind_by")
    if isinstance(behind, int) and behind > 0:
        where = f"behind the checkout by {behind} commit{'s' if behind != 1 else ''}"
    elif behind == 0:
        where = "not behind the checkout"
    else:
        where = "behind the checkout: unknown"
    parts = [f"snapshot {sha}", where,
             f"changed since the index {block.get('changed_since_index', 'unknown')}",
             f"dirty {block.get('dirty', 'unknown')}"]
    if head and head.get("stale"):
        what = head.get("symbol") or head.get("file")
        parts.append(f"{what} stale: {head['stale']}")
    if block.get("note"):
        parts.append(f"note: {str(block['note'])[:200]}")
    return visible("; ".join(parts))


def _ranged(row: Mapping[str, Any]) -> str:
    end = row.get("end")
    line = row.get("line") or 0
    return f"{row.get('path')}:{line}-{end}" if end else f"{row.get('path')}:{line}"


def format_row(op: str, row: Mapping[str, Any]) -> str:
    """One row as `path:line  kind  name` and its short extras."""
    if "omitted" in row:
        return visible(f"?:0  omitted  {str(row['omitted']).replace(' ', '_')}")
    ranged = op in ("def", "outline", "section") or row.get("kind") == "module"
    where = _ranged(row) if ranged else f"{row.get('path')}:{row.get('line') or 0}"
    parts = [where, str(row.get("kind") or "symbol"), str(row.get("name") or "")]
    extras: list[str] = []
    if row.get("sig"):
        extras.append(str(row["sig"]))
    if row.get("at"):
        extras.append(f"called at line {row['at']}")
    if row.get("depth"):
        extras.append(f"depth {row['depth']} via {row.get('via')}")
    if row.get("of"):
        extras.append(f"of {row['of']}")
    if row.get("confidence") is not None:
        extras.append(f"confidence {row['confidence']}")
    if row.get("evidence"):
        extras.append(f"heuristic: {row['evidence']}")
    if row.get("stale"):
        extras.append(f"stale: {row['stale']}")
    return visible("  ".join([*parts, *(e[:EXTRA_CHARS] for e in extras)]))


def _next_command(argv: list[str], offset: int, limit: int) -> str:
    """The exact command for the page at `offset`."""
    words: list[str] = []
    skip = False
    for word in argv:
        if skip:
            skip = False
            continue
        if word in ("--offset", "--limit"):
            skip = True
            continue
        if word.startswith(("--offset=", "--limit=")):
            continue
        words.append(word)
    words += ["--offset", str(offset)]
    if limit != DEFAULT_LIMIT:
        words += ["--limit", str(limit)]
    return " ".join([COMMAND, *(shlex.quote(w) for w in words)])


# --- the command ----------------------------------------------------------------------

class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Any:  # noqa: D102 -- argparse's hook
        raise Usage(message)


def _limit(text: str) -> int:
    if not text.isdigit() or not 1 <= int(text) <= MAX_LIMIT:
        raise argparse.ArgumentTypeError(f"--limit takes 1 to {MAX_LIMIT}")
    return int(text)


def _offset(text: str) -> int:
    if not text.isdigit():
        raise argparse.ArgumentTypeError("--offset takes a whole number")
    return int(text)


def _depth(text: str) -> int:
    if not text.isdigit() or not 1 <= int(text) <= tools.IMPACT_MAX_DEPTH:
        raise argparse.ArgumentTypeError(f"--depth takes 1 to {tools.IMPACT_MAX_DEPTH}")
    return int(text)


def parser() -> argparse.ArgumentParser:
    top = _Parser(prog=COMMAND, allow_abbrev=False,
                  description="This step's code graph, one result per line.")
    subs = top.add_subparsers(dest="sub", required=True, parser_class=_Parser)

    def sub(name: str, help_text: str) -> argparse.ArgumentParser:
        one = subs.add_parser(name, help=help_text, allow_abbrev=False)
        one.add_argument("--limit", type=_limit, default=DEFAULT_LIMIT)
        one.add_argument("--offset", type=_offset, default=0)
        return one

    sub("def", "where NAME is defined").add_argument("name")
    callers = sub("callers", "who calls NAME, call site by call site")
    callers.add_argument("name")
    callers.add_argument("--depth", type=_depth, default=tools.LOOKUP_DEFAULT_DEPTH)
    sub("callees", "what NAME calls, where each is defined").add_argument("name")
    sub("tests", "the tests covering NAME or FILE").add_argument("target")
    sub("importers", "the files importing FILE or MODULE").add_argument("target")
    sub("outline", "FILE's symbols with their line ranges").add_argument("file")
    section = sub("section", "FILE's lines of symbol NAME, or START-END")
    section.add_argument("file")
    section.add_argument("what")
    sub("affected", "callers and covering tests of the files").add_argument(
        "files", nargs="+")
    return top


def _relative(path: str) -> str:
    """A repository-relative path, or Usage."""
    try:
        return tools._file_arg(path)
    except tools.ToolInputError as exc:
        raise Usage(str(exc)) from None


def _arguments(args: argparse.Namespace) -> dict:
    sub = args.sub
    if sub in ("def", "callees"):
        return {"op": sub, "target": args.name}
    if sub == "callers":
        return {"op": sub, "target": args.name, "depth": args.depth}
    if sub in ("tests", "importers"):
        return {"op": sub, "target": args.target}
    if sub == "outline":
        return {"op": sub, "target": _relative(args.file)}
    if sub == "affected":
        if len(args.files) > tools.MAX_INPUTS:
            raise Usage(f"affected takes at most {tools.MAX_INPUTS} files")
        return {"op": sub, "targets": [_relative(f) for f in args.files]}
    raise Usage(f"no subcommand {sub!r}")


def _pages(graph: Graph, arguments: dict, offset: int, limit: int, chars: int,
           op: str) -> tuple[dict, list[str], int, int]:
    """(the first page's answer, the rows' lines, total, offset after the last
    row shown), reading the server's 4 KiB pages from `offset` until the
    page of output is full."""
    lines: list[str] = []
    used = 0
    cursor = offset
    first: dict | None = None
    for _ in range(MAX_SERVER_PAGES):
        answer = graph.ask({**arguments, **({"cursor": str(cursor)} if cursor else {})})
        first = first or answer
        total = int(answer.get("total") or 0)
        for row in answer.get("rows") or []:
            text = format_row(op, row)
            if len(lines) >= limit or (lines and used + len(text) + 1 > chars):
                return first, lines, total, cursor
            lines.append(text)
            used += len(text) + 1
            cursor += 1
        following = answer.get("next_cursor")
        if following is None:
            return first, lines, total, cursor
        cursor = int(following)
    assert first is not None
    return first, lines, int(first.get("total") or 0), cursor


def _listing(graph: Graph, args: argparse.Namespace, argv: list[str],
             write: Callable[[str], Any], note: Callable[[str], Any] | None = None) -> int:
    """The header and rows through `write`; every other line (`unknown`,
    `not indexed`, `ambiguous`, `possibly incomplete`, `walk truncated`,
    `cut`) through `note`, which is `write` unless a caller asks for them
    apart: `lookup_hooks` then never tells a trailer from a row by its text,
    which a file name can imitate. The printed output is the same either way."""
    trailer = write if note is None else note
    arguments = _arguments(args)
    limit = args.limit
    chars = max(DEFAULT_CHARS * limit // DEFAULT_LIMIT, 1)
    head, lines, total, after = _pages(graph, arguments, args.offset, limit, chars, args.sub)
    write(header(head.get("freshness") or {}, head) + "\n")
    if total == 0:
        trailer(UNKNOWN + "\n")
        if head.get("unknown"):
            trailer(f"not indexed: {', '.join(head['unknown'])}\n")
        return EXIT_UNKNOWN
    if head.get("ambiguous"):
        query = head.get("query") or arguments.get("target")
        trailer(f"ambiguous: {head['ambiguous']} symbols match {str(query)!r}; "
                "ask again with one as path#name\n")
    for line in lines:
        write(line + "\n")
    if head.get("unknown"):
        trailer(f"not indexed: {', '.join(head['unknown'])}\n")
    edges, heuristic = head.get("edges"), head.get("heuristic")
    if isinstance(heuristic, int) and heuristic and isinstance(edges, int):
        trailer(f"possibly incomplete: {heuristic} of {edges} edges are heuristic\n")
    if head.get("truncated"):
        trailer("walk truncated: more callers exist than the graph walks at once\n")
    cut = max(total - after, 0)
    if cut:
        trailer(f"cut {cut} of {total}; next page: {_next_command(argv, after, limit)}\n")
    else:
        trailer(f"cut 0 of {total}\n")
    return EXIT_AMBIGUOUS if head.get("ambiguous") else EXIT_OK


def _checkout_file(graph: Graph, path: str) -> Path:
    """`path` in the step's checkout, never outside it (no `..`, no link out)."""
    if graph.workdir is None:
        raise Unavailable("no checkout was given to this step's graph; read the file instead")
    root = graph.workdir.resolve()
    target = (root / path).resolve()
    if target != root and root not in target.parents:
        raise Usage(f"{path!r} is not inside this step's checkout")
    return target


def _ranges(spans: list[tuple[int, int]]) -> str:
    return ", ".join(f"{a}-{b}" if a != b else str(a) for a, b in spans if a <= b) or "none"


def _section(graph: Graph, args: argparse.Namespace, write: Callable[[str], Any]) -> int:
    path = _relative(args.file)
    source = _checkout_file(graph, path)
    wanted = _RANGE.match(args.what)
    arguments: dict[str, Any] = {"op": "section", "target": path}
    if not wanted:
        arguments["name"] = args.what
    answer = graph.ask(arguments)
    block = answer.get("freshness") or {}
    rows = answer.get("rows") or []
    if answer.get("ambiguous"):
        write(header(block, answer) + "\n")
        write(f"ambiguous: {answer['ambiguous']} symbols match {args.what!r} in {path}; "
              "ask again with START-END\n")
        for row in rows:
            write(format_row("section", row) + "\n")
        return EXIT_AMBIGUOUS
    if wanted:
        start = int(wanted[1])
        end = int(wanted[2] or wanted[1])
    elif rows:
        start, end = int(rows[0].get("line") or 1), int(rows[0].get("end") or rows[0].get("line") or 1)
    else:
        write(header(block, answer) + "\n" + UNKNOWN + "\n")
        return EXIT_UNKNOWN
    try:
        text = source.read_text(encoding="utf-8", errors="replace")
    except OSError:
        write(header(block, answer) + "\n" + UNKNOWN + "\n")
        return EXIT_UNKNOWN
    lines = text.splitlines()
    count = len(lines)
    if start < 1 or end < start or start > count:
        raise Usage(f"{args.what} is not a range of {path}'s {count} lines")
    end = min(end, count)
    limit = args.limit
    chars = max(DEFAULT_CHARS * limit // DEFAULT_LIMIT, 1)
    write(header(block, answer) + "\n")
    used = 0
    last = start - 1
    for number in range(start, end + 1):
        out = f"{path}:{number}  {lines[number - 1]}"
        if number - start >= limit or (number > start and used + len(out) + 1 > chars):
            break
        write(out + "\n")
        used += len(out) + 1
        last = number
    write(f"not printed: lines {_ranges([(1, start - 1), (last + 1, count)])} of {count}\n")
    cut = end - last
    if cut:
        more = [COMMAND, "section", shlex.quote(path), f"{last + 1}-{end}"]
        if limit != DEFAULT_LIMIT:
            more += ["--limit", str(limit)]
        write(f"cut {cut} of {end - start + 1}; next page: {' '.join(more)}\n")
    else:
        write(f"cut 0 of {end - start + 1}\n")
    return EXIT_OK


def _dispatch(graph: Graph, args: argparse.Namespace, argv: list[str],
              write: Callable[[str], Any], note: Callable[[str], Any] | None = None) -> int:
    if args.sub == "section":
        return _section(graph, args, write)
    return _listing(graph, args, argv, write, note)


def answer(graph: Graph, argv: list[str], write: Callable[[str], Any], *,
           note: Callable[[str], Any] | None = None) -> int:
    """One subcommand over a `Graph` already opened from the step's delivery:
    the command's own code path, for `lookup_hooks`, which asks several
    subcommands of one snapshot within its time limit. Raises `Usage` and
    `Unavailable` where `main` prints them. `note`, when given, takes a
    listing's trailer lines apart from its header and rows (`_listing`)."""
    return _dispatch(graph, parser().parse_args(argv), list(argv), write, note)


def main(argv: list[str] | None = None, *, delivery_file: Path | str,
         write: Callable[[str], Any] | None = None, transport: Transport | None = None) -> int:
    """Run one subcommand; return its exit code. `delivery_file` is the
    launcher's, never an argument or the environment."""
    argv = list(sys.argv[1:] if argv is None else argv)
    out = write or sys.stdout.write
    try:
        args = parser().parse_args(argv)
    except Usage as exc:
        sys.stderr.write(f"{COMMAND}: {exc}\n")
        return EXIT_USAGE
    except SystemExit as exc:  # --help
        return EXIT_OK if exc.code in (0, None) else EXIT_USAGE
    try:
        graph = Graph(Path(delivery_file), transport=transport)
        return _dispatch(graph, args, argv, out)
    except Usage as exc:
        sys.stderr.write(f"{COMMAND}: {exc}\n")
        return EXIT_USAGE
    except Unavailable as exc:
        out(f"unavailable: {exc}\n")
        return EXIT_UNAVAILABLE


__all__ = ["COMMAND", "DELIVERY_NAME", "BIN_DIR_NAME", "DEFAULT_LIMIT", "DEFAULT_CHARS",
           "EXIT_OK", "EXIT_USAGE", "EXIT_AMBIGUOUS", "EXIT_UNKNOWN", "EXIT_UNAVAILABLE",
           "Graph", "Unavailable", "Usage", "write_launcher", "remove_launcher", "launch",
           "main", "answer", "header", "format_row"]
