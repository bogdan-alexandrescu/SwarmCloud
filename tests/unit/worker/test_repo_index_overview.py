# source-text: forbidden-pattern - repo_index_overview.py must import nothing impure (no network, subprocess, clock or randomness), read by ast.parse
"""The overview of the document layer: a map and one page per community.

docs/design/document-layer.md, "The overview", lane "Overview".
`repo_index_overview.render` is pure: it takes the rows the index run already
holds (the graph, the repo-index document's sections, the context layers and
the markdown layer's sections and edges) and returns the map and the pages as
rows of lines, with no model, no network and no file read. These tests hold:

* the map and each page of a small tree, built from the REAL extractor
  (`repo_index_extract.main`), history miner (`mine_context`) and section
  pass (`mine_markdown`), never from a hand-shaped copy of what a reader
  expects;
* determinism: the same rows, in any input order, give the same rows out;
* each size bound (1,500 tokens a map or page, the page count, a value's
  length), each with a fixture just over it;
* hostile names (newline, control characters, markup) cannot forge a line,
  a heading or a link: every repository string sits in one code span;
* the module imports nothing impure.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import math
import multiprocessing
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import pytest

import repo_index_fixtures as fx

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_DIR = REPO_ROOT / "images" / "agent-runtime-indexer" / "repo-index"
OVERVIEW = TOOL_DIR / "repo_index_overview.py"
WRITER = TOOL_DIR / "repo_graph_shards.py"
EXTRACTOR = TOOL_DIR / "repo_index_extract.py"
HISTORY = TOOL_DIR / "repo_index_history.py"

REPO = "gh-example-org-widgets"


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"nothing at {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def ov() -> Any:
    return _load("repo_index_overview", OVERVIEW)


@pytest.fixture(scope="module")
def shards() -> Any:
    return _load("repo_graph_shards", WRITER)


#: PYTHON_APP plus a second package, a house rule and docs that name both.
TREE: dict[str, str] = {
    **fx.PYTHON_APP,
    "lib/report/__init__.py": "",
    "lib/report/render.py": (
        "from .fmt import pad\n"  # 1
        "\n"  # 2
        "\n"  # 3
        "def render_table(rows):\n"  # 4
        "    return [pad(r) for r in rows]\n"  # 5
        "\n"  # 6
        "\n"  # 7
        "def render_row(row):\n"  # 8
        "    return pad(row)\n"  # 9
    ),
    "lib/report/fmt.py": (
        "def pad(value):\n"  # 1
        "    return str(value).ljust(8)\n"  # 2
    ),
    "CLAUDE.md": "# Rules\n\nNever edit `src/pkg/store.py` by hand.\n",
    "docs/users.md": ("# Users\n\n## Loading\n\nStart at `src/pkg/users.py` and "
                      "`src/pkg/store.py`; see `load_user`.\n"),
    "docs/report.md": "# Reports\n\nTables come from `lib/report/render.py`.\n",
}


@pytest.fixture(scope="module")
def built(shards, tmp_path_factory) -> dict:
    """The rows the writer holds for TREE, each from the code that makes it."""
    extractor = _load("repo_index_extract", EXTRACTOR)
    root = tmp_path_factory.mktemp("overview")
    repo = fx.build_repo(root / "repo", TREE)
    index_file, graph_file = root / "repo-index.json", root / "graph.json"
    assert extractor.main(["--repo", str(repo), "--out", str(index_file),
                           "--graph-out", str(graph_file)]) == 0
    graph = json.loads(graph_file.read_text())
    index = json.loads(index_file.read_text())
    # `entry_points` is the indexing agent's key (the extractor leaves it to
    # the agent); written here the way that agent writes it.
    index["entry_points"] = [{"path": "src/pkg/web.py", "kind": "server"}]
    context = shards.mine_context(repo, graph)
    markdown = shards.mine_markdown(repo, graph)
    assert context["meta"]["available"] is True, context["meta"]
    assert markdown["meta"]["available"] is True, markdown["meta"]
    sections = {name: index.get(name) or [] for name in shards.DOCUMENT_SECTIONS}
    return {"graph": graph, "index": sections, "context": context["layers"],
            "markdown": markdown["rows"]}


def _render(ov: Any, built: dict, **overrides: Any) -> dict:
    kwargs = {"repo": REPO, "graph": built["graph"], "index": built["index"],
              "context": built["context"], "markdown": built["markdown"], **overrides}
    return ov.render(**kwargs)


def _pages(result: dict) -> dict[str, list[str]]:
    pages: dict[str, list[tuple[int, str]]] = {}
    for row in result["rows"]:
        pages.setdefault(row["page"], []).append((row["line"], row["text"]))
    return {key: [text for _n, text in sorted(lines)] for key, lines in pages.items()}


def _bytes(lines: list[str]) -> int:
    return sum(len(line.encode("utf-8")) + 1 for line in lines)


def _community(built: dict, label: str) -> dict:
    found = [c for c in built["graph"]["communities"] if c["label"] == label]
    assert len(found) == 1, built["graph"]["communities"]
    return found[0]


# --------------------------------------------------------------------------
# the map and the pages of a real tree
# --------------------------------------------------------------------------

def test_the_fixture_has_the_rows_the_overview_reads(built):
    labels = sorted(c["label"] for c in built["graph"]["communities"])
    assert labels == ["lib/report", "src/pkg"]
    assert built["markdown"]["sections"] and built["markdown"]["edges"]
    assert built["context"]["rules"] and built["context"]["cannot_push"]
    assert built["index"]["routes"]


def test_the_map_names_the_repository_its_communities_entries_and_rules(ov, built):
    pages = _pages(_render(ov, built))
    lines = pages[ov.MAP_KEY]
    graph = built["graph"]
    assert lines[0] == (
        f"# Overview of `{REPO}`: {len(graph['files'])} files, {len(graph['symbols'])} "
        f"symbols, 2 communities, {len(built['markdown']['sections'])} doc sections")
    assert lines[1] == ov.FRAME
    pkg, report = _community(built, "src/pkg"), _community(built, "lib/report")
    assert "## Communities (2 of 2, largest first; 0 small communities: overview --all)" \
        in lines
    pkg_line = next(line for line in lines if line.startswith("- `src/pkg` "))
    assert pkg_line.startswith(f"- `src/pkg` `{pkg['id']}`: {pkg['size']} files, "
                               f"{pkg['symbols']} symbols")
    # The two most-called symbols: load_user (get_user and the test call it)
    # first, then the first of the one-caller symbols by id.
    assert "most called `load_user` (2), `fetch` (1)" in pkg_line
    # The section with the most edges into its files, as a pointer.
    assert "doc `docs/users.md:3` `Users > Loading` (3 edges)" in pkg_line
    # It names both of the community's files: at least half, so it describes it.
    assert pkg_line.endswith("described by `Users > Loading`")
    report_line = next(line for line in lines if line.startswith("- `lib/report` "))
    assert report_line.startswith(f"- `lib/report` `{report['id']}`: ")
    # The communities come largest first, then by id.
    order = [line for line in lines if line.startswith(("- `src/pkg` ", "- `lib/report` "))]
    expected = sorted([pkg, report], key=lambda c: (-c["size"], c["id"]))
    assert [line.split("`")[1] for line in order] == [c["label"] for c in expected]
    # Entry points (the agent's key) and the extractor's routes.
    assert "- entry `src/pkg/web.py` `server`" in lines
    assert "- route `GET /users/{user_id}` in `src/pkg/users.py`" in lines
    assert "- route `GET /health` in `src/pkg/web.py`" in lines
    # House rules: the file, and every cannot-push pattern.
    assert "- house rule file `CLAUDE.md`" in lines
    assert "- cannot push `.github/workflows/**`" in lines
    assert "- cannot push `src/pkg/store.py` (from `CLAUDE.md`)" in lines
    assert lines[-1] == "Nothing was cut to stay within 1,500 tokens."
    assert _bytes(lines) <= ov.MAX_PAGE_BYTES


def test_each_community_has_its_page(ov, built):
    pages = _pages(_render(ov, built))
    ids = sorted(c["id"] for c in built["graph"]["communities"])
    assert sorted(pages) == sorted([ov.MAP_KEY, *ids])
    pkg = _community(built, "src/pkg")
    lines = pages[pkg["id"]]
    assert lines[0] == (f"# Community `src/pkg` `{pkg['id']}`: {pkg['size']} files, "
                        f"{pkg['symbols']} symbols")
    assert lines[1] == "Described by `Users > Loading` at `docs/users.md:3`"
    assert lines[2] == ov.FRAME

    def part(title: str) -> list[str]:
        start = next(i for i, line in enumerate(lines) if line.startswith(f"## {title} ("))
        end = next((i for i in range(start + 1, len(lines))
                    if not lines[i].startswith("- ")), len(lines))
        return lines[start:end]

    assert part("Directories") == ["## Directories (1 of 1)", "- `src/pkg/` (2 files)"]
    assert part("Entry points") == [
        "## Entry points (1 of 1)", "- route `GET /users/{user_id}` in `src/pkg/users.py`"]
    called = part("Most called")
    assert called[1] == "- `load_user` at `src/pkg/users.py:8` (2 callers)"
    assert called[0] == f"## Most called ({len(called) - 1} of {len(called) - 1})"
    assert part("Tests") == ["## Tests (1 of 1)", "- `tests/test_users.py` (covers 3 symbols)"]
    docs = part("Docs naming its files")
    assert docs[1] == "- `docs/users.md:3-5` `Users > Loading` (3 edges)"
    assert "- `CLAUDE.md:1-3` `Rules` (1 edges)" in docs
    # Nothing in the fixture crosses the two communities.
    assert part("Calls") == ["## Calls (0 of 0)"]
    assert part("Called by") == ["## Called by (0 of 0)"]
    assert part("Hot spots")[0].startswith("## Hot spots (")
    assert "- `src/pkg/users.py` (1 changes)" in part("Hot spots")
    rules = part("Rules")
    assert rules[1] == "- `house_rule` `CLAUDE.md` (1 paths)"
    assert "- `doc` `docs/users.md` (2 paths)" in rules
    assert lines[-1] == "Nothing was cut to stay within 1,500 tokens."
    report = _community(built, "lib/report")
    assert "- `docs/report.md:1-3` `Reports` (1 edges)" in pages[report["id"]]


def test_rows_are_numbered_lines_of_one_page_each(ov, built):
    result = _render(ov, built)
    for row in result["rows"]:
        assert set(row) == {"page", "line", "text"}
        assert ov.PAGE_KEY.match(row["page"])
        assert isinstance(row["line"], int) and row["line"] >= 1
    for key, lines in _pages(result).items():
        numbers = sorted(r["line"] for r in result["rows"] if r["page"] == key)
        assert numbers == list(range(1, len(lines) + 1))
    assert result["truncated"] == {}


# --------------------------------------------------------------------------
# determinism
# --------------------------------------------------------------------------

def _reversed_inputs(built: dict) -> dict:
    """Every list of rows reversed, and each community's (unordered) files:
    the order rows arrive in must not matter. Ordered fields inside a row (a
    heading path, a line pair) keep their order."""
    def flip(value: Any, key: str = "") -> Any:
        if isinstance(value, list) and (key == "files" or all(isinstance(v, dict)
                                                               for v in value)):
            return [flip(v) for v in reversed(value)]
        if isinstance(value, dict):
            return {k: flip(value[k], k) for k in reversed(list(value))}
        return value
    return {key: flip(value) for key, value in built.items()}


def test_the_same_rows_in_any_order_give_byte_identical_output(ov, shards, built):
    first = _render(ov, built)
    again = _render(ov, built)
    flipped = _render(ov, _reversed_inputs(built))
    assert shards.canonical(first) == shards.canonical(again) == shards.canonical(flipped)


def test_render_never_mutates_its_input(ov, built):
    before = json.dumps(built, sort_keys=True)
    _render(ov, built)
    assert json.dumps(built, sort_keys=True) == before


# --------------------------------------------------------------------------
# bounds, each with a fixture just over it
# --------------------------------------------------------------------------

def _synthetic(count: int, files_each: int = 2, prefix: str = "pkg") -> dict:
    """`count` communities in the extractor's row shape (repo_index_extract.communities)."""
    communities, files, symbols = [], [], []
    for n in range(1, count + 1):
        paths = [f"{prefix}/mod{n:04d}/file{i}.py" for i in range(files_each)]
        communities.append({"id": f"c{n:04d}", "label": f"{prefix}/mod{n:04d}",
                            "files": paths, "size": len(paths), "symbols": len(paths),
                            "cohesion": 1.0})
        files.extend({"path": p} for p in paths)
        symbols.extend({"id": f"{p}#f", "kind": "function", "path": p, "start_line": 1}
                       for p in paths)
    return {"commit_sha": "0" * 40, "files": files, "symbols": symbols, "call_edges": [],
            "symbol_test_map": [], "communities": communities}


def _map_cut(ov: Any, count: int) -> tuple[list[str], int]:
    lines = _pages(ov.render(repo=REPO, graph=_synthetic(count)))[ov.MAP_KEY]
    shown = sum(1 for line in lines if line.startswith("- `pkg/mod"))
    return lines, count - shown


def test_the_map_holds_1500_tokens_and_names_what_it_cut(ov):
    assert ov.MAX_PAGE_BYTES == 1500 * 4
    # The largest map that still fits whole, and one community more.
    fits = next(n for n in range(1, 400) if _map_cut(ov, n + 1)[1] > 0)
    whole, cut = _map_cut(ov, fits)
    assert cut == 0 and whole[-1] == "Nothing was cut to stay within 1,500 tokens."
    over, cut = _map_cut(ov, fits + 1)
    assert cut == 1
    assert over[-1] == "Cut to stay within 1,500 tokens: communities 1"
    assert f"## Communities ({fits} of {fits + 1}, largest first; " \
        "0 small communities: overview --all)" in over
    for lines in (whole, over):
        assert _bytes(lines) <= ov.MAX_PAGE_BYTES
        assert math.ceil(_printed_estimate(ov, lines) / 4) <= 1500
    # Far over: still inside the bound, and the footer names the cut.
    far, cut = _map_cut(ov, 2000)
    assert _printed_estimate(ov, far) <= ov.MAX_PAGE_BYTES and cut > 0
    assert far[-1] == f"Cut to stay within 1,500 tokens: communities {cut}"


def test_a_small_community_is_folded_into_one_count(ov):
    graph = _synthetic(3)
    graph["communities"][2] = {**graph["communities"][2], "files": ["pkg/mod0003/file0.py"],
                               "size": 1}
    lines = _pages(ov.render(repo=REPO, graph=graph))[ov.MAP_KEY]
    assert "## Communities (2 of 2, largest first; 1 small communities: overview --all)" \
        in lines
    assert not [line for line in lines if line.startswith("- `pkg/mod0003`")]
    # A small community still has its page.
    assert "c0003" in _pages(ov.render(repo=REPO, graph=graph))


def _wide(callers: int) -> dict:
    """One community whose page lists `callers` docs naming its file."""
    graph = _synthetic(1)
    sections = [{"id": f"docs/d{n:04d}.md#topic", "path": f"docs/d{n:04d}.md",
                 "heading": ["Topic " + "x" * 40], "level": 1, "lines": [1, 4],
                 "subtree_end": 4} for n in range(callers)]
    edges = [{"kind": "names_file", "from": s["id"], "to": "pkg/mod0001/file0.py",
              "line": 3, "evidence": "code-path", "confidence": 0.95} for s in sections]
    return {"graph": graph, "markdown": {"sections": sections, "edges": edges}}


def test_a_page_holds_1500_tokens_and_each_part_says_what_it_holds(ov, monkeypatch):
    # Parts are capped at MAX_PART_LINES; raise it so the budget is what binds.
    monkeypatch.setattr(ov, "MAX_PART_LINES", 10_000)

    def page(n: int) -> list[str]:
        wide = _wide(n)
        return _pages(ov.render(repo=REPO, graph=wide["graph"],
                                markdown=wide["markdown"]))["c0001"]

    def shown(lines: list[str]) -> int:
        return sum(1 for line in lines if line.startswith("- `docs/d"))

    fits = next(n for n in range(1, 400) if shown(page(n + 1)) < n + 1)
    whole, over = page(fits), page(fits + 1)
    assert shown(whole) == fits and whole[-1] == "Nothing was cut to stay within 1,500 tokens."
    assert shown(over) == fits
    assert f"## Docs naming its files ({fits} of {fits + 1})" in over
    assert over[-1] == "Cut to stay within 1,500 tokens: docs 1"
    assert _bytes(whole) <= ov.MAX_PAGE_BYTES and _bytes(over) <= ov.MAX_PAGE_BYTES


def test_each_part_is_capped_and_says_how_many_it_left_out(ov):
    wide = _wide(ov.MAX_PART_LINES + 1)
    lines = _pages(ov.render(repo=REPO, graph=wide["graph"],
                             markdown=wide["markdown"]))["c0001"]
    total = ov.MAX_PART_LINES + 1
    assert f"## Docs naming its files ({ov.MAX_PART_LINES} of {total})" in lines
    # The cap is not a budget cut: the footer names only what the budget cut.
    assert lines[-1] == "Nothing was cut to stay within 1,500 tokens."


def _crowded() -> dict:
    """One community (two files) holding five symbols called by 1..5 callers
    each, and five tests covering 1..5 of those symbols."""
    graph = _synthetic(1)
    home = "pkg/mod0001/file0.py"
    graph["symbols"] = [{"id": f"{home}#s{i}", "kind": "function", "path": home,
                         "start_line": i + 1} for i in range(1, 6)]
    graph["call_edges"] = [{"from": f"ext/c.py#k{i}_{j}", "to": f"{home}#s{i}",
                            "kind": "call"} for i in range(1, 6) for j in range(i)]
    graph["symbol_test_map"] = [{"symbol": f"{home}#s{s}", "test": f"tests/t{t}.py"}
                                for t in range(1, 6) for s in range(1, t + 1)]
    return graph


def test_the_map_caps_entry_points_and_routes_at_ten_lines(ov):
    entries = [{"path": f"app/e{n:02d}.py", "kind": "cli"} for n in range(8)]
    routes = [{"file": f"app/r{n}.py", "method": "GET", "path": f"/r{n}", "name": "r"}
              for n in range(4)]
    lines = _pages(ov.render(repo=REPO, graph=_synthetic(1),
                             index={"entry_points": entries, "routes": routes}))[ov.MAP_KEY]
    assert ov.MAX_ENTRY_LINES == 10
    assert "## Entry points and routes (10 of 12)" in lines
    assert sum(1 for line in lines if line.startswith(("- entry ", "- route "))) == 10


def test_the_map_names_only_a_communitys_two_most_called_symbols(ov):
    lines = _pages(ov.render(repo=REPO, graph=_crowded()))[ov.MAP_KEY]
    line = next(line for line in lines if line.startswith("- `pkg/mod0001` "))
    assert ov.MAP_MOST_CALLED == 2
    assert "most called `s5` (5), `s4` (4)" in line
    assert "`s3`" not in line


def test_a_page_lists_only_the_three_tests_that_cover_the_most(ov):
    lines = _pages(ov.render(repo=REPO, graph=_crowded()))["c0001"]
    assert ov.MAX_TEST_LINES == 3
    assert "## Tests (3 of 5)" in lines
    listed = [line for line in lines if line.startswith("- `tests/")]
    assert listed == ["- `tests/t5.py` (covers 5 symbols)",
                      "- `tests/t4.py` (covers 4 symbols)",
                      "- `tests/t3.py` (covers 3 symbols)"]
    assert lines[-1] == "Nothing was cut to stay within 1,500 tokens."


def test_the_page_count_is_bounded_largest_first(ov, monkeypatch):
    graph = _synthetic(4)
    graph["communities"][3] = {**graph["communities"][3],
                               "files": [*graph["communities"][3]["files"], "pkg/x.py"],
                               "size": 3}
    monkeypatch.setattr(ov, "MAX_PAGES", 3)
    result = ov.render(repo=REPO, graph=graph)
    # c0004 is the largest; then by id.
    assert sorted(_pages(result)) == ["*", "c0001", "c0002", "c0004"]
    assert result["truncated"] == {"markdown:overview:pages": 1}
    monkeypatch.setattr(ov, "MAX_PAGES", 4)
    assert ov.render(repo=REPO, graph=graph)["truncated"] == {}


def test_a_long_value_is_clipped_to_its_bound(ov):
    long = "a" * (ov.MAX_VALUE_CHARS + 50)
    assert ov.code(long) == "`" + "a" * (ov.MAX_VALUE_CHARS - 1) + "…`"
    assert ov.code("a" * ov.MAX_VALUE_CHARS) == "`" + "a" * ov.MAX_VALUE_CHARS + "`"


def test_an_id_that_cannot_be_a_page_key_gets_no_page(ov):
    graph = _synthetic(2)
    graph["communities"][1] = {**graph["communities"][1], "id": "../../etc"}
    result = ov.render(repo=REPO, graph=graph)
    assert sorted(_pages(result)) == ["*", "c0001"]
    assert result["truncated"] == {"markdown:overview:keys": 1}


def test_nothing_to_say_is_no_rows(ov):
    empty = {"commit_sha": "0" * 40, "files": [{"path": "a.py"}], "symbols": [],
             "call_edges": [], "symbol_test_map": []}
    assert ov.render(repo=REPO, graph=empty) == {"rows": [], "truncated": {}}
    assert ov.render(repo=REPO, graph=empty, index={}, context={},
                     markdown={"sections": [], "edges": []}) == {"rows": [], "truncated": {}}


# --------------------------------------------------------------------------
# names: from the directories, disambiguated, never from a model
# --------------------------------------------------------------------------

def test_namesakes_get_a_deeper_directory_or_a_file_never_a_number(ov):
    rows = [
        {"id": "c0001", "label": "src", "files": ["src/api/a.py", "src/api/b.py", "src/x.py"]},
        {"id": "c0002", "label": "src", "files": ["src/db/a.py", "src/db/b.py", "src/y.py"]},
        {"id": "c0003", "label": "lib", "files": ["lib/a.py", "lib/b.py"]},
        {"id": "c0004", "label": "lib", "files": ["lib/c.py", "lib/d.py"]},
        {"id": "c0005", "label": ".", "files": ["tools/a.py", "tools/b.py"]},
        {"id": "c0006", "label": ".", "files": ["a.py", "b.py"]},
    ]
    assert ov.community_names(rows) == {
        "c0001": "src/api", "c0002": "src/db", "c0003": "lib/a.py", "c0004": "lib/c.py",
        "c0005": "tools", "c0006": "a.py"}
    assert ov.community_names(rows[::-1]) == ov.community_names(rows)


# --- namesakes in a real tree, built by the real extractor -------------------

def _pair(first: str, second: str, caller: str, callee: str) -> dict[str, str]:
    """Two files of one directory that only call each other: one community."""
    return {first: (f"from .{Path(second).stem} import {callee}\n\n\n"
                    f"def {caller}():\n    return {callee}()\n"),
            second: f"def {callee}():\n    return 1\n"}


#: Three communities whose label is `app` (two pairs and one whose files are
#: mostly under `app/sub`), and two whose label is `lib`.
NAMESAKES: dict[str, str] = {
    **_pair("app/a_one.py", "app/a_two.py", "a_one", "a_two"),
    **_pair("app/b_one.py", "app/b_two.py", "b_one", "b_two"),
    "app/c_main.py": ("from .sub.x.c_x import cx\nfrom .sub.y.c_y import cy\n\n\n"
                      "def c_main():\n    return cx() + cy()\n"),
    "app/sub/x/c_x.py": "def cx():\n    return 1\n",
    "app/sub/y/c_y.py": "def cy():\n    return 2\n",
    **_pair("lib/p_one.py", "lib/p_two.py", "p_one", "p_two"),
    **_pair("lib/q_one.py", "lib/q_two.py", "q_one", "q_two"),
}
#: The name each namesake gets: a deeper directory holding most of its files
#: (`app/sub`), else its first file in path order.
NAMESAKE_NAMES = {"app/a_one.py": "app/a_one.py", "app/b_one.py": "app/b_one.py",
                  "app/c_main.py": "app/sub", "lib/p_one.py": "lib/p_one.py",
                  "lib/q_one.py": "lib/q_one.py"}


def _graph_of(root: Path, files: dict[str, str]) -> dict:
    extractor = _load("repo_index_extract", EXTRACTOR)
    repo = fx.build_repo(root / "repo", files)
    out = root / "graph.json"
    assert extractor.main(["--repo", str(repo), "--out", str(root / "index.json"),
                           "--graph-out", str(out)]) == 0
    return json.loads(out.read_text())


def _tracked(paths: list[str]) -> set[str]:
    """The tracked files and every directory holding one, `.` the root."""
    out = {".", *paths}
    for path in paths:
        while "/" in path:
            path = path.rsplit("/", 1)[0]
            out.add(path)
    return out


def _named_by_member(ov: Any, graph: dict) -> dict[str, str]:
    names = ov.community_names(graph["communities"])
    return {member: names[c["id"]] for c in graph["communities"]
            for member in c["files"] if member in NAMESAKE_NAMES}


@pytest.fixture(scope="module")
def namesakes(tmp_path_factory) -> dict:
    return _graph_of(tmp_path_factory.mktemp("namesakes"), NAMESAKES)


def test_communities_sharing_a_directory_are_named_by_tracked_paths(ov, namesakes):
    labels = sorted(c["label"] for c in namesakes["communities"])
    assert labels == ["app", "app", "app", "lib", "lib"], namesakes["communities"]
    assert _named_by_member(ov, namesakes) == NAMESAKE_NAMES
    names = ov.community_names(namesakes["communities"])
    tracked = _tracked([f["path"] for f in namesakes["files"]])
    assert len(set(names.values())) == len(names)
    assert [n for n in names.values() if n not in tracked or "(" in n] == []
    # The page and its map line carry that name.
    pages = _pages(ov.render(repo=REPO, graph=namesakes))
    for cid, name in names.items():
        assert pages[cid][0].startswith(f"# Community `{name}` `{cid}`: "), pages[cid][0]


def test_namesakes_keep_their_names_across_builds_and_unrelated_files(ov, namesakes,
                                                                      tmp_path):
    again = _graph_of(tmp_path / "again", NAMESAKES)
    grown = _graph_of(tmp_path / "grown",
                      {**NAMESAKES, **_pair("tools/t_one.py", "tools/t_two.py",
                                            "t_one", "t_two")})
    assert ov.community_names(again["communities"]) == \
        ov.community_names(namesakes["communities"])
    for graph in (namesakes, again, grown):
        assert _named_by_member(ov, graph) == NAMESAKE_NAMES


# --- this repository, built by the real extractor and writer -----------------

def _index_this_repository() -> dict:
    """This checkout's rows as the index run makes them, and its overview's map."""
    ov, shards = _load("repo_index_overview", OVERVIEW), _load("repo_graph_shards", WRITER)
    extractor = _load("repo_index_extract", EXTRACTOR)
    facts = extractor.extract(REPO_ROOT, extractor.Budget())
    graph = json.loads(extractor.dumps(extractor.graph_document(facts)))
    index = extractor.index_document(facts)
    context = shards.mine_context(REPO_ROOT, graph)
    markdown = shards.mine_markdown(REPO_ROOT, graph)
    sections = {name: index.get(name) or [] for name in shards.DOCUMENT_SECTIONS}
    result = ov.render(repo=REPO, graph=graph, index=sections, context=context["layers"],
                       markdown=markdown["rows"])
    return {"graph": {name: graph[name] for name in ("communities", "files")},
            "map": _pages(result)["*"]}


@pytest.fixture(scope="module")
def this_repository() -> dict:
    """`_index_this_repository`, run in a child process (2026-12-27).

    It takes about 90 s. scripts/changed-guards.sh has faulthandler dump every
    thread's stack at 60 s, and on Python 3.11 that dump reads the frames of
    running threads without the GIL: it crashed the xdist worker here. While
    the child works, this process only waits, so its frames hold still.
    """
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool:
        return pool.submit(_index_this_repository).result()


def test_every_community_name_of_this_repository_is_a_path_in_its_tree(ov,
                                                                        this_repository):
    graph = this_repository["graph"]
    names = ov.community_names(graph["communities"])
    tracked = _tracked([f["path"] for f in graph["files"]])
    missing = sorted(n for n in names.values()
                     if n not in tracked or not (REPO_ROOT / n).exists())
    print(f"{len(names)} community names, {len(names) - len(missing)} tracked paths")
    assert len(names) == len(graph["communities"]) > 1
    assert missing == []
    assert len(set(names.values())) == len(names)


def _printed_estimate(ov: Any, lines: list[str]) -> int:
    """The map's printed bytes by the renderer's stated overhead."""
    return (_bytes(lines) + ov.MAP_PRINT_ROW_BYTES * len(lines) + ov.MAP_PRINT_HEADER_BYTES
            + ov.MAP_PRINT_PAGES * ov.MAP_PRINT_FRAME_BYTES + ov.MAP_PRINT_TRAILER_BYTES)


def _printed_by_lookup(lines: list[str]) -> list[str]:
    """`swarm-lookup overview` as printed, page after page, through lookup's
    own `_doc_page`, with the snapshot header on the first page only."""
    from agent_worker.graphmcp import lookup

    block = {"index_sha": "0123456789abcdef", "behind_by": 0,
             "changed_since_index": 0, "dirty": 0}
    frame = lookup._frame(block, "the repository's overview")
    rows = lookup._rows_shown([(f"overview/*:{n}", text)
                               for n, text in enumerate(lines, start=1)])
    out: list[str] = []
    offset = 0
    while True:
        page: list[str] = []
        top = [lookup.header(block), frame] if offset == 0 else [frame]
        lookup._doc_page(page.append, page.append, top, rows, ["overview"], offset,
                         lookup.DEFAULT_LIMIT, [], "")
        out.extend(page)
        shown = len(page) - len(top) - 1
        assert shown > 0
        offset += shown
        if offset >= len(rows):
            return out


def test_the_map_as_printed_holds_1500_tokens_on_this_repository(ov, this_repository):
    lines = this_repository["map"]
    printed = _printed_by_lookup(lines)
    size = sum(len(text.encode("utf-8")) for text in printed)
    print(f"map: {len(lines)} lines, {_bytes(lines)} bytes stored, {size} printed by lookup "
          f"({math.ceil(size / 4)} tokens)")
    assert math.ceil(size / 4) <= 1500
    estimate = _printed_estimate(ov, lines)
    print(f"map: {estimate} bytes printed by the stated overhead")
    assert len(lines) <= ov.MAP_MAX_LINES
    assert math.ceil(estimate / 4) <= 1500
    assert size <= estimate
    assert math.ceil(size / 4) <= 1500


def test_the_print_overheads_are_lookups_own(ov):
    """Each overhead the map's budget subtracts, recomputed from lookup.py."""
    from agent_worker.graphmcp import lookup

    worst = {"index_sha": "0123456789abcdef", "behind_by": 99999,
             "changed_since_index": 99999, "dirty": 99999}
    assert len(lookup.header(worst)) + 1 <= ov.MAP_PRINT_HEADER_BYTES
    assert len(lookup.header({})) + 1 <= ov.MAP_PRINT_HEADER_BYTES
    assert len(lookup._frame(worst, "the repository's overview")) + 1 \
        <= ov.MAP_PRINT_FRAME_BYTES
    first = f"cut 999 of 999; next page: {lookup._next_command(['overview'], 999, 60)}"
    assert len(first) + 1 + len("cut 0 of 999") + 1 <= ov.MAP_PRINT_TRAILER_BYTES
    assert len("overview/*:999  ") <= ov.MAP_PRINT_ROW_BYTES
    assert lookup.DEFAULT_LIMIT * ov.MAP_PRINT_PAGES == ov.MAP_MAX_LINES
    assert ov.MAP_BYTES == 6000 - 104 - 2 * 210 - 75 == 5401


# --------------------------------------------------------------------------
# hostile names cannot forge structure
# --------------------------------------------------------------------------

HOSTILE = [
    "evil\n# Forged heading",
    "evil\r\n## Forged part",
    "evil - forged line",
    "evil\u0085next",
    "evil\x1b[31mred",
    "evil‮ecilam",
    "evil` [link](https://example.invalid) `",
    "evil``` <script>alert(1)</script>",
    "`",
    "evil | col | *strong* _em_ <b>",
]

#: A CommonMark code span: a backtick run, then the first run of the same length.
_SPAN = re.compile(r"(?<!`)(`+)(?!`)( ?)(.*?)\2(?<!`)\1(?!`)")
_ALLOWED_LINE = ("# Overview of ", "# Community ", "## ", "- ", "Described by ",
                 "Cut to stay within ", "Nothing was cut ")


def _outside_spans(line: str) -> str:
    return _SPAN.sub("", line)


@pytest.mark.parametrize("hostile", HOSTILE)
def test_a_hostile_name_stays_inside_one_code_span(ov, hostile):
    span = ov.code(hostile)
    assert "\n" not in span and "\r" not in span
    assert not [ch for ch in span if ch in "  \u0085\x1b‮"]
    match = _SPAN.fullmatch(span)
    assert match is not None, span
    # The fence is longer than any backtick run inside, so nothing closes it early.
    inside = match.group(3)
    assert max((len(r) for r in re.findall(r"`+", inside)), default=0) < len(match.group(1))


@pytest.mark.parametrize("hostile", HOSTILE)
def test_hostile_paths_headings_and_symbols_forge_no_line_or_heading(ov, hostile):
    path = f"pkg/{hostile}/file.py"
    graph = {
        "commit_sha": "0" * 40, "files": [{"path": path}, {"path": "pkg/ok/b.py"}],
        "symbols": [{"id": f"{path}#{hostile}", "kind": "function", "path": path,
                     "start_line": 1},
                    {"id": "pkg/ok/b.py#g", "kind": "function", "path": "pkg/ok/b.py",
                     "start_line": 1}],
        "call_edges": [{"from": "pkg/ok/b.py#g", "to": f"{path}#{hostile}", "kind": "call",
                        "confidence": 0.9}],
        "symbol_test_map": [],
        "communities": [{"id": "c0001", "label": f"pkg/{hostile}",
                         "files": [path, "pkg/ok/b.py"], "size": 2, "symbols": 2}],
    }
    section = {"id": f"docs/{hostile}.md#x", "path": f"docs/{hostile}.md",
               "heading": [hostile, hostile], "level": 2, "lines": [1, 2], "subtree_end": 2}
    markdown = {"sections": [section], "edges": [
        {"kind": "names_file", "from": section["id"], "to": path, "line": 2,
         "evidence": "code-path", "confidence": 0.95}]}
    index = {"entry_points": [{"path": path, "kind": hostile}],
             "routes": [{"kind": "http", "file": path, "method": "GET", "path": f"/{hostile}"}],
             "hot_spots": [{"path": path, "changes": 3}]}
    context = {"rules": [{"path": path, "kind": hostile, "source": f"{hostile}.md"}],
               "cannot_push": [{"pattern": hostile, "source": f"{hostile}/CLAUDE.md"}]}
    result = ov.render(repo=hostile, graph=graph, index=index, context=context,
                       markdown=markdown)
    pages = _pages(result)
    assert sorted(pages) == ["*", "c0001"]
    for lines in pages.values():
        for line in lines:
            assert line.startswith(_ALLOWED_LINE) or line == ov.FRAME, repr(line)
            assert not [ch for ch in line if ch in "\n\r  \u0085\x1b‮"]
            outside = _outside_spans(line)
            for marker in ("Forged", "forged", "<script", "](", "*strong*", "<b>", "ecilam",
                           "evil"):
                assert marker not in outside, (line, outside)
    # The same tree with benign names renders the same number of lines.
    assert len(pages["c0001"]) == len(_pages(ov.render(
        repo="benign", graph=json.loads(json.dumps(graph).replace(
            json.dumps(hostile)[1:-1], "benign")),
        index=json.loads(json.dumps(index).replace(json.dumps(hostile)[1:-1], "benign")),
        context=json.loads(json.dumps(context).replace(json.dumps(hostile)[1:-1], "benign")),
        markdown=json.loads(json.dumps(markdown).replace(json.dumps(hostile)[1:-1],
                                                         "benign"))))["c0001"])


def test_malformed_rows_give_fewer_lines_never_an_exception(ov):
    graph = {"commit_sha": "0" * 40, "files": [None, 3, {"path": None}],
             "symbols": ["x", {"id": None}], "call_edges": [{"from": 1}, None],
             "symbol_test_map": [7], "communities": [
                 None, {"id": "c0001"}, {"id": "c0002", "files": "notalist"},
                 {"id": "c0003", "label": 5, "files": ["a/b.py", None, 4], "size": "x"}]}
    result = ov.render(repo=REPO, graph=graph, index={"routes": [None, {"file": 3}]},
                       context={"rules": "x", "cannot_push": [None]},
                       markdown={"sections": [{"id": 1}], "edges": [None]})
    assert result["rows"]


# --------------------------------------------------------------------------
# purity, and the constants restated from beside it
# --------------------------------------------------------------------------

def test_the_module_imports_nothing_impure():
    tree = ast.parse(OVERVIEW.read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {"__future__", "posixpath", "re", "unicodedata", "typing",
                        "collections"}, imported


def test_the_house_rule_files_are_the_history_miners(ov):
    history = _load("repo_index_history", HISTORY)
    assert ov.HOUSE_RULE_FILES == history.HOUSE_RULE_FILES


def test_the_page_key_is_the_writers(ov, shards):
    assert ov.PAGE_KEY.pattern == shards.OVERVIEW_KEY.pattern
    assert ov.MAP_KEY == shards.WHOLE
