#!/usr/bin/env python3
"""Sections and edges of the document layer (docs/design/document-layer.md).

The lane "Section and edge extractor" of that design's build plan. This module
turns the tracked tree into the rows of the `sections` layer and the edge rows
the `doc_edges` and `doc_out` layers are keyed from. It also holds the path
resolver the history miner (`repo_index_history.py`) used to keep to itself:
"Resolution is shared, not re-implemented", so "this inline code is a path"
means one thing in the rules layer and here.

IT IS PURE. `extract` reads only its arguments: no file, network, subprocess,
language model, clock or randomness, and its rows come out in one sorted order,
so the same tree gives the same bytes. The caller reads the tree; the writer
lane shards, bounds by bytes and stores what this returns. Nothing here is
wired into the indexer's build yet: other lanes do that.

THE INPUT.

  files     {path: bytes or None} for EVERY tracked path. None means "tracked
            but not read": a symlink (skipped, as `Tree.text` skips it, so a link
            cannot pull a file from outside the tree) or a file the caller could
            not read. Every path counts for link and path resolution.
  symbols   the indexed symbol ids, `path#qualname` (an extractor duplicate
            carries `@line`, which is ignored for names).
  generated the repository's generated-file globs (`fnmatch`, where `*` also
            crosses `/`). This tree keeps no such list today, so it is a
            parameter and defaults to none.
  withhold  the credential check: True when a text holds anything credential-
            shaped. The writer passes `swarm_redaction.rules.redact(text).count
            > 0` (the design's shared rules, which this image does not install,
            so they are injected rather than restated here).

THE OUTPUT: {"sections", "edges", "terms", "names", "truncated", "dropped"}.

  A section row, the design's table: `id` (`<path>#<slug path>`), `path`,
  `heading` (outermost first, each part clipped to MAX_HEADING_CHARS), `level`
  (1-6; 0 for the text before the first heading), `anchor`, `number`, `lines`
  ([first, last] of its own body), `subtree_end`, `digest`, `lead`, `counts`
  ({lines, fences, table_rows, edges, ambiguous, broken_links}) and
  `ambiguous` (at most MAX_AMBIGUOUS names, no candidates). A row is a pointer:
  no body text and no summary is ever stored (owner, 2026-12-06: no
  model-written summary is produced).

  An edge row: `kind`, `from`, `to`, `line`, `evidence`, `confidence`.

  A terms row (added 2026-12-08): `id` (the section's) and `terms`, the
  section's body terms best first (`_body_terms`; "Body terms" below
  says how they are chosen). A section with no term has no row. They are
  single tokens, never text, and the lookup never prints them.

  A names row (added 2026-12-27): `name` and `section`, one section whose
  inline code holds a name that is NO indexed symbol (a module constant, a
  proposed name): the postings of a name -> sections text index ("Names that
  are not symbols" below). It is a text match, not an edge.

    kind           from         to                     evidence (confidence)
    links_file     section id   tracked file or dir    link (1.0)
    links_section  section id   section id             link-anchor (1.0)
    names_file     section id   tracked file or dir    code-path (0.95 file, 0.8 dir),
                                                       code-relative (0.85),
                                                       bare-path (0.8),
                                                       code-path-suffix (0.75),
                                                       code-basename (0.5)
    names_symbol   section id   symbol id              code-symbol-id (0.95),
                                                       code-qualname (0.75),
                                                       code-path-symbol (0.75),
                                                       code-qualname-tail (0.6),
                                                       code-name (0.5)
    names_doc      source file  Markdown file          code-text (0.9)
    names_section  source file  section id             code-text-section (0.8)

  Sections come in (path, first line) order, edges in (to, from, line, kind,
  evidence) order, names in (name, section path, section line) order.
  `truncated` names every cut, sorted (`markdown:files`,
  `markdown:sections`, `markdown:edges`, `markdown:file:<path>`); `dropped`
  gives the rows each lost. The names' own caps are counted in `dropped` alone
  (`markdown:names:sections`, `:chars`, `:rows`): `truncated` says a base may
  not be built on, and the names are read again whole on every run.

BOUNDS (the design's "Size bounds"): MAX_FILES Markdown files read, in path
order; MAX_SECTIONS sections, the first in stored order kept (the edges of a
cut section go with it); MAX_EDGES edges, cut lowest confidence first; a file
over MAX_FILE_BYTES is one node with no sections, `lines` [0, 0], named in
`truncated`; the code-names-doc scan reads tracked text files of at most
MAX_SOURCE_BYTES. The 32 MiB layer and 1 MiB shard bounds are on stored bytes,
so they are the writer's.

DOCUMENTS ARE UNTRUSTED TEXT. Nothing in one is executed, fetched or followed:
a link is resolved against the set of tracked paths and nothing else, a path
that leaves the tree is dropped before it is looked up, and a malformed file
(bad bytes, broken markup, an unclosed fence or comment) gives fewer rows,
never an exception.

DETAILS THE DESIGN LEAVES OPEN, decided the stricter way:

  * Lines end at LF; a CR before it is dropped, so CRLF gives the same rows as
    LF except `digest`, which is sha256 of the section's own raw bytes, line
    ends included (what the checkout holds). Bytes that are not UTF-8 decode
    as U+FFFD. A UTF-8 BOM is ignored.
  * The preamble (level 0, id `<path>#`) exists only when a line before the
    first heading is not blank. Its `heading` is [front matter title] when
    there is one, else []; its `subtree_end` is its own end.
  * Front matter is `---` on line 1 closed by `---` or `...`; unclosed, line 1
    is a thematic break. Its lines belong to the preamble but give no heading,
    lead or edge.
  * Headings follow CommonMark: ATX with at most three spaces of indent; setext
    only under a paragraph, never under a list item, quote, table row, HTML or
    link definition. A line that starts inside a fence or an HTML comment is
    not a heading. Fences open with three or more backticks or tildes and close
    with the same character at least as long; an unclosed fence runs to the end
    of the file. A fence inside a block quote or a list item counts too (any
    indent, after `>` markers): it ends with its quote, or, opened four or more
    spaces in, at a less indented line. Indented code is not recognised as code
    (only fences are, as the design names only fences), but four spaces of
    indent is never a heading.
  * HTML is not Markdown. A comment block (a line opening `<!--`, to the line
    holding `-->`), a raw block (`<script>`, `<pre>`, `<style>`, `<textarea>`,
    to its end tag) and a block-level tag block (CommonMark's type 6, such as
    `<details>` or `<p>`, to a blank line) give no heading, lead or edge. Inside
    a line, a comment closed on that line is removed; an unclosed `<!--` there
    is literal text, so one stray marker cannot hide the rest of a file.
  * `anchor` is the renderer's: lowercased, punctuation dropped, each space a
    `-`, duplicates `-1`, `-2` over the whole document. The id's slugs are the
    same text, made unique among siblings with `-2`, `-3`, as the design says;
    the empty slug at the top is the preamble's, so a top-level heading with
    no slug text is `-2`.
  * `number` is a leading `2.3`, `2.3.` or `§2.3` in the heading.
  * `lead` is the first sentence of the first paragraph, list item or quote
    after the heading, at most MAX_LEAD_CHARS (clipped with an ellipsis). It
    is empty when the section opens with a fence, a table or indented text, and
    ALWAYS empty when no credential check is given: an unchecked lead never
    leaves this module. A lead is checked with its whole paragraph, so no part
    of a matched paragraph is stored.
  * Images are not links. A site-absolute link (`/x`), a URL (any scheme, `//`
    or an autolink) and a link that leaves the tree are dropped, never counted
    as broken. A link's `?query` is ignored and its path percent-decoded. A
    link to an existing file whose anchor matches no section is a `link` edge
    to the file; a bare `#anchor` that matches nothing is a broken link. Only
    the count of broken links is stored (the lookup re-reads the checkout to
    list them). A reference definition line makes no edge: its uses do.
  * Inline code resolves, first match wins: `path::qualname`, then the shared
    resolver without its dotted-module rung (exact file, directory, relative
    to the doc, unique basename: at least MIN_NAME_CHARS long, with a dot, not
    in DOC_GENERIC_BASENAMES, which is `scripts/changed-guards.sh`'s list, held
    equal by the tests), then a dotted qualified name, then a bare identifier
    of at least MIN_NAME_CHARS (a trailing `()` is ignored). A qualified name is
    the symbol's qualname, or it prefixed by a dotted module name of its `.py`
    file (`util.helper`, `pkg.util.helper`). An ambiguous match is counted on
    every occurrence and listed once.
  * Where those find nothing, three later rungs, each with its own evidence
    kind so the exact kinds keep their precision: inline code with a `/` that
    is a proper suffix of exactly one tracked file, at a `/` boundary and two
    segments or more (`livegate/qatarget.py`), is `code-path-suffix`; a dotted
    name that no qualified name equals but exactly one symbol's qualname ends
    with, at a dot boundary (`Inner.run` of `Outer.Inner.run`), is
    `code-qualname-tail`; `path::name` whose path is a tracked file, a path
    relative to the doc, a unique basename or a unique suffix, and whose name is
    no symbol id there but is the qualname, or the end of the qualname, of
    exactly one symbol of that file, is `code-path-symbol` (the exact path
    keeps its `code-path` file edge; a suffix path adds a `code-path-suffix`
    one). More than one match makes no edge and is counted as ambiguous. Prose
    is not widened: a bare path is still exact or nothing.
  * A bare path in prose must contain `/` and be exactly a tracked file or
    directory; URLs, code spans and link syntax are removed first.
  * Code that names a doc: a tracked text file that is not Markdown (no NUL
    byte, at most MAX_SOURCE_BYTES, not left out as vendored, generated or
    fixture input) names a sectioned doc by its exact path, or by a path with
    a `/` relative to the source that stays inside the tree. A directly
    following `#anchor` or `§N.N` that resolves to exactly one section makes
    the edge `names_section` instead of `names_doc`.
  * A changelog is a doc named CHANGELOG* , CHANGES, HISTORY, NEWS, RELEASES or
    RELEASE-NOTES (any case, any separator), or under a `changelog` or
    `release-notes` directory. It keeps its sections and makes no outgoing
    edge, so its `counts.edges`, `ambiguous` and `broken_links` stay 0 (owner
    decision recommended in the design: sections kept, edges dropped). Code
    that names a changelog still points at it.
"""

from __future__ import annotations

import fnmatch
import functools
import hashlib
import math
import posixpath
import re
from bisect import bisect_right
from typing import Any, Callable, Collection, Iterable, Mapping
from urllib.parse import unquote

#: Markdown files read per repository: about 18 times this repository's 282.
MAX_FILES = 5_000
#: Sections per repository: about 8 times this repository's 6,126 headings.
MAX_SECTIONS = 50_000
#: Edges per repository, cut lowest confidence first.
MAX_EDGES = 100_000
#: One Markdown file: over it, one node with no sections. The history miner's
#: 1 MiB would soon drop this repository's largest doc; this pass keeps rows only.
MAX_FILE_BYTES = 4 * 1024 * 1024
#: One source file scanned for doc names (the design's code-names-doc scan).
MAX_SOURCE_BYTES = 1024 * 1024
#: The lead: contextpack/render.py's field clip.
MAX_LEAD_CHARS = 200
#: One part of the heading path.
MAX_HEADING_CHARS = 120
#: Ambiguous names listed per section.
MAX_AMBIGUOUS = 20
#: A bare identifier or basename shorter than this names nothing.
MIN_NAME_CHARS = 6
#: Inline code longer than this is not a name (the resolver's own bound).
MAX_TOKEN_CHARS = 300
#: Paragraph text gathered for a lead before its first sentence is taken.
MAX_LEAD_SOURCE_CHARS = 2_000

DOC_SUFFIXES = (".md", ".mdx")
#: Someone else's text, text a build wrote, or test input with made-up names.
EXCLUDED_DIRS = frozenset({"node_modules", "vendor", "third_party", "dist", "build",
                           "fixtures", "testdata", "__snapshots__"})
#: scripts/changed-guards.sh's GENERIC_BASENAMES: basenames many files share.
DOC_GENERIC_BASENAMES = frozenset({
    "__init__.py", "conftest.py", "README.md", "main.py", "app.py", "config.py",
    "models.py", "utils.py", "index.ts", "index.tsx", "types.ts", "package.json",
    "pyproject.toml", "Makefile", "Dockerfile",
})

CONFIDENCE = {
    "link": 1.0, "link-anchor": 1.0, "code-path": 0.95, "code-path-dir": 0.8,
    "code-relative": 0.85, "bare-path": 0.8, "code-basename": 0.5,
    "code-symbol-id": 0.95, "code-qualname": 0.75, "code-name": 0.5,
    "code-text": 0.9, "code-text-section": 0.8,
    # Shapes added after the first recall measurement. Each is unmeasured, so
    # each starts under the context pack's 0.8 and is reachable only through the
    # lookup, labelled heuristic, until the edge-precision sample clears it:
    # a unique path suffix is more specific than a unique basename (0.5) and
    # less than a path relative to the doc (0.85); `path::name` reached through
    # one is as sure as a unique qualified name (0.75); a qualified-name tail
    # drops the leading parts that made code-qualname unique, so it sits under it.
    "code-path-suffix": 0.75, "code-path-symbol": 0.75, "code-qualname-tail": 0.6,
}

_DOTTED = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$")
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ATX = re.compile(r" {0,3}(#{1,6})(?=[ \t]|$)")
_SETEXT = re.compile(r" {0,3}(=+|-+)[ \t]*$")
_THEMATIC = re.compile(r" {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_FENCE = re.compile(r"(`{3,}|~{3,})(.*)$")
_TABLE_CELL = re.compile(r":?-+:?")
_HTML_OPEN = re.compile(r" {0,3}<(?:(!--)|/?([A-Za-z][A-Za-z0-9-]*)(?=[\s/>]|$))")
_HTML_RAW = frozenset({"script", "pre", "style", "textarea"})
#: CommonMark's type-6 block tags: such a block runs to the next blank line.
_HTML_BLOCK_TAGS = frozenset({
    "address", "article", "aside", "base", "basefont", "blockquote", "body", "caption",
    "center", "col", "colgroup", "dd", "details", "dialog", "dir", "div", "dl", "dt",
    "fieldset", "figcaption", "figure", "footer", "form", "frame", "frameset", "h1", "h2",
    "h3", "h4", "h5", "h6", "head", "header", "hr", "html", "iframe", "legend", "li", "link",
    "main", "menu", "menuitem", "nav", "noframes", "ol", "optgroup", "option", "p", "param",
    "search", "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "title",
    "tr", "track", "ul",
})
_NOT_PARAGRAPH = re.compile(r" {0,3}(?:[-+*](?:[ \t]|$)|\d{1,9}[.)](?:[ \t]|$)|>|\||<)")
_DEFINITION = re.compile(r" {0,3}\[([^\[\]]+)\]:[ \t]*(\S+)")
_LIST_MARK = re.compile(r"[ \t]*(?:>[ \t]?)*(?:(?:[-+*]|\d{1,9}[.)])[ \t]+)?")
#: A sentence ends at . ! or ? (and any closing emphasis, quote or bracket) before a
#: space, never right after a digit: `**1. x` is a list number, not a sentence.
_SENTENCE_END = re.compile(r"(?<=[^\d\s])[.!?][*_`'\")\]]*(?=\s|$)")
_NUMBER = re.compile(r"(?:§[ \t]*)?(\d+(?:\.\d+)*)\.?(?=\s|$)")
_TICKS = re.compile(r"`+")
_INLINE_LINK = re.compile(
    r"(!?)\[([^\[\]]*)\]\([ \t]*(<[^<>]*>|[^\s()<>]*(?:\([^\s()]*\)[^\s()]*)*)"
    r"(?:[ \t]+(?:\"[^\"]*\"|'[^']*'|\([^()]*\)))?[ \t]*\)")
_FULL_REFERENCE = re.compile(r"(!?)\[([^\[\]]+)\]\[([^\[\]]*)\]")
_SHORTCUT_REFERENCE = re.compile(r"(!?)\[([^\[\]]+)\](?![\[(:])")
_AUTOLINK = re.compile(r"<[A-Za-z][A-Za-z0-9+.-]*:[^<>\s]*>")
_URL = re.compile(r"(?<![A-Za-z0-9+.-])[A-Za-z][A-Za-z0-9+.-]*://[^\s<>()]*")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_BARE_PATH = re.compile(r"(?<![\w./`-])((?:[\w.-]+/)+[\w.-]*)")
#: A Markdown path in a source line. `[\w.-]` already covers `.` and `..`, so a
#: `../` has one way to match and the pattern stays linear.
_DOC_NAME = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.mdx?)(?![\w/])")
_DOC_ANCHOR = re.compile(r"#([\w-]+)")
_DOC_NUMBER = re.compile(r"[ \t]*§[ \t]*(\d+(?:\.\d+)*)")
_SLUG_DROP = re.compile(r"[^\w\- ]")
_IMAGE_TEXT = re.compile(r"!\[([^\[\]]*)\]\([^()]*\)")
_LINK_TEXT = re.compile(r"\[([^\[\]]*)\](?:\([^()]*\)|\[[^\[\]]*\])")
_HTML_TAG = re.compile(r"<[^<>]*>")
_LINE_SUFFIX = re.compile(r":\d+(?:-\d+)?$")
_CHANGELOG_STEM = re.compile(
    r"^(?:changelog(?:[-_.].*)?|changes|history|news|releases|release[-_ ]?notes)$")
_CHANGELOG_DIRS = frozenset({"changelog", "changelogs", "release-notes", "release_notes",
                             "releasenotes"})

Withhold = Callable[[str], bool]
#: What one file's pass may raise on input no test foresaw: that file then gives
#: fewer rows, and the rest of the layer is built (a document is never worth an index).
_FILE_FAILURES = (LookupError, ValueError, TypeError, AttributeError, RecursionError,
                  MemoryError)


# --- the shared path resolver ---------------------------------------------------

class PathIndex:
    """The tracked paths, with what a mention resolves against.

    Moved here from the history miner's `Tree`, which now subclasses it, so the
    rules layer and the document layer read a path the same way.
    """

    def __init__(self, paths: Iterable[str]) -> None:
        self.files = sorted({path for path in paths if path})
        self.file_set = set(self.files)
        dirs: set[str] = set()
        for path in self.files:
            parent = posixpath.dirname(path)
            while parent and parent not in dirs:
                dirs.add(parent)
                parent = posixpath.dirname(parent)
        self.dirs = dirs
        self.by_basename: dict[str, list[str]] = {}
        for path in self.files:
            self.by_basename.setdefault(posixpath.basename(path), []).append(path)
        # Every dotted name a `.py` file is importable as, from its last two
        # parts up: `swarm_api.refusals` -> apps/swarm-api/swarm_api/refusals.py.
        self.modules: dict[str, list[str]] = {}
        for path in self.files:
            if path.endswith(".py"):
                parts = path[:-3].split("/")
                for start in range(len(parts) - 2, -1, -1):
                    self.modules.setdefault(".".join(parts[start:]), []).append(path)
        # Built on the first `suffix` call: only the document layer asks.
        self._suffixes: dict[str, list[str]] | None = None

    def suffix(self, token: str) -> list[str]:
        """The tracked files `token` is a proper path suffix of, at a `/` boundary.

        At least two segments (`livegate/qatarget.py`), none of them `.`, `..`
        or empty, so a suffix never climbs out of the tree or names a directory.
        Not a rung of `resolve`, whose answers the rules layer shares unchanged:
        the document layer asks it only when `resolve` found nothing.
        """
        token = _LINE_SUFFIX.sub("", token.strip().strip("'\"()[]{}<>,;").rstrip(".:"))
        if token.startswith("./"):
            token = token[2:]
        parts = token.split("/")
        if len(parts) < 2 or len(token) > MAX_TOKEN_CHARS \
                or any(part in ("", ".", "..") for part in parts):
            return []
        if self._suffixes is None:
            table: dict[str, list[str]] = {}
            for path in self.files:
                segments = path.split("/")
                for start in range(1, len(segments) - 1):
                    table.setdefault("/".join(segments[start:]), []).append(path)
            self._suffixes = table
        return self._suffixes.get(token) or []

    def resolve(self, token: str, near: str, *, modules: bool = True,
                generic: frozenset[str] = frozenset()) -> tuple[str, str, str] | None:
        """(path, target, how) for a mention, or None when it names nothing tracked.

        `target` is `file` or `dir`; `how` is `file`, `dir`, `relative` (a path
        relative to `near`'s directory), `module` (a dotted module, only with
        `modules`) or `basename` (unique, not in `generic`).
        """
        token = token.strip().strip("'\"()[]{}<>,;").rstrip(".:")
        token = _LINE_SUFFIX.sub("", token)  # path:line
        if token.startswith("./"):
            token = token[2:]
        if not token or len(token) > MAX_TOKEN_CHARS or token.startswith(
                ("http:", "https:", "/")):
            return None
        bare = token.rstrip("/")
        if bare in self.file_set and not token.endswith("/"):
            return bare, "file", "file"
        if bare in self.dirs:
            return bare, "dir", "dir"
        # Relative to the mentioning file's own directory.
        here = posixpath.normpath(posixpath.join(posixpath.dirname(near), bare))
        if here in self.file_set and "/" in bare:
            return here, "file", "relative"
        if _DOTTED.match(token) and token not in self.by_basename:
            if not modules:
                return None
            # The module itself, or a symbol in it (`swarm_api.refusals.SWITCHES`).
            parts = token.split(".")
            for name in (token, ".".join(parts[:-1]) if len(parts) > 2 else ""):
                hits = self.modules.get(name) or []
                if len(hits) == 1:
                    return hits[0], "file", "module"
            return None
        if "/" not in bare and bare not in generic:
            hits = self.by_basename.get(bare) or []
            if len(hits) == 1 and "." in bare:
                return hits[0], "file", "basename"
        return None


# --- one document, parsed ----------------------------------------------------------

class _Line:
    """One line of a document, as the block pass saw it.

    Plain classes, not dataclasses: a dataclass needs its module registered in
    `sys.modules`, and this file is loaded by path.
    """

    __slots__ = ("kind", "plain", "prose", "codes", "definition", "table_row", "fence_open")

    def __init__(self, kind: str, plain: str = "", prose: str = "",
                 codes: list[str] | None = None, fence_open: bool = False) -> None:
        self.kind = kind  # "text", "fence" (a fence line or inside one), "html", "front"
        self.plain = plain  # the text with HTML comments removed
        self.prose = prose  # `plain` with every code span replaced by a space
        self.codes = codes or []
        self.definition = False
        self.table_row = False
        self.fence_open = fence_open


class _Heading:
    __slots__ = ("start", "body", "level", "text")

    def __init__(self, start: int, body: int, level: int, text: str) -> None:
        self.start = start  # 1-based first line (a setext heading's paragraph start)
        self.body = body  # 1-based first line after the heading's own line(s)
        self.level = level
        self.text = text


class _Doc:
    __slots__ = ("path", "data", "offsets", "lines", "headings", "front_end", "title",
                 "definitions", "key_lines")

    def __init__(self, path: str, data: bytes, offsets: list[int], lines: list[_Line],
                 headings: list[_Heading], front_end: int, title: str,
                 definitions: dict[str, str], key_lines: frozenset[int]) -> None:
        self.path = path
        self.data = data
        self.offsets = offsets
        self.lines = lines
        self.headings = headings
        self.front_end = front_end  # 1-based last front-matter line, 0 when none
        self.title = title
        self.definitions = definitions
        self.key_lines = key_lines  # 1-based lines of its PEM blocks (`_key_lines`)


def _split(data: bytes) -> tuple[list[str], list[int]]:
    """The decoded lines (no line ends) and the byte offset each line starts at, plus the end."""
    raw = data.split(b"\n")
    if raw and raw[-1] == b"":
        raw.pop()
    offsets = [0]
    texts: list[str] = []
    for chunk in raw:
        offsets.append(min(offsets[-1] + len(chunk) + 1, len(data)))
        if chunk.endswith(b"\r"):
            chunk = chunk[:-1]
        texts.append(chunk.decode("utf-8", errors="replace"))
    if texts and texts[0].startswith("﻿"):
        texts[0] = texts[0][1:]
    return texts, offsets


def _inline(text: str) -> tuple[str, str, list[str]]:
    """(plain, prose, code spans) for one line.

    An inline HTML comment is one that closes on the same line (`<!-->` and
    `<!--->` close themselves); an unclosed `<!--` is literal text, so one stray
    marker cannot hide the rest of the file.
    """
    runs = [(m.start(), m.end()) for m in _TICKS.finditer(text)] if "`" in text else []
    by_length: dict[int, list[int]] = {}
    for index, (start, end) in enumerate(runs):
        by_length.setdefault(end - start, []).append(index)
    plain: list[str] = []
    prose: list[str] = []
    codes: list[str] = []
    size = len(text)
    at = 0
    run = 0
    comment = -2  # cached position of the next closed "<!--"; -2 = not looked up
    comment_end = -1
    while at < size:
        if comment != -1 and comment < at:
            comment = text.find("<!--", at)
            comment_end = text.find("-->", comment + 2) if comment >= 0 else -1
            if comment_end < 0:
                comment = -1  # no "-->" after it: no later "<!--" closes either
        while run < len(runs) and runs[run][0] < at:
            run += 1
        tick = runs[run][0] if run < len(runs) else -1
        if tick < 0 and comment < 0:
            plain.append(text[at:])
            prose.append(text[at:])
            break
        if comment >= 0 and (tick < 0 or comment < tick):
            plain.append(text[at:comment])
            prose.append(text[at:comment])
            at = comment_end + 3
            continue
        start, end = runs[run]
        same = by_length[end - start]
        later = bisect_right(same, run)
        if later >= len(same):  # no closing run of the same length: literal backticks
            plain.append(text[at:end])
            prose.append(text[at:end])
            at = end
            run += 1
            continue
        closing = same[later]
        close_start, close_end = runs[closing]
        content = text[end:close_start]
        if len(content) >= 2 and content.startswith(" ") and content.endswith(" ") \
                and content.strip():
            content = content[1:-1]
        codes.append(content)
        plain.append(text[at:close_end])
        prose.append(text[at:start] + " ")
        at = close_end
        run = closing + 1
    return "".join(plain), "".join(prose), codes


def _container(text: str) -> tuple[int, bool]:
    """(where the content starts, whether a block quote marker came before it)."""
    at = 0
    quoted = False
    while at < len(text) and text[at] in " \t>":
        quoted = quoted or text[at] == ">"
        at += 1
    return at, quoted


def _fence_mark(text: str) -> tuple[str, int, str, int, bool] | None:
    """(character, length, info, indent, quoted) when `text` is a fence line."""
    at, quoted = _container(text)
    match = _FENCE.match(text, at)
    if match is None:
        return None
    mark = match.group(1)
    return mark[0], len(mark), match.group(2), at, quoted


def _is_delimiter(text: str) -> bool:
    """A table's delimiter row (`|---|:--:|`), checked cell by cell in linear time."""
    if "|" not in text or "-" not in text:
        return False
    body = text.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    return all(_TABLE_CELL.fullmatch(cell.strip()) for cell in body.split("|"))


def _html_block(text: str) -> str:
    """The HTML block `text` opens: "" for none, else the marker its end is found by."""
    match = _HTML_OPEN.match(text)
    if match is None:
        return ""
    if match.group(1):  # a comment, CommonMark type 2: ends at the line holding -->
        return "-->"
    name = match.group(2).lower()
    if name in _HTML_RAW:  # type 1: ends at the line holding its end tag
        return f"</{name}>"
    if name in _HTML_BLOCK_TAGS:  # type 6: ends at a blank line
        return "\n"
    return ""


def _atx(text: str) -> tuple[int, str] | None:
    match = _ATX.match(text)
    if match is None:
        return None
    content = text[match.end():].strip(" \t")
    closed = content.rstrip("#")
    if not closed:
        content = ""
    elif closed != content and closed[-1] in " \t":
        content = closed.rstrip(" \t")
    return len(match.group(1)), content


def _parse(path: str, data: bytes) -> _Doc:
    texts, offsets = _split(data)
    lines: list[_Line] = []
    headings: list[_Heading] = []
    definitions: dict[str, str] = {}
    front_end = 0
    title = ""
    if texts and texts[0].rstrip() == "---":
        for index in range(1, len(texts)):
            if texts[index].rstrip() in ("---", "..."):
                front_end = index + 1
                break
    for index in range(front_end):
        lines.append(_Line("front"))
        text = texts[index]
        if 0 < index < front_end - 1 and not title and text.startswith("title:"):
            value = text[len("title:"):].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            title = value.strip()
    fence: tuple[str, int, int, bool] | None = None  # (character, length, indent, quoted)
    html = ""  # the end marker of the open HTML block, "" when none
    paragraph: int | None = None  # 0-based start of the open paragraph
    eligible = False  # the open paragraph may become a setext heading
    table = False  # inside a table's body rows
    for index in range(front_end, len(texts)):
        text = texts[index]
        if fence is not None:
            mark = _fence_mark(text)
            at, quoted = _container(text)
            if fence[3] and not quoted and text.strip():
                fence = None  # the quote that held the fence ended, and the fence with it
            elif not fence[3] and fence[2] >= 4 and text.strip() and at < fence[2]:
                fence = None  # the list item that held the fence ended, and the fence with it
            else:
                lines.append(_Line("fence"))
                if mark is not None and mark[0] == fence[0] and mark[1] >= fence[1] \
                        and not mark[2].strip():
                    fence = None
                continue
        if html:
            lines.append(_Line("html"))
            if (html == "\n" and not text.strip()) or (html != "\n" and html in text.lower()):
                html = ""
            paragraph = None
            continue
        mark = _fence_mark(text)
        if mark is not None and not (mark[0] == "`" and "`" in mark[2]):
            fence = (mark[0], mark[1], mark[3], mark[4])
            lines.append(_Line("fence", fence_open=True))
            paragraph = None
            table = False
            continue
        opened = _html_block(text)
        if opened:
            lines.append(_Line("html"))
            start = text.find("<!--") + 2 if opened == "-->" else 0
            closes = opened != "\n" and opened in text.lower()[start:]
            html = "" if closes else opened
            paragraph = None
            table = False
            continue
        plain, prose, codes = _inline(text)
        line = _Line("text", plain, prose, codes)
        lines.append(line)
        atx = _atx(plain) if "<!--" in text else _atx(text)
        if atx is not None:
            level, content = atx
            headings.append(_Heading(index + 1, index + 2, level, content))
            paragraph = None
            table = False
            continue
        if not plain.strip():
            paragraph = None
            table = False
            continue
        if paragraph is not None and eligible and _SETEXT.match(text):
            level = 1 if text.strip()[0] == "=" else 2
            content = " ".join(lines[k].plain.strip() for k in range(paragraph, index))
            headings.append(_Heading(paragraph + 1, index + 2, level, content))
            paragraph = None
            continue
        if table:
            if "|" in plain:
                line.table_row = True
                continue
            table = False
        if paragraph == index - 1 and "|" in lines[index - 1].plain and _is_delimiter(text):
            lines[index - 1].table_row = True
            table = True
            paragraph = None
            continue
        if _THEMATIC.match(text):
            paragraph = None  # a break ends the paragraph (a setext underline was taken above)
            continue
        definition = _DEFINITION.match(plain)
        if definition is not None and paragraph is None:
            line.definition = True
            label = _label(definition.group(1))
            if label and label not in definitions:
                definitions[label] = definition.group(2)
            continue
        if paragraph is None:
            paragraph = index
            eligible = _NOT_PARAGRAPH.match(text) is None and not text.startswith("    ")
        elif _NOT_PARAGRAPH.match(text) is not None:
            eligible = False
    return _Doc(path, data, offsets, lines, headings, front_end, title, definitions,
                _key_lines(texts))


def _label(text: str) -> str:
    return " ".join(text.split()).casefold()


def _slug(text: str) -> str:
    """The renderer's slug of a heading's text, before duplicates are numbered."""
    text = _IMAGE_TEXT.sub(r"\1", text)
    text = _LINK_TEXT.sub(r"\1", text)
    text = _HTML_TAG.sub("", text).replace("`", "")
    return _SLUG_DROP.sub("", text.strip().lower()).replace(" ", "-")


class _Names:
    """Unique names in one scope: `base`, then `base-<n>` counting up from `first`.

    The next number per base is remembered, so a file of 200,000 equal headings
    numbers them in linear time.
    """

    def __init__(self, first: int) -> None:
        self.first = first
        self.used: set[str] = set()
        self.next: dict[str, int] = {}

    def take(self, base: str) -> str:
        candidate = base
        if candidate in self.used:
            number = self.next.get(base, self.first)
            while f"{base}-{number}" in self.used:
                number += 1
            self.next[base] = number + 1
            candidate = f"{base}-{number}"
        self.used.add(candidate)
        return candidate


def _clip(text: str) -> str:
    return text[:MAX_HEADING_CHARS]


def _lead(doc: _Doc, first: int, last: int, withhold: Withhold | None) -> str:
    """The first sentence of the prose opening lines first..last (1-based), or ""."""
    if withhold is None:
        return ""
    parts: list[str] = []
    gathered = 0
    for number in range(first, last + 1):
        line = doc.lines[number - 1]
        if line.kind != "text":
            if parts or line.kind in ("fence", "html"):
                break  # the paragraph ended, or the section opens with code or HTML
            continue
        if line.definition or not line.plain.strip():
            if parts:
                break
            continue
        if line.table_row or line.plain.lstrip().startswith("|") or (
                not parts and line.plain.startswith("    ")):
            break
        marker = _LIST_MARK.match(line.plain)
        text = line.plain[marker.end():] if marker is not None else line.plain
        parts.append(text.strip())
        gathered += len(text)
        if gathered >= MAX_LEAD_SOURCE_CHARS:
            break
    paragraph = " ".join(" ".join(parts).split())
    if not paragraph:
        return ""
    end = _SENTENCE_END.search(paragraph)
    lead = paragraph[:end.end()] if end else paragraph
    if len(lead) > MAX_LEAD_CHARS:
        lead = lead[:MAX_LEAD_CHARS - 1] + "…"
    if withhold(" ".join(parts)) or withhold(lead):
        return ""
    return lead


# --- body terms -------------------------------------------------------------------
#
# A section's BODY TERMS (added after the document layer's third measurement,
# 2026-12-08): a short list of the words and identifiers that set its own body
# apart from every other section of the same build, so doc-search can rank a
# section whose body explains a question above one whose heading merely repeats
# its words. They are never printed (the lookup only orders rows by them) and
# no body text is stored: only these single tokens.
#
#   * Tokens are lower-cased runs of letters, digits and `_`, kept whole across
#     `.`, `/` and `-` (`kubectl_bin`, `scripts/lib/common.sh`,
#     `swarm_redaction.rules`); a token with such a separator, or with `_` or
#     a case change inside, is counted whole AND as its parts.
#   * The section's OWN text only: the lines from just after its heading to the
#     line before the next heading, so a sub-section's words are its own.
#   * Prose and inline code count 1. Inside a fenced code block only the
#     identifiers count (a token with `_`, `.`, `/`, `-` or a case change in
#     it), at BODY_FENCE_WEIGHT: a fence's plain words are mostly a command's or
#     a config's vocabulary (`run`, `set`, `echo`) and would outweigh the prose
#     that explains it, while its identifiers are what an agent asks about.
#   * BODY_STOPWORDS are never counted, nor a number of more than
#     MAX_BODY_NUMBER_DIGITS digits, nor a token over MAX_BODY_TERM_CHARS.
#   * NEVER A CREDENTIAL (`_secret_shaped`): a token holding a long hex or
#     base64-like run, or one of the provider prefixes the shared redaction
#     rules mask (`BODY_SECRET_PREFIXES`, mirrored from
#     swarm_redaction.rules.RULES, which this image does not install; a test
#     holds the two equal), is dropped. The same check runs first on every
#     whitespace-delimited word as written, `+`, `/` and `=` kept, and drops
#     the whole word, so a standard base64 value is not cut into pieces under
#     the run lengths. Every line of a PEM block (`-----BEGIN` to `-----END`,
#     fenced or not) gives no token. The blocks are worked out once for the
#     whole document (`_key_lines`), so a heading inside one does not end it.
#     Neither does any text after a credential keyword directly before its `:`
#     or `=`, or after `bearer` and a space, on the same line
#     (`_CREDENTIAL_ASSIGN`; docs/repo-index.md names the forms this does not
#     cover). The line is searched as written too, backticks removed, so a
#     keyword in inline code counts where it stands. When the writer passes
#     `withhold` (only where swarm_redaction is installed: the indexer image
#     does not install it, so in production these token checks are the whole
#     filter), a line it flags gives no token at all (`_body_bag`). Unlike a
#     lead, which is stored empty without `withhold` because a sentence can
#     hold a shape no token check sees, terms are single tokens, each passed
#     through these checks; a secret shorter than the runs (under 16 hex
#     digits, or under 20 base64 characters, or a run of only letters, `/`,
#     `_` and `-`) and without a known prefix or keyword is not recognised.
#   * Ranked by TF-IDF over every section of the build: (1 + ln tf) times
#     ln(N / df), N the sections and df the sections whose body holds the
#     term; ties by the term, so two builds of one tree store the same list.
#     A term no other section holds is kept like any other; a term in more than
#     BODY_MAX_DF_SHARE of the sections is not distinctive and is dropped.
#   * At most MAX_BODY_TERMS terms and MAX_BODY_TERM_BYTES bytes (each term and
#     a separator) per section, best first.

#: Terms kept per section, best first. Chosen on this repository's cost: the
#: brief's ceiling is 20 % of the markdown layer's stored size (see
#: docs/repo-index.md, "Body terms", for the measured numbers).
MAX_BODY_TERMS = 16
#: UTF-8 bytes of a section's terms, each counted with one separator byte.
MAX_BODY_TERM_BYTES = 192
#: A term longer than this is not stored (a path or a dotted name past it is
#: still stored as its parts).
MAX_BODY_TERM_CHARS = 48
#: A number of more digits than this is an id or a value, not a term.
MAX_BODY_NUMBER_DIGITS = 5
#: The weight of an identifier inside a fenced code block (prose counts 1).
BODY_FENCE_WEIGHT = 0.5
#: A term in more than this share of the build's sections is dropped.
BODY_MAX_DF_SHARE = 0.25
#: The provider prefixes swarm_redaction.rules masks in one token, by rule
#: name. Restated (the image does not install the rules); a test holds every
#: single-token provider rule of `RULES` equal to this table and checks each
#: shape both ways.
BODY_SECRET_PREFIXES = (
    ("openai_key", r"sk-"),
    ("google_oauth_access_token", r"ya29\."),
    ("jwt", r"eyj"),
    ("google_api_key", r"aiza"),
    ("github_token", r"gh[pousr]_"),
    ("github_pat", r"github_pat_"),
    ("slack_token", r"xox[abprs]-"),
    ("aws_access_key_id", r"(?:akia|asia)"),
)
BODY_STOPWORDS = frozenset((
    "a about above after again against all also am an and any are as at be because been "
    "before being below between both but by can cannot could did do does doing done down "
    "during each either else ever every few for from further had has have having he her here "
    "hers him his how however i if in into is it its itself just let may me might more most "
    "much must my no nor not now of off on once one only or other our ours out over own same "
    "she should since so some still such than that the their theirs them then there these "
    "they this those though through thus to too two under until up upon us very via was we "
    "well were what when where whether which while who whom whose why will with within "
    "without would yet you your e.g i.e etc see"
).split())
_BODY_TOKEN = re.compile(r"[A-Za-z0-9_]+(?:[./-][A-Za-z0-9_]+)*")
_BODY_PART = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
_BODY_SEPARATOR = re.compile(r"[./_-]")
_SECRET_PREFIX = re.compile("^(?:" + "|".join(p for _n, p in BODY_SECRET_PREFIXES) + ")")
#: Opaque runs: 16 or more hex digits, or 20 or more base64 characters holding
#: a letter and a digit, `+` or `=` (an identifier of words,
#: `max_markdown_shard_bytes`, holds none of those among letters this long and
#: is kept).
_HEX_RUN = re.compile(r"[0-9a-fA-F]{16,}")
_BASE64_RUN = re.compile(r"[A-Za-z0-9+/=_-]{20,}")
#: The key/value rule's shape: a credential word, then `:` or `=`, with any
#: quotes or emphasis marks closing around the word between them
#: (`**Password**:`); and a Bearer scheme, with any emphasis marks around it,
#: whose value follows a space.
_CREDENTIAL_ASSIGN = re.compile(
    r"(?i)(?:(?:token|secret|password|passwd|credential|api[ _-]?key|private[_-]?key|auth"
    r"|authorization)s?[\"'*_~]*[ \t]*[:=]|\b_{0,2}bearer[*_~]*[ \t]+)")
#: A PEM block's armour lines: every line from BEGIN to END is skipped.
_PEM_BEGIN = re.compile(r"-----BEGIN [A-Z0-9 ]*-----")
_PEM_END = re.compile(r"-----END [A-Z0-9 ]*-----")


def _key_lines(texts: list[str]) -> frozenset[int]:
    """The 1-based numbers of a document's lines that are in a PEM block, armour
    lines included. Read over the whole document, never per section: a heading
    inside a block starts a new section but does not end the block. A block with
    no END line runs to the end of the document, the stricter reading."""
    found: set[int] = set()
    inside = False
    for number, text in enumerate(texts, 1):
        begins = [match.start() for match in _PEM_BEGIN.finditer(text)]
        if inside or begins:
            found.add(number)
            ends = [match.start() for match in _PEM_END.finditer(text)]
            # The line's last marker decides what the next line is in.
            if begins or ends:
                inside = max(begins, default=-1) > max(ends, default=-1)
    return frozenset(found)


#: What surrounds a word in markdown and is not part of it.
_WORD_TRIM = "`*_~\"'()[]{}<>,;:.!?|"


#: A line the shared rules may flag for more than one token's shape: a
#: key/value (`:` or `=`), an Authorization scheme or a private key's marker.
_LINE_SHAPED = re.compile(r"[:=]|(?i:bearer|basic|private key)")


def _secret_shaped(token: str) -> bool:
    """Whether a token (as written, before lower-casing) may be a credential."""
    if _SECRET_PREFIX.match(token.lower()) or _HEX_RUN.search(token):
        return True
    for run in _BASE64_RUN.findall(token):
        # A `+` or `=` inside the run (a word as written keeps them) is base64's
        # own alphabet, so a value with no digit in it is caught too.
        if re.search(r"[A-Za-z]", run) and re.search(r"[0-9+=]", run):
            return True
    return False


def _keep_term(term: str) -> bool:
    if len(term) < 2 or len(term) > MAX_BODY_TERM_CHARS or term in BODY_STOPWORDS:
        return False
    if term.isdigit():
        return len(term) <= MAX_BODY_NUMBER_DIGITS
    return not term[0].isdigit() or any(c.isalpha() for c in term)


@functools.lru_cache(maxsize=1 << 16)
def _token_terms(token: str, identifiers_only: bool) -> tuple[str, ...]:
    """A token's terms: itself lower-cased when it is kept, then its parts when
    it is an identifier (a separator, `_` or a case change inside it)."""
    parts = [p.lower() for piece in _BODY_SEPARATOR.split(token)
             for p in _BODY_PART.findall(piece)]
    compound = len(parts) > 1
    if identifiers_only and not compound or _secret_shaped(token):
        return ()
    whole = token.lower()
    out = [whole] if _keep_term(whole) else []
    if compound:
        out.extend(p for p in parts if p != whole and _keep_term(p))
    return tuple(out)


def _written_end(source: str) -> int | None:
    """Where in `source`, a line holding a backtick, its first credential keyword
    match ends when the backticks are not read; None without a backtick or a
    match. Nothing of the line past it may be stored."""
    if "`" not in source:
        return None
    kept = [at for at, char in enumerate(source) if char != "`"]
    assign = _CREDENTIAL_ASSIGN.search("".join(source[at] for at in kept))
    return None if assign is None else kept[assign.end() - 1] + 1


def _checked_lines(doc: _Doc, first: int, last: int, withhold: Withhold | None,
                   only: Collection[int] | None = None) -> list[tuple[int, bool, str]]:
    """(line number, whether it is in a fence, its text) of the lines
    first..last (1-based) whose words may be stored, with what may not be taken
    out: the one filter of the body terms and of the names index.

    With `withhold`, the lines that can hold a shape no single token shows
    (`_LINE_SHAPED`: a key and value, an Authorization scheme, a private key)
    are checked together once, and only when it flags them, line by line, so
    a flagged line gives no token and the rest still count. A line without
    those is left to the token checks (`_secret_shaped`), which mirror the
    rules' single-token shapes, applied to each whitespace-delimited word whole
    and then to each token. A PEM block's lines give no token at all, whichever
    section they fall in: its body is base64 lines that a token split at `+`, `/`
    or `=` would cut under every length check (`doc.key_lines`).

    The text of a line outside a fence is its prose, then its inline code. That
    order can put a value ahead of the keyword it follows, so a line holding a
    backtick is searched as written, backticks removed (`_written_end`), and a
    match there cuts the line at its end before the prose and the code are
    put together.

    `only` answers for those line numbers alone and reads no other line.
    """
    texts: list[tuple[int, bool, str]] = []
    for number in range(first, last + 1):
        line = doc.lines[number - 1]
        if number in doc.key_lines:
            continue
        if line.kind not in ("text", "fence") or only is not None and number not in only:
            continue
        fenced = line.kind == "fence"
        if fenced:
            # A fence line keeps no text in the parse: its raw bytes are read.
            text = doc.data[doc.offsets[number - 1]:doc.offsets[number]].decode(
                "utf-8", "replace")
        else:
            text = " ".join([line.prose, *line.codes])
        if text.strip():
            texts.append((number, fenced, text))
    checked: list[tuple[int, bool, str]] = []
    shaped = [text for _n, _f, text in texts if _LINE_SHAPED.search(text)] \
        if withhold is not None else []
    flagged = withhold is not None and bool(shaped) and withhold("\n".join(shaped))
    for number, fenced, text in texts:
        if flagged and withhold is not None and _LINE_SHAPED.search(text) and withhold(text):
            continue
        source = text if fenced else doc.lines[number - 1].plain
        end = _written_end(source)
        if end is not None:
            text = source[:end]
            if not fenced:
                _plain, prose, codes = _inline(text)
                text = " ".join([prose, *codes])
        else:
            assign = _CREDENTIAL_ASSIGN.search(text)
            if assign is not None:
                text = text[:assign.start()]
        # A whitespace-delimited word that is credential-shaped as written
        # (`+`, `/` and `=` kept) is dropped whole before it is split into tokens.
        text = " ".join(word for word in text.split()
                        if not _secret_shaped(word.strip(_WORD_TRIM)))
        checked.append((number, fenced, text))
    return checked


def _body_bag(doc: _Doc, first: int, last: int, withhold: Withhold | None
              ) -> dict[str, float]:
    """{term: weighted count} of the section's own lines first..last (1-based),
    as `_checked_lines` lets them through."""
    bag: dict[str, float] = {}
    for _number, fenced, text in _checked_lines(doc, first, last, withhold):
        weight = BODY_FENCE_WEIGHT if fenced else 1.0
        for token in _BODY_TOKEN.findall(text):
            for term in _token_terms(token, fenced):
                bag[term] = bag.get(term, 0.0) + weight
    return bag


def _body_terms(bags: list[tuple[dict[str, Any], dict[str, float]]]
                ) -> list[dict[str, Any]]:
    """One `{id, terms}` row per section with a term, in the sections'
    order: each section's best terms by TF-IDF over all of `bags`."""
    count = len(bags)
    df: dict[str, int] = {}
    for _row, bag in bags:
        for term in bag:
            df[term] = df.get(term, 0) + 1
    ceiling = max(1, int(count * BODY_MAX_DF_SHARE))
    idf = {term: math.log(count / n) for term, n in df.items() if n <= ceiling}
    rows: list[dict[str, Any]] = []
    for row, bag in bags:
        ranked = sorted((round(-(1.0 + math.log(tf)) * idf[term], 9), term)
                        for term, tf in bag.items() if term in idf)
        terms: list[str] = []
        size = 0
        for score, term in ranked:
            if score >= 0.0:
                break  # a term every section holds says nothing of this one
            weight = len(term.encode("utf-8")) + 1
            if size + weight > MAX_BODY_TERM_BYTES:
                continue
            terms.append(term)
            size += weight
            if len(terms) >= MAX_BODY_TERMS:
                break
        if terms:
            rows.append({"id": row["id"], "terms": terms})
    return rows


# --- names that are not symbols ----------------------------------------------------
#
# The NAMES INDEX (added 2026-12-27, for the third measurement's "Cause B"): a
# name -> sections text index of the names inline code holds that are NO
# indexed symbol: a module constant, a function a design only proposes. No
# edge can be made for one, so docs-for answered UNKNOWN; it now falls back to
# this index and labels each hit a text match.
#
#   * No node and no edge is made: constants as nodes were tried in the sizing
#     study, and broke 1,849 existing edges by making their names ambiguous.
#   * A name is what `_Extractor.code` would look up as a symbol, no more: a
#     bare identifier of MIN_NAME_CHARS or a dotted name, a trailing `()`
#     ignored, or the part after `path::`. Inline code that resolves to a file
#     or directory, or holds anything else (a space, `=`), names nothing.
#   * A name any symbol answers to, one or several, is not stored.
#   * Names only: no line, no surrounding prose, no body text.
#   * NEVER A CREDENTIAL: the span must come whole through the filter the body
#     terms use (`_checked_lines`, which holds every rule), and the name itself
#     through `_secret_shaped` and `_assigned`. That filter cuts a line holding
#     a backtick where its first keyword match ends as written, so no name
#     after it comes through. Here the filter takes under 200 of 21,800 rows.

#: Sections stored per name, the first in stored order. On this
#: repository 14 of 8,040 names are in more (`profiles.py` in 123, `standard` in
#: 89), and lose 326 of 21,632 rows: a name in so many places points nowhere.
MAX_NAME_SECTIONS = 50
#: A name longer than this is not stored. The longest here is 68; past this
#: it is a generated id or a sentence joined by `_`.
MAX_NAME_CHARS = 80
#: Rows (one name in one section) per repository, about 5 times this
#: repository's 21,300, as MAX_EDGES bounds the edges.
MAX_NAME_ROWS = 100_000


def _assigned(doc: _Doc, number: int, name: str) -> bool:
    """Whether `name` stands on line `number` only after a credential keyword and
    its `:` or `=`, read without backticks (`password` in one code span, its
    value in the next), which the line's own text hides from that filter."""
    raw = doc.data[doc.offsets[number - 1]:doc.offsets[number]].decode("utf-8", "replace")
    raw = raw.replace("`", "")
    assign = _CREDENTIAL_ASSIGN.search(raw)
    return assign is not None and name not in raw[:assign.end()]


def _bounded_names(found: Iterable[tuple[str, str]], order: Mapping[str, int],
                   dropped: dict[str, int]) -> list[dict[str, Any]]:
    """The names rows of the (name, section id) pairs `found`, unique, by name
    then the sections' stored `order`, within the three caps. Each cap's lost
    rows are counted in `dropped`; a name over MAX_NAME_ROWS goes whole, so a
    name that is there never misses a section to that cap."""
    by_name: dict[str, set[str]] = {}
    for name, section in found:
        by_name.setdefault(name, set()).add(section)
    lost = {"chars": 0, "sections": 0, "rows": 0}
    rows: list[dict[str, Any]] = []
    for name in sorted(by_name):
        sections = sorted(by_name[name], key=lambda section: order[section])
        if len(name) > MAX_NAME_CHARS:
            lost["chars"] += len(sections)
            continue
        lost["sections"] += max(0, len(sections) - MAX_NAME_SECTIONS)
        sections = sections[:MAX_NAME_SECTIONS]
        if len(rows) + len(sections) > MAX_NAME_ROWS:
            lost["rows"] += len(sections)
            continue
        rows.extend({"name": name, "section": section} for section in sections)
    dropped.update({f"markdown:names:{cap}": count for cap, count in lost.items() if count})
    return rows


def _is_changelog(path: str) -> bool:
    parts = path.lower().split("/")
    stem = posixpath.splitext(parts[-1])[0]
    return bool(_CHANGELOG_STEM.match(stem)) or any(p in _CHANGELOG_DIRS for p in parts[:-1])


def _excluded(path: str, generated: list[str]) -> bool:
    if any(part in EXCLUDED_DIRS for part in path.split("/")[:-1]):
        return True
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in generated)


def _counts() -> dict[str, int]:
    return {"lines": 0, "fences": 0, "table_rows": 0, "edges": 0, "ambiguous": 0,
            "broken_links": 0}


def _sections(doc: _Doc, withhold: Withhold | None) -> list[dict[str, Any]]:
    """The section rows of one parsed document, in line order."""
    total = len(doc.lines)
    rows: list[dict[str, Any]] = []
    headings = doc.headings
    first_heading = headings[0].start if headings else total + 1
    if any(doc.lines[k].kind != "text" or doc.lines[k].plain.strip()
           for k in range(first_heading - 1)):
        end = first_heading - 1
        rows.append({
            "id": f"{doc.path}#", "path": doc.path,
            "heading": [_clip(doc.title)] if doc.title else [], "level": 0, "anchor": "",
            "number": "", "lines": [1, end], "subtree_end": end,
            "lead": _lead(doc, doc.front_end + 1, end, withhold),
        })
    anchors = _Names(1)
    stack: list[tuple[int, str, list[str]]] = []  # (level, slug path, heading path)
    # The empty slug path at the top is the preamble's id (`<path>#`), whether or not
    # the file has one, so a top-level heading that slugs to nothing is `-2`.
    siblings: dict[str, _Names] = {"": _Names(2)}
    siblings[""].used.add("")
    # Each heading's subtree ends before the next heading of its level or higher:
    # one pass from the end with a stack of the headings still open.
    subtree_ends = [total] * len(headings)
    later: list[_Heading] = []
    for position in range(len(headings) - 1, -1, -1):
        heading = headings[position]
        while later and later[-1].level > heading.level:
            later.pop()
        if later:
            subtree_ends[position] = later[-1].start - 1
        later.append(heading)
    for position, heading in enumerate(headings):
        while stack and stack[-1][0] >= heading.level:
            stack.pop()
        parent_slugs = stack[-1][1] if stack else ""
        parent_heading = stack[-1][2] if stack else []
        base = _slug(heading.text)
        scope = siblings.get(parent_slugs)
        if scope is None:
            scope = siblings[parent_slugs] = _Names(2)
        slug = scope.take(base)
        slug_path = f"{parent_slugs}/{slug}" if stack else slug
        heading_path = parent_heading + [_clip(heading.text)]
        stack.append((heading.level, slug_path, heading_path))
        end = headings[position + 1].start - 1 if position + 1 < len(headings) else total
        subtree_end = subtree_ends[position]
        number = _NUMBER.match(heading.text.strip())
        rows.append({
            "id": f"{doc.path}#{slug_path}", "path": doc.path, "heading": heading_path,
            "level": heading.level, "anchor": anchors.take(base),
            "number": number.group(1) if number else "", "lines": [heading.start, end],
            "subtree_end": subtree_end,
            "lead": _lead(doc, heading.body, end, withhold),
        })
    for row in rows:
        first, last = row["lines"]
        counts = _counts()
        counts["lines"] = last - first + 1
        for number in range(first, last + 1):
            line = doc.lines[number - 1]
            counts["fences"] += line.fence_open
            counts["table_rows"] += line.table_row
        digest = hashlib.sha256(doc.data[doc.offsets[first - 1]:doc.offsets[last]])
        row.update(digest=digest.hexdigest(), counts=counts, ambiguous=[])
    return [{key: row[key] for key in _SECTION_KEYS} for row in rows]


_SECTION_KEYS = ("id", "path", "heading", "level", "anchor", "number", "lines", "subtree_end",
                 "digest", "lead", "counts", "ambiguous")


def _oversize(path: str) -> dict[str, Any]:
    return {"id": f"{path}#", "path": path, "heading": [], "level": 0, "anchor": "",
            "number": "", "lines": [0, 0], "subtree_end": 0, "digest": "", "lead": "",
            "counts": _counts(), "ambiguous": []}


# --- symbols ----------------------------------------------------------------------

class _Symbols:
    """The indexed symbols by id, by qualified name and by bare name."""

    def __init__(self, ids: Iterable[str]) -> None:
        self.ids: set[str] = set()
        self.qualified: dict[str, set[str]] = {}
        self.names: dict[str, set[str]] = {}
        #: A strict tail of a qualname, two parts or more (`Inner.run` of
        #: `Outer.Inner.run`): what `qualified` has no key for.
        self.tails: dict[str, set[str]] = {}
        #: path -> [(qualname, symbol id)], for `path::name` in that file.
        self.by_path: dict[str, list[tuple[str, str]]] = {}
        for symbol in ids:
            path, sep, qual = str(symbol).partition("#")
            if not sep or not path or not qual:
                continue
            self.ids.add(symbol)
            qual = re.sub(r"@\d+$", "", qual)
            self.by_path.setdefault(path, []).append((qual, symbol))
            # Only a qualname of identifiers: a test named by a sentence
            # (`f (6:...) as a.b.c`) has dots that are no member access.
            quals = qual.split(".") if _DOTTED.match(qual) else []
            for start in range(1, len(quals) - 1):
                self.tails.setdefault(".".join(quals[start:]), set()).add(symbol)
            keys = [qual] if "." in qual else []
            if path.endswith(".py"):
                parts = path[:-3].split("/")
                if parts[-1] == "__init__":
                    parts = parts[:-1]
                for start in range(len(parts) - 1, -1, -1):
                    keys.append(".".join(parts[start:] + [qual]))
            for key in keys:
                self.qualified.setdefault(key, set()).add(symbol)
            self.names.setdefault(qual.rsplit(".", 1)[-1], set()).add(symbol)

    def known(self, name: str) -> bool:
        """Whether any symbol, one or several, answers to `name` (a bare or a
        dotted name) in some file."""
        return name in self.names or name in self.qualified or name in self.tails

    def in_file(self, path: str, name: str) -> set[str]:
        """The symbols of `path` whose qualname is `name` or ends with `.name`."""
        tail = "." + name
        return {symbol for qual, symbol in self.by_path.get(path, ())
                if qual == name or qual.endswith(tail)}


# --- edges ------------------------------------------------------------------------

class _Tally:
    """What one section's edge pass counted."""

    __slots__ = ("broken", "ambiguous", "names")

    def __init__(self) -> None:
        self.broken = 0
        self.ambiguous = 0
        self.names: list[str] = []

    def ambiguity(self, name: str) -> None:
        self.ambiguous += 1
        if name not in self.names and len(self.names) < MAX_AMBIGUOUS:
            self.names.append(name)


class _Extractor:
    def __init__(self, index: PathIndex, symbols: _Symbols,
                 anchors: dict[str, dict[str, str]],
                 withhold: Withhold | None = None) -> None:
        self.index = index
        self.symbols = symbols
        self.anchors = anchors  # doc path -> {anchor: section id}
        self.withhold = withhold
        self.edges: list[dict[str, Any]] = []
        #: (name, section id) of the names index, already checked.
        self.names: list[tuple[str, str]] = []
        #: The document being read's candidates: section id -> [(line, the
        #: whole inline code, the name in it)].
        self.unresolved: dict[str, list[tuple[int, str, str]]] = {}

    def add(self, kind: str, source: str, target: str, line: int, evidence: str) -> None:
        confidence = CONFIDENCE[evidence]
        if evidence == "code-path-dir":
            evidence = "code-path"
        self.edges.append({"kind": kind, "from": source, "to": target, "line": line,
                           "evidence": evidence, "confidence": confidence})

    def link(self, doc: str, section: str, line: int, target: str, tally: _Tally) -> None:
        target = target.strip()
        if target.startswith("<") and target.endswith(">"):
            target = target[1:-1].strip()
        if not target or len(target) > MAX_TOKEN_CHARS * 4 or _SCHEME.match(target) \
                or target.startswith("//"):
            return
        path, _, anchor = target.partition("#")
        path = unquote(path.partition("?")[0])
        anchor = unquote(anchor)
        if not path:
            if not anchor:
                return
            hit = self.anchors.get(doc, {}).get(anchor)
            if hit is None:
                tally.broken += 1
            else:
                self.add("links_section", section, hit, line, "link-anchor")
            return
        if path.startswith("/"):
            return
        joined = posixpath.normpath(posixpath.join(posixpath.dirname(doc), path))
        if joined in (".", "..") or joined.startswith("../") or joined.startswith("/"):
            return
        if joined in self.index.file_set:
            hit = self.anchors.get(joined, {}).get(anchor) if anchor else None
            if hit is not None:
                self.add("links_section", section, hit, line, "link-anchor")
            else:
                self.add("links_file", section, joined, line, "link")
        elif joined in self.index.dirs:
            self.add("links_file", section, joined, line, "link")
        else:
            tally.broken += 1

    def text_name(self, section: str, line: int, code: str, name: str) -> None:
        """Note `name`, held by the inline code `code`, when it is shaped like a
        symbol's name and no symbol answers to it."""
        if (_DOTTED.match(name) or _IDENT.match(name) and len(name) >= MIN_NAME_CHARS) \
                and not self.symbols.known(name):
            self.unresolved.setdefault(section, []).append((line, code, name))

    def keep_names(self, doc: _Doc, sections: list[dict[str, Any]]) -> None:
        """Move the document's candidates that may be stored to `names`."""
        for row in sections:
            candidates = self.unresolved.get(row["id"])
            if not candidates:
                continue
            words = {number: set(text.split()) for number, _fenced, text
                     in _checked_lines(doc, *row["lines"], self.withhold,
                                       only={line for line, _code, _name in candidates})}
            self.names.extend((name, row["id"]) for line, code, name in candidates
                              if code in words.get(line, ()) and not _secret_shaped(name)
                              and not _assigned(doc, line, name))
        self.unresolved = {}

    def code(self, doc: str, section: str, line: int, code: str, tally: _Tally) -> None:
        code = code.strip()
        if not code or len(code) > MAX_TOKEN_CHARS:
            return
        if "::" in code:
            path, _, qual = code.partition("::")
            path, qual = path.strip(), qual.strip()
            if f"{path}#{qual}" in self.symbols.ids:
                self.add("names_symbol", section, f"{path}#{qual}", line, "code-symbol-id")
            elif path in self.index.file_set:
                self.add("names_file", section, path, line, "code-path")
                self.member(section, line, path, qual, code, tally)
            else:
                self.qualified_path(doc, section, line, path, qual, code, tally)
            self.text_name(section, line, code, qual[:-2] if qual.endswith("()") else qual)
            return
        found = self.index.resolve(code, doc, modules=False, generic=DOC_GENERIC_BASENAMES)
        if found is None and "/" in code:
            paths = self.index.suffix(code)
            if len(paths) == 1:
                self.add("names_file", section, paths[0], line, "code-path-suffix")
            elif len(paths) > 1:
                tally.ambiguity(code)
            return
        if found is not None:
            path, target, how = found
            if how == "basename":
                if len(posixpath.basename(path)) >= MIN_NAME_CHARS:
                    self.add("names_file", section, path, line, "code-basename")
            elif how == "relative":
                self.add("names_file", section, path, line, "code-relative")
            else:
                self.add("names_file", section, path, line,
                         "code-path-dir" if target == "dir" else "code-path")
            return
        name = code[:-2] if code.endswith("()") else code
        if _DOTTED.match(name):
            hits = self.symbols.qualified.get(name) or set()
            evidence = "code-qualname"
            if not hits:
                hits = self.symbols.tails.get(name) or set()
                evidence = "code-qualname-tail"
        elif _IDENT.match(name) and len(name) >= MIN_NAME_CHARS:
            hits = self.symbols.names.get(name) or set()
            evidence = "code-name"
        else:
            return
        if len(hits) == 1:
            self.add("names_symbol", section, next(iter(hits)), line, evidence)
        elif len(hits) > 1:
            tally.ambiguity(name)
        else:
            self.text_name(section, line, code, name)

    def member(self, section: str, line: int, path: str, name: str, code: str,
               tally: _Tally) -> None:
        """`path::name` that is no symbol id: the one symbol of `path` it names."""
        if not name:
            return
        hits = self.symbols.in_file(path, name)
        if len(hits) == 1:
            self.add("names_symbol", section, next(iter(hits)), line, "code-path-symbol")
        elif len(hits) > 1:
            tally.ambiguity(code)

    def qualified_path(self, doc: str, section: str, line: int, path: str, name: str,
                       code: str, tally: _Tally) -> None:
        """`path::name` whose path is not a tracked path as written.

        The path resolves as inline code would (relative to the doc, a unique
        basename) or as a unique suffix; only the suffix adds a file edge, so
        no existing kind reaches further than it did.
        """
        found = self.index.resolve(path, doc, modules=False, generic=DOC_GENERIC_BASENAMES)
        if found is not None:
            target, kind, how = found
            if kind != "file" or (how == "basename"
                                  and len(posixpath.basename(target)) < MIN_NAME_CHARS):
                return
            self.member(section, line, target, name, code, tally)
            return
        if "/" not in path:
            return
        hits = self.index.suffix(path)
        if len(hits) > 1:
            tally.ambiguity(code)
        elif hits:
            self.add("names_file", section, hits[0], line, "code-path-suffix")
            self.member(section, line, hits[0], name, code, tally)

    def prose(self, doc: str, section: str, line: int, text: str,
              definitions: dict[str, str], tally: _Tally) -> None:
        def inline(match: re.Match[str]) -> str:
            if not match.group(1):
                self.link(doc, section, line, match.group(3), tally)
            return " "

        def reference(match: re.Match[str]) -> str:
            label = _label(match.group(3) or match.group(2))
            if label not in definitions:
                return " "  # a reference to no definition is no link, and no shortcut either
            if not match.group(1):
                self.link(doc, section, line, definitions[label], tally)
            return " "

        def shortcut(match: re.Match[str]) -> str:
            label = _label(match.group(2))
            if label not in definitions:
                return match.group(0)
            if not match.group(1):
                self.link(doc, section, line, definitions[label], tally)
            return " "

        if "[" in text:
            text = _INLINE_LINK.sub(inline, text)
            text = _FULL_REFERENCE.sub(reference, text)
            text = _SHORTCUT_REFERENCE.sub(shortcut, text)
        if "<" in text:
            text = _AUTOLINK.sub(" ", text)
        if "://" in text:
            text = _URL.sub(" ", text)
        if "/" not in text:
            return
        for match in _BARE_PATH.finditer(text):
            token = match.group(1).rstrip(".,:;")
            bare = token.rstrip("/")
            if "/" not in token or not bare:
                continue
            if bare in self.index.file_set and not token.endswith("/"):
                self.add("names_file", section, bare, line, "bare-path")
            elif bare in self.index.dirs:
                self.add("names_file", section, bare, line, "bare-path")

    def document(self, doc: _Doc, sections: list[dict[str, Any]]) -> dict[str, _Tally]:
        """Every edge out of one document's sections; the tally per section id."""
        starts = [row["lines"][0] for row in sections]
        tallies = {row["id"]: _Tally() for row in sections}
        for number, line in enumerate(doc.lines, start=1):
            if line.kind != "text" or line.definition or not line.plain.strip():
                continue
            owner = bisect_right(starts, number) - 1
            if owner < 0 or number > sections[owner]["lines"][1]:
                continue  # before the first section, or in one MAX_SECTIONS cut
            section = sections[owner]["id"]
            tally = tallies[section]
            self.prose(doc.path, section, number, line.prose, doc.definitions, tally)
            for code in line.codes:
                self.code(doc.path, section, number, code, tally)
        self.keep_names(doc, sections)
        return tallies

    def source(self, path: str, data: bytes, docs: set[str],
               numbers: dict[str, dict[str, list[str]]]) -> None:
        """The lines of one non-Markdown file that name a doc."""
        if b"\x00" in data or b".md" not in data:
            return
        for number, text in enumerate(data.decode("utf-8", errors="replace").split("\n"),
                                      start=1):
            if ".md" not in text:
                continue
            seen: set[str] = set()
            for match in _DOC_NAME.finditer(text):
                token = match.group(1)
                target = token if token in docs else ""
                if not target and "/" in token:
                    joined = posixpath.normpath(posixpath.join(posixpath.dirname(path), token))
                    if joined in docs:
                        target = joined
                if not target:
                    continue
                section = ""
                rest = text[match.end():]
                anchor = _DOC_ANCHOR.match(rest)
                cited = _DOC_NUMBER.match(rest)
                if anchor:
                    section = self.anchors.get(target, {}).get(anchor.group(1), "")
                elif cited:
                    hits = numbers.get(target, {}).get(cited.group(1)) or []
                    section = hits[0] if len(hits) == 1 else ""
                key = section or target
                if key in seen:
                    continue
                seen.add(key)
                if section:
                    self.add("names_section", path, section, number, "code-text-section")
                else:
                    self.add("names_doc", path, target, number, "code-text")


# --- the layer --------------------------------------------------------------------

def extract(files: Mapping[str, bytes | None], *, symbols: Iterable[str] = (),
            generated: Iterable[str] = (), withhold: Withhold | None = None
            ) -> dict[str, Any]:
    """The section and edge rows of the tree `files` ({path: bytes or None}).

    See the module docstring for the shapes, the bounds and every decision.
    """
    globs = sorted({str(g) for g in generated if g})
    index = PathIndex(files.keys())
    table = _Symbols(sorted({str(s) for s in symbols}))
    truncated: set[str] = set()
    dropped: dict[str, int] = {}

    docs = [path for path in index.files
            if path.lower().endswith(DOC_SUFFIXES) and files.get(path) is not None
            and not _excluded(path, globs)]
    if len(docs) > MAX_FILES:
        truncated.add("markdown:files")
        dropped["markdown:files"] = len(docs) - MAX_FILES
        docs = docs[:MAX_FILES]

    # Pass 1: the sections of every doc, and the anchors and numbers they answer to.
    sections: list[dict[str, Any]] = []
    bodies: dict[str, dict[str, float]] = {}
    parsed_ok: list[str] = []
    for path in docs:
        data = files.get(path) or b""
        if len(data) > MAX_FILE_BYTES:
            sections.append(_oversize(path))
            truncated.add(f"markdown:file:{path}")
            continue
        try:
            doc = _parse(path, data)
            rows = _sections(doc, withhold)
            for row in rows:
                first, last = row["lines"]
                # The heading's own line is not body (the preamble has none).
                bodies[row["id"]] = _body_bag(doc, first + (1 if row["level"] else 0), last,
                                              withhold)
        except _FILE_FAILURES:
            continue  # a file this pass cannot read gives no rows, never a failed index
        sections.extend(rows)
        parsed_ok.append(path)
    if len(sections) > MAX_SECTIONS:
        truncated.add("markdown:sections")
        dropped["markdown:sections"] = len(sections) - MAX_SECTIONS
        sections = sections[:MAX_SECTIONS]
    kept = {row["id"] for row in sections}
    by_doc: dict[str, list[dict[str, Any]]] = {}
    for row in sections:
        by_doc.setdefault(row["path"], []).append(row)
    anchors: dict[str, dict[str, str]] = {}
    numbers: dict[str, dict[str, list[str]]] = {}
    for path, rows in by_doc.items():
        anchors[path] = {row["anchor"]: row["id"] for row in rows if row["level"]}
        for row in rows:
            if row["number"]:
                numbers.setdefault(path, {}).setdefault(row["number"], []).append(row["id"])

    # Pass 2: the edges. Each doc is parsed again, so only one is held at a time.
    extractor = _Extractor(index, table, anchors, withhold)
    tallies: dict[str, _Tally] = {}
    for path in parsed_ok:
        if _is_changelog(path) or path not in by_doc:
            continue
        try:
            tallies.update(extractor.document(_parse(path, files.get(path) or b""),
                                              by_doc[path]))
        except _FILE_FAILURES:
            continue
    doc_set = set(by_doc)
    for path in index.files:
        data = files.get(path)
        if data is None or path.lower().endswith(DOC_SUFFIXES) or len(data) > MAX_SOURCE_BYTES \
                or _excluded(path, globs):
            continue
        try:
            extractor.source(path, data, doc_set, numbers)
        except _FILE_FAILURES:
            continue

    edges = _bounded_edges(extractor.edges, kept, truncated, dropped)
    out: dict[str, int] = {}
    for edge in edges:
        out[edge["from"]] = out.get(edge["from"], 0) + 1
    for row in sections:
        tally = tallies.get(row["id"])
        row["counts"]["edges"] = out.get(row["id"], 0)
        if tally is not None:
            row["counts"]["broken_links"] = tally.broken
            row["counts"]["ambiguous"] = tally.ambiguous
            row["ambiguous"] = list(tally.names)
    sections.sort(key=lambda row: (row["path"], row["lines"][0]))
    terms = _body_terms([(row, bodies.get(row["id"]) or {}) for row in sections])
    names = _bounded_names(extractor.names,
                           {row["id"]: at for at, row in enumerate(sections)}, dropped)
    return {"sections": sections, "edges": edges, "terms": terms, "names": names,
            "truncated": sorted(truncated),
            "dropped": {key: dropped[key] for key in sorted(dropped)}}


def _edge_key(edge: dict[str, Any]) -> tuple[str, str, int, str, str]:
    return (edge["to"], edge["from"], edge["line"], edge["kind"], edge["evidence"])


def _bounded_edges(edges: list[dict[str, Any]], kept: set[str], truncated: set[str],
                   dropped: dict[str, int]) -> list[dict[str, Any]]:
    """Unique edges in stored order, without a cut section's, cut lowest confidence first."""
    unique: dict[tuple[str, str, int, str, str], dict[str, Any]] = {}
    lost = 0
    for edge in edges:
        source = edge["from"]
        if "#" in source and source not in kept:
            lost += 1
            continue
        unique.setdefault(_edge_key(edge), edge)
    ordered = [unique[key] for key in sorted(unique)]
    if len(ordered) > MAX_EDGES:
        ranked = sorted(range(len(ordered)), key=lambda k: (-ordered[k]["confidence"], k))
        keep = set(ranked[:MAX_EDGES])
        lost += len(ordered) - MAX_EDGES
        ordered = [edge for k, edge in enumerate(ordered) if k in keep]
    if lost:
        truncated.add("markdown:edges")
        dropped["markdown:edges"] = lost
    return ordered
