# source-text: contract - the extractor must import nothing impure, and its DOC_GENERIC_BASENAMES must equal changed-guards.sh's GENERIC_BASENAMES
"""The section and edge extractor of the document layer.

docs/design/document-layer.md, "What a document node is" and "Edges", lane
"Section and edge extractor". `repo_index_markdown.extract` is pure: it takes
the tracked tree as {path: bytes} and returns section rows and edge rows. These
tests hold the design's hard cases: heading forms, what is not a heading, ids
and anchors, front matter, the caps, every edge evidence kind and the drop
rules, a changelog, malformed bytes, CRLF and determinism. They also hold that
the history miner resolves paths through the shared resolver that moved here.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import sys
from pathlib import Path
from typing import Any, Mapping

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_DIR = REPO_ROOT / "images" / "agent-runtime-indexer" / "repo-index"
MARKDOWN = TOOL_DIR / "repo_index_markdown.py"
HISTORY = TOOL_DIR / "repo_index_history.py"
CHANGED_GUARDS = REPO_ROOT / "scripts" / "changed-guards.sh"


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, f"nothing at {path}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def md() -> Any:
    return _load("repo_index_markdown", MARKDOWN)


def _never(_text: str) -> bool:
    return False


def _run(md: Any, files: Mapping[str, bytes | None], **kw: Any) -> dict[str, Any]:
    kw.setdefault("withhold", _never)
    return md.extract(files, **kw)


def _sections(result: dict[str, Any], path: str) -> list[dict[str, Any]]:
    return [s for s in result["sections"] if s["path"] == path]


def _by_id(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in result["sections"]}


def _edges(result: dict[str, Any], **match: Any) -> list[dict[str, Any]]:
    return [e for e in result["edges"] if all(e.get(k) == v for k, v in match.items())]


# --- what a section is ----------------------------------------------------------

def test_nested_and_skipped_levels_give_heading_paths_lines_and_subtrees(md):
    text = (
        "intro line\n"        # 1
        "# Top\n"             # 2
        "body\n"              # 3
        "### Deep\n"          # 4  skips level 2
        "deep body\n"         # 5
        "## Mid\n"            # 6
        "mid body\n"          # 7
        "#### Leaf\n"         # 8
        "leaf\n"              # 9
        "# Second\n"          # 10
        "end\n"               # 11
    )
    rows = _sections(_run(md, {"docs/a.md": text.encode()}), "docs/a.md")
    got = [(r["id"], r["heading"], r["level"], r["lines"], r["subtree_end"]) for r in rows]
    assert got == [
        ("docs/a.md#", [], 0, [1, 1], 1),
        ("docs/a.md#top", ["Top"], 1, [2, 3], 9),
        ("docs/a.md#top/deep", ["Top", "Deep"], 3, [4, 5], 5),
        ("docs/a.md#top/mid", ["Top", "Mid"], 2, [6, 7], 9),
        ("docs/a.md#top/mid/leaf", ["Top", "Mid", "Leaf"], 4, [8, 9], 9),
        ("docs/a.md#second", ["Second"], 1, [10, 11], 11),
    ]


def test_no_preamble_section_when_the_file_opens_with_a_heading(md):
    rows = _sections(_run(md, {"a.md": b"# Only\n\ntext\n"}), "a.md")
    assert [r["id"] for r in rows] == ["a.md#only"]
    assert rows[0]["lines"] == [1, 3]


def test_setext_and_atx_headings(md):
    text = (
        "Title Here\n"        # 1
        "==========\n"        # 2
        "para\n"              # 3
        "\n"                  # 4
        "Sub Part\n"          # 5
        "---\n"               # 6
        "x\n"                 # 7
        "\n"                  # 8
        "---\n"               # 9  a thematic break after a blank line
        "## Closed ATX ##\n"  # 10
        "   ### Indented three\n"  # 11
        "    # four spaces is code, not a heading\n"  # 12
        "#NoSpace is not a heading\n"  # 13
        "#\n"                 # 14 an empty heading
    )
    rows = _sections(_run(md, {"s.md": text.encode()}), "s.md")
    got = [(r["heading"], r["level"], r["lines"][0]) for r in rows]
    assert got == [
        (["Title Here"], 1, 1),
        (["Title Here", "Sub Part"], 2, 5),
        (["Title Here", "Closed ATX"], 2, 10),
        (["Title Here", "Closed ATX", "Indented three"], 3, 11),
        ([""], 1, 14),
    ]
    assert rows[1]["lines"] == [5, 9]
    assert rows[4]["id"] == "s.md#-2"  # the empty slug at the top is the preamble's id


def test_setext_underline_after_a_list_item_or_table_row_is_not_a_heading(md):
    text = "- item\n---\n| a | b |\n---\nplain\n===\n"
    rows = _sections(_run(md, {"s.md": text.encode()}), "s.md")
    assert [(r["heading"], r["level"]) for r in rows] == [([], 0), (["plain"], 1)]


def test_headings_inside_fences_and_html_comments_are_not_headings(md):
    text = (
        "# Real\n"
        "```bash\n"
        "# not a heading\n"
        "~~~\n"               # a different fence character does not close it
        "## still code\n"
        "```\n"
        "~~~~\n"
        "# also code\n"
        "~~~~~\n"
        "<!--\n"
        "# commented out\n"
        "-->\n"
        "<!-- # inline comment --> text\n"
        "## After\n"
    )
    result = _run(md, {"f.md": text.encode()})
    rows = _sections(result, "f.md")
    assert [r["heading"] for r in rows] == [["Real"], ["Real", "After"]]
    assert rows[0]["counts"]["fences"] == 2


def test_a_stray_comment_marker_hides_nothing_and_short_comments_close(md):
    text = "# A\n\nUse the <!-- marker to open.\n\n# B\n\nsee [x](x.py)\n\n<!-->\n\n# C\n"
    result = _run(md, {"a.md": text.encode(), "x.py": b""})
    assert [r["id"] for r in result["sections"]] == ["a.md#a", "a.md#b", "a.md#c"]
    assert [(e["from"], e["to"]) for e in result["edges"]] == [("a.md#b", "x.py")]


def test_html_blocks_hold_no_headings_and_no_edges(md):
    text = ("<details>\n<summary>More</summary>\n## Hidden\n[x](x.py)\n</details>\n\n"
            "<p align=\"center\">\n# Logo\n</p>\n\n<pre>\n# no\n\n# still no\n</pre>\n"
            "# Real\n")
    result = _run(md, {"a.md": text.encode(), "x.py": b""})
    assert [r["id"] for r in result["sections"]] == ["a.md#", "a.md#real"]
    assert result["edges"] == []


def test_fences_inside_quotes_and_list_items_make_no_edges(md):
    text = ("# A\n> ```\n> [x](x.py)\n> ```\n\n- step:\n\n    ```sh\n    cat docs/x.py  [x](x.py)\n"
            "    ```\n\n> ```\n> unclosed in a quote\n\n# B\n[y](x.py)\n\n- item\n\n    ```\n"
            "    unclosed in a list item\nback at the margin `x.py`\n")
    result = _run(md, {"a.md": text.encode(), "x.py": b"", "docs/x.py": b""})
    assert [r["id"] for r in result["sections"]] == ["a.md#a", "a.md#b"]
    assert _by_id(result)["a.md#a"]["counts"]["fences"] == 3
    assert [(e["from"], e["line"]) for e in result["edges"]] == [("a.md#b", 16),
                                                               ("a.md#b", 22)]


def test_an_unclosed_fence_runs_to_the_end_of_the_file(md):
    text = "# A\n```\n# hidden\n`docs/x.md`\n"
    result = _run(md, {"f.md": text.encode(), "docs/x.md": b"x\n"})
    assert [r["heading"] for r in _sections(result, "f.md")] == [["A"]]
    assert not _edges(result, to="docs/x.md")


def test_duplicate_heading_text_ids_and_anchors(md):
    text = (
        "# Setup\n"
        "## Notes\n"
        "## Notes\n"
        "## Notes\n"
        "# Other\n"
        "## Notes\n"
    )
    rows = _sections(_run(md, {"d.md": text.encode()}), "d.md")
    assert [r["id"] for r in rows] == [
        "d.md#setup", "d.md#setup/notes", "d.md#setup/notes-2", "d.md#setup/notes-3",
        "d.md#other", "d.md#other/notes",
    ]
    # The renderer's anchors are unique over the whole document.
    assert [r["anchor"] for r in rows] == ["setup", "notes", "notes-1", "notes-2", "other",
                                           "notes-3"]


def test_slugs_follow_the_renderer(md):
    text = "# Hello, `World` & [Friends](x.md)!\n## 2.3 Snake_case — Ünïcode\n"
    rows = _sections(_run(md, {"s.md": text.encode()}), "s.md")
    assert rows[0]["anchor"] == "hello-world--friends"
    assert rows[1]["anchor"] == "23-snake_case--ünïcode"
    assert rows[1]["number"] == "2.3"
    assert rows[0]["number"] == ""


def test_heading_numbers(md):
    text = "# 1. One\n## 2.3 Two three\n## §4.1 Section sign\n## 10 Ten\n## v2 Not\n"
    rows = _sections(_run(md, {"n.md": text.encode()}), "n.md")
    assert [r["number"] for r in rows] == ["1", "2.3", "4.1", "10", ""]


def test_front_matter_is_skipped_and_its_title_names_the_preamble(md):
    text = (
        "---\n"
        "title: \"Agent: reviewer\"\n"
        "description: names `docs/x.md`\n"
        "# not a heading\n"
        "---\n"
        "You review code.\n"
        "# Real\n"
    )
    result = _run(md, {"p/agent.md": text.encode(), "docs/x.md": b"x\n"})
    rows = _sections(result, "p/agent.md")
    assert [(r["id"], r["heading"], r["level"]) for r in rows] == [
        ("p/agent.md#", ["Agent: reviewer"], 0),
        ("p/agent.md#real", ["Real"], 1),
    ]
    assert rows[0]["lead"] == "You review code."
    assert not _edges(result, to="docs/x.md")


def test_an_unclosed_front_matter_block_is_a_thematic_break(md):
    rows = _sections(_run(md, {"a.md": b"---\ntitle: x\n# Head\n"}), "a.md")
    assert [r["heading"] for r in rows] == [[], ["Head"]]


def test_heading_parts_are_clipped(md):
    long = "W" * 300
    rows = _sections(_run(md, {"a.md": f"# {long}\n".encode()}), "a.md")
    assert rows[0]["heading"] == ["W" * 120]
    assert rows[0]["anchor"] == "w" * 300


def test_digest_counts_and_pointers_not_bodies(md):
    text = (
        "# Table\n"
        "Intro sentence here. Second sentence.\n"
        "\n"
        "| a | b |\n"
        "|---|---|\n"
        "| 1 | 2 |\n"
        "```\n"
        "code\n"
        "```\n"
    )
    data = text.encode()
    row = _sections(_run(md, {"t.md": data}), "t.md")[0]
    assert row["digest"] == hashlib.sha256(data).hexdigest()
    assert row["counts"] == {"lines": 9, "fences": 1, "table_rows": 2, "edges": 0,
                             "ambiguous": 0, "broken_links": 0}
    assert row["lead"] == "Intro sentence here."
    assert set(row) == {"id", "path", "heading", "level", "anchor", "number", "lines",
                        "subtree_end", "digest", "lead", "counts", "ambiguous"}
    assert "code" not in repr(row)


def test_lead_is_empty_when_the_section_opens_with_code_or_a_table(md):
    text = "# A\n```\nx\n```\nprose after.\n# B\n| a |\n|---|\n# C\n\n> Quoted lead. More.\n"
    rows = _sections(_run(md, {"l.md": text.encode()}), "l.md")
    assert [r["lead"] for r in rows] == ["", "", "Quoted lead."]


def test_a_lead_does_not_end_at_a_number(md):
    text = "# A\n**1. `apps/x/` is frozen.** Import from it.\n# B\nStep 2. Then more.\n"
    rows = _sections(_run(md, {"l.md": text.encode()}), "l.md")
    assert [r["lead"] for r in rows] == ["**1. `apps/x/` is frozen.**", "Step 2. Then more."]


def test_lead_is_at_most_200_characters(md):
    text = "# A\n" + "word " * 100 + "\n"
    lead = _sections(_run(md, {"l.md": text.encode()}), "l.md")[0]["lead"]
    assert len(lead) <= 200
    assert lead.startswith("word word")


def test_a_lead_with_a_credential_shaped_run_is_stored_empty(md):
    from swarm_redaction.rules import redact

    secret = "ghp_" + "Ab1" * 12

    def withhold(text: str) -> bool:
        return redact(text).count > 0

    text = f"# A\nThe token is {secret} here.\n# B\nPlain prose.\n"
    rows = _sections(md.extract({"l.md": text.encode()}, withhold=withhold), "l.md")
    assert [r["lead"] for r in rows] == ["", "Plain prose."]
    assert secret not in repr(rows)


def test_without_a_credential_check_no_lead_is_stored(md):
    rows = _sections(md.extract({"l.md": b"# A\nPlain prose.\n"}), "l.md")
    assert rows[0]["lead"] == ""


# --- which files ------------------------------------------------------------------

def test_vendored_generated_fixture_and_unreadable_markdown_is_left_out(md):
    files: dict[str, bytes | None] = {
        "docs/a.md": b"# A\n",
        "node_modules/p/README.md": b"# x\n",
        "vendor/x.md": b"# x\n",
        "third_party/x.md": b"# x\n",
        "dist/x.md": b"# x\n",
        "web/build/x.md": b"# x\n",
        "tests/fixtures/x.md": b"# x\n",
        "pkg/testdata/x.mdx": b"# x\n",
        "ui/__snapshots__/x.md": b"# x\n",
        "gen/out.md": b"# x\n",
        "docs/link.md": None,  # a symlink or unreadable file: the caller passes None
        "docs/b.mdx": b"# B\n",
        "docs/c.txt": b"# not markdown\n",
    }
    result = _run(md, files, generated=["gen/*.md"])
    assert sorted({s["path"] for s in result["sections"]}) == ["docs/a.md", "docs/b.mdx"]


def test_a_file_over_the_cap_is_one_node_with_no_sections(md):
    big = b"# H\n" + b"x" * (md.MAX_FILE_BYTES)
    at_cap = b"# H\n" + b"x" * (md.MAX_FILE_BYTES - 5) + b"\n"
    assert len(at_cap) == md.MAX_FILE_BYTES
    result = _run(md, {"big.md": big, "cap.md": at_cap})
    rows = _sections(result, "big.md")
    assert [(r["id"], r["heading"], r["level"], r["lines"]) for r in rows] == [
        ("big.md#", [], 0, [0, 0])]
    assert "markdown:file:big.md" in result["truncated"]
    assert [r["id"] for r in _sections(result, "cap.md")] == ["cap.md#h"]


def test_a_very_long_section_is_one_row_of_pointers(md):
    body = "".join(f"line {i} of prose.\n" for i in range(150_000))
    result = _run(md, {"long.md": ("# Long\n" + body).encode()})
    (row,) = _sections(result, "long.md")
    assert row["lines"] == [1, 150_001]
    assert row["counts"]["lines"] == 150_001
    assert len(repr(row)) < 1_000


def test_the_file_section_and_edge_caps(md, monkeypatch):
    monkeypatch.setattr(md, "MAX_FILES", 3)
    files = {f"d/{i}.md": b"# H\n" for i in range(5)}
    result = _run(md, files)
    assert sorted({s["path"] for s in result["sections"]}) == ["d/0.md", "d/1.md", "d/2.md"]
    assert "markdown:files" in result["truncated"]
    assert result["dropped"]["markdown:files"] == 2

    monkeypatch.setattr(md, "MAX_FILES", 5000)
    monkeypatch.setattr(md, "MAX_SECTIONS", 4)
    result = _run(md, {"a.md": b"# 1\n# 2\n# 3\n", "b.md": b"# 1\n# 2\n# 3\n"})
    assert [s["id"] for s in result["sections"]] == ["a.md#1", "a.md#2", "a.md#3", "b.md#1"]
    assert result["dropped"]["markdown:sections"] == 2

    monkeypatch.setattr(md, "MAX_SECTIONS", 50_000)
    monkeypatch.setattr(md, "MAX_EDGES", 2)
    files = {"a.md": b"# A\n[x](x.py) `x.py` `uniquename_fn`\n", "x.py": b"pass\n"}
    result = _run(md, files, symbols=["x.py#uniquename_fn"])
    # Lowest confidence goes first: the 0.5 bare-name edge is the one cut.
    assert sorted(e["evidence"] for e in result["edges"]) == ["code-path", "link"]
    assert result["dropped"]["markdown:edges"] == 1
    assert "markdown:edges" in result["truncated"]


def test_edges_of_a_section_cut_by_the_cap_go_with_it(md, monkeypatch):
    monkeypatch.setattr(md, "MAX_SECTIONS", 2)
    text = "# A\n\n# B\n[x](x.py)\n\n# C\ndocs/y.py\n"
    result = _run(md, {"a.md": text.encode(), "x.py": b"", "docs/y.py": b""})
    assert [(e["from"], e["to"]) for e in result["edges"]] == [("a.md#b", "x.py")]
    assert _by_id(result)["a.md#b"]["counts"]["edges"] == 1


@pytest.mark.parametrize("files", [
    {"a.md": b"-" + b" " * 200_000 + b"x\n"},
    {"a.md": b"|-" + b"\t" * 200_000 + b"x\n"},
    {"a.md": b"x\n", "s.py": b"../" * 200_000 + b"x .md\n"},
    {"a.md": b"# A\n" + b"<!-- " * 100_000 + b"\n"},
])
def test_hostile_lines_take_linear_time(md, files):
    import time

    started = time.monotonic()
    _run(md, files)
    assert time.monotonic() - started < 10, "a quadratic path: 200,000 characters take hours"


def test_the_default_caps_are_the_designs(md):
    assert md.MAX_FILES == 5_000
    assert md.MAX_SECTIONS == 50_000
    assert md.MAX_EDGES == 100_000
    assert md.MAX_FILE_BYTES == 4 * 1024 * 1024
    assert md.MAX_LEAD_CHARS == 200
    assert md.MAX_HEADING_CHARS == 120
    assert md.MAX_AMBIGUOUS == 20
    assert md.MAX_SOURCE_BYTES == 1024 * 1024


# --- edges: links -----------------------------------------------------------------

TREE: dict[str, bytes | None] = {
    "docs/guide.md": (
        "# Guide\n"                                       # 1
        "See [the api](../apps/api/main.py).\n"           # 2 file
        "See [ops](ops.md#rolling-back) and [top](#guide).\n"  # 3 anchors
        "See [dir](../apps/api/) and [dir2](../apps).\n"  # 4 directories
        "See [gone](missing.md) and [out](../../etc/passwd).\n"  # 5 broken, leaves tree
        "See [web](https://example.com/a.md) and <https://example.com>.\n"  # 6 URLs
        "See [ref link][api] and [Ops] and [nope][undefined].\n"  # 7 reference style
        "![image](../apps/api/main.py)\n"                 # 8 an image is not a link
        "See [bad anchor](ops.md#no-such-heading) and [self](#nowhere).\n"  # 9
        "See [root](/docs/ops.md) and [q](ops.md?plain=1#rolling-back).\n"  # 10
        "See [space](my%20notes.md).\n"                   # 11
        "\n"
        "[api]: ../apps/api/main.py\n"                    # 13
        "[ops]: <ops.md> \"Ops title\"\n"                 # 14
    ).encode(),
    "docs/ops.md": b"# Ops\n## Rolling back\ntext\n",
    "docs/my notes.md": b"notes\n",
    "apps/api/main.py": b"def serve():\n    pass\n",
    "apps/api/util.py": b"",
}


def test_links_to_files_anchors_and_directories(md):
    result = _run(md, TREE)
    from_guide = _edges(result, **{"from": "docs/guide.md#guide"})
    got = sorted((e["line"], e["kind"], e["to"], e["evidence"], e["confidence"])
                 for e in from_guide)
    assert got == [
        (2, "links_file", "apps/api/main.py", "link", 1.0),
        (3, "links_section", "docs/guide.md#guide", "link-anchor", 1.0),
        (3, "links_section", "docs/ops.md#ops/rolling-back", "link-anchor", 1.0),
        (4, "links_file", "apps", "link", 1.0),
        (4, "links_file", "apps/api", "link", 1.0),
        (7, "links_file", "apps/api/main.py", "link", 1.0),
        (7, "links_file", "docs/ops.md", "link", 1.0),
        (9, "links_file", "docs/ops.md", "link", 1.0),
        (10, "links_section", "docs/ops.md#ops/rolling-back", "link-anchor", 1.0),
        (11, "links_file", "docs/my notes.md", "link", 1.0),
    ]
    guide = _by_id(result)["docs/guide.md#guide"]
    # missing.md and #nowhere are broken; ../../etc/passwd leaves the tree and is
    # dropped without being resolved; URLs and the site-absolute path are not edges.
    assert guide["counts"]["broken_links"] == 2
    assert guide["counts"]["edges"] == len(from_guide)
    assert not [e for e in result["edges"] if "passwd" in e["to"] or "example" in e["to"]]


def test_a_dotdot_path_never_resolves_outside_the_tree(md):
    files: dict[str, bytes | None] = {
        "a.md": b"# A\n[x](../a.md) [y](../../x/b.md) `../a.md` `../../x/b.md`\n",
        "x/b.md": b"b\n",
    }
    result = _run(md, files)
    assert result["edges"] == []
    assert _by_id(result)["a.md#a"]["counts"]["broken_links"] == 0


def test_links_inside_code_spans_fences_and_comments_are_not_links(md):
    text = (
        "# A\n"
        "`[x](b.md)`\n"
        "```\n[y](b.md)\n```\n"
        "<!-- [z](b.md) -->\n"
        "<!--\n[w](b.md)\n-->\n"
    )
    result = _run(md, {"a.md": text.encode(), "b.md": b"b\n"})
    assert not _edges(result, kind="links_file")


# --- edges: inline code and bare paths ------------------------------------------------

SYMBOLS = [
    "apps/api/main.py#serve",
    "apps/api/main.py#Router.dispatch",
    "apps/api/util.py#run",
    "apps/api/util.py#Runner.start",
    "apps/other/x.py#Runner.start",
    "apps/api/util.py#helper_function",
    "apps/other/x.py#duplicate_name",
    "apps/api/util.py#duplicate_name",
    "apps/api/main.py#Router.dispatch@40",
]


def _code_tree(line: str) -> dict[str, bytes | None]:
    return {
        "docs/d.md": f"# D\n{line}\n".encode(),
        "docs/local.md": b"x\n",
        "apps/api/main.py": b"",
        "apps/api/util.py": b"",
        "apps/other/x.py": b"",
        "scripts/deploy_service.sh": b"",
        "scripts/README.md": b"",
        "pkg/config.py": b"",
    }


@pytest.mark.parametrize("code, expected", [
    ("`apps/api/main.py`", ("names_file", "apps/api/main.py", "code-path", 0.95)),
    ("`apps/api/main.py:12`", ("names_file", "apps/api/main.py", "code-path", 0.95)),
    ("`apps/api/main.py:12-20`", ("names_file", "apps/api/main.py", "code-path", 0.95)),
    ("`./apps/api/main.py`", ("names_file", "apps/api/main.py", "code-path", 0.95)),
    ("`apps/api/`", ("names_file", "apps/api", "code-path", 0.8)),
    ("`apps/api`", ("names_file", "apps/api", "code-path", 0.8)),
    ("`local.md`", ("names_file", "docs/local.md", "code-basename", 0.5)),
    ("`../apps/api/util.py`", ("names_file", "apps/api/util.py", "code-relative", 0.85)),
    ("`apps/api/main.py::serve`", ("names_symbol", "apps/api/main.py#serve", "code-symbol-id",
                                   0.95)),
    ("`apps/api/util.py::missing`", ("names_file", "apps/api/util.py", "code-path", 0.95)),
    ("`Router.dispatch`", None),  # two symbols share the qualname (the @40 duplicate)
    ("`util.helper_function`", ("names_symbol", "apps/api/util.py#helper_function",
                                "code-qualname", 0.75)),
    ("`helper_function`", ("names_symbol", "apps/api/util.py#helper_function", "code-name",
                           0.5)),
    ("`helper_function()`", ("names_symbol", "apps/api/util.py#helper_function", "code-name",
                             0.5)),
    ("`run`", None),  # a bare name under 6 characters
    ("`deploy_service.sh`", ("names_file", "scripts/deploy_service.sh", "code-basename", 0.5)),
    ("`config.py`", None),  # a generic basename
    ("`README.md`", None),  # a generic basename
    ("`api.main`", None),  # a dotted module is not resolved as a file in a doc
    ("`agent_worker.graphmcp`", None),
])
def test_inline_code_edges(md, code, expected):
    result = _run(md, _code_tree(f"Read {code} first."), symbols=SYMBOLS)
    got = [(e["kind"], e["to"], e["evidence"], e["confidence"]) for e in result["edges"]]
    assert got == ([expected] if expected else [])
    if got:
        assert result["edges"][0]["from"] == "docs/d.md#d"
        assert result["edges"][0]["line"] == 2


def test_an_ambiguous_symbol_makes_no_edge_and_is_counted(md):
    line = "`Runner.start` `duplicate_name` `duplicate_name` " + " ".join(
        f"`amb_name_{i:02d}`" for i in range(25))
    symbols = list(SYMBOLS)
    for i in range(25):
        symbols += [f"apps/api/util.py#amb_name_{i:02d}", f"apps/other/x.py#amb_name_{i:02d}"]
    result = _run(md, _code_tree(line), symbols=symbols)
    assert result["edges"] == []
    row = _by_id(result)["docs/d.md#d"]
    assert row["counts"]["ambiguous"] == 28
    assert len(row["ambiguous"]) == 20
    assert row["ambiguous"][:3] == ["Runner.start", "duplicate_name", "amb_name_00"]


def test_bare_paths_in_prose_need_a_slash_and_must_exist(md):
    line = ("apps/api/main.py and apps/api/ and apps/none.py and main.py and "
            "https://example.com/apps/api/main.py")
    result = _run(md, _code_tree(line))
    got = sorted((e["to"], e["evidence"], e["confidence"]) for e in result["edges"])
    assert got == [("apps/api", "bare-path", 0.8), ("apps/api/main.py", "bare-path", 0.8)]


# --- edges: suffixes and tails (the first recall measurement's misses) ----------------

#: Shaped like this repository: the measured mentions name these files by a
#: suffix, never by the full path.
WORKER = "apps/agent-worker/agent_worker"
SUFFIX_FILES = (
    f"{WORKER}/cf_access.py", f"{WORKER}/livegate/qatarget.py", f"{WORKER}/livegate/tabs.py",
    f"{WORKER}/mergeslot.py", f"{WORKER}/secretrelease.py", f"{WORKER}/accountpool.py",
    "apps/swarm-api/swarm_api/publishtopr.py",
    # Near misses a suffix must not reach: another qatarget*, a test of cf_access.
    "apps/swarm-api/swarm_api/qatargets.py", "tests/unit/worker/test_cf_access_gate.py",
)
SUFFIX_SYMBOLS = [
    f"{WORKER}/mergeslot.py#MergeSlots.wake",
    f"{WORKER}/mergeslot.py#FirestoreMergeSlots.wake",
    f"{WORKER}/mergeslot.py#RemoteMergeSlots.wake",
    f"{WORKER}/secretrelease.py#GATE_SLOTS",
    f"{WORKER}/accountpool.py#AccountPoolMixin._lease_account",
    f"{WORKER}/accountpool.py#AccountPoolMixin._reject_account",
    f"{WORKER}/livegate/tabs.py#Tabs.Pool.claim",
    f"{WORKER}/livegate/qatarget.py#QaTarget.Pool.claim",
    f"{WORKER}/livegate/qatarget.py#QaTarget.Origins.MAX_ORIGINS",
]


def _suffix_tree(line: str, *extra: str) -> dict[str, bytes | None]:
    files: dict[str, bytes | None] = {"docs/d.md": f"# D\n{line}\n".encode()}
    files.update({path: b"" for path in SUFFIX_FILES + extra})
    return files


def _got(result: dict[str, Any]) -> list[tuple[str, str, str, float]]:
    return sorted((e["kind"], e["to"], e["evidence"], e["confidence"]) for e in result["edges"])


@pytest.mark.parametrize("code, expected", [
    ("`agent_worker/cf_access.py`",
     [("names_file", f"{WORKER}/cf_access.py", "code-path-suffix", 0.75)]),
    ("`livegate/qatarget.py`",
     [("names_file", f"{WORKER}/livegate/qatarget.py", "code-path-suffix", 0.75)]),
    ("`swarm_api/publishtopr.py`",
     [("names_file", "apps/swarm-api/swarm_api/publishtopr.py", "code-path-suffix", 0.75)]),
    ("`livegate/tabs.py`",
     [("names_file", f"{WORKER}/livegate/tabs.py", "code-path-suffix", 0.75)]),
    ("`livegate/tabs.py:40`",
     [("names_file", f"{WORKER}/livegate/tabs.py", "code-path-suffix", 0.75)]),
    # A suffix path with a symbol: the file by its suffix, the symbol by its own kind.
    ("`agent_worker/accountpool.py::AccountPoolMixin._lease_account`",
     [("names_file", f"{WORKER}/accountpool.py", "code-path-suffix", 0.75),
      ("names_symbol", f"{WORKER}/accountpool.py#AccountPoolMixin._lease_account",
       "code-path-symbol", 0.75)]),
    # The tail of a qualname inside the named file.
    ("`agent_worker/accountpool.py::_lease_account`",
     [("names_file", f"{WORKER}/accountpool.py", "code-path-suffix", 0.75),
      ("names_symbol", f"{WORKER}/accountpool.py#AccountPoolMixin._lease_account",
       "code-path-symbol", 0.75)]),
    # A unique basename as the path, then the member: no basename file edge is
    # added (code-basename reaches no further than before), only the symbol.
    ("`accountpool.py::AccountPoolMixin._reject_account`",
     [("names_symbol", f"{WORKER}/accountpool.py#AccountPoolMixin._reject_account",
       "code-path-symbol", 0.75)]),
    # The full path keeps its code-path edge; the member is added beside it.
    (f"`{WORKER}/mergeslot.py::FirestoreMergeSlots.wake`",
     [("names_symbol", f"{WORKER}/mergeslot.py#FirestoreMergeSlots.wake", "code-symbol-id",
       0.95)]),
    (f"`{WORKER}/livegate/tabs.py::Pool.claim`",
     [("names_file", f"{WORKER}/livegate/tabs.py", "code-path", 0.95),
      ("names_symbol", f"{WORKER}/livegate/tabs.py#Tabs.Pool.claim", "code-path-symbol",
       0.75)]),
    # Module-qualified names from a package in the repository: an exact
    # qualified key already, so the existing rung answers, unchanged.
    ("`mergeslot.FirestoreMergeSlots.wake`",
     [("names_symbol", f"{WORKER}/mergeslot.py#FirestoreMergeSlots.wake", "code-qualname",
       0.75)]),
    ("`secretrelease.GATE_SLOTS`",
     [("names_symbol", f"{WORKER}/secretrelease.py#GATE_SLOTS", "code-qualname", 0.75)]),
    # A tail of a qualname that no qualified key equals, a constant included.
    ("`Origins.MAX_ORIGINS`",
     [("names_symbol", f"{WORKER}/livegate/qatarget.py#QaTarget.Origins.MAX_ORIGINS",
       "code-qualname-tail", 0.6)]),
    ("`Tabs.Pool.claim`",
     [("names_symbol", f"{WORKER}/livegate/tabs.py#Tabs.Pool.claim", "code-qualname", 0.75)]),
    # Still nothing: a suffix of a different name, a directory suffix, a climb out.
    ("`swarm_api/qatarget.py`", []),
    ("`livegate/`", []),
    ("`../livegate/tabs.py`", []),
    ("`agent_worker/nothing.py`", []),
])
def test_suffix_paths_member_names_and_qualname_tails(md, code, expected):
    result = _run(md, _suffix_tree(f"Read {code} first."), symbols=SUFFIX_SYMBOLS)
    assert _got(result) == sorted(expected)
    assert all(e["from"] == "docs/d.md#d" and e["line"] == 2 for e in result["edges"])
    assert _by_id(result)["docs/d.md#d"]["counts"]["ambiguous"] == 0


def test_a_constant_the_symbol_table_lacks_makes_no_edge(md):
    # This repository's graph indexes no Python module constant, so
    # `secretrelease.GATE_SLOTS` names nothing the layer can point at.
    symbols = [s for s in SUFFIX_SYMBOLS if not s.endswith("#GATE_SLOTS")]
    result = _run(md, _suffix_tree("Read `secretrelease.GATE_SLOTS` first."), symbols=symbols)
    assert result["edges"] == []
    assert _by_id(result)["docs/d.md#d"]["counts"]["ambiguous"] == 0


def test_an_ambiguous_suffix_or_tail_makes_no_edge_and_is_counted(md):
    line = ("`livegate/tabs.py` `livegate/tabs.py::Tabs.Pool.claim` `Pool.claim` `wake` "
            f"`{WORKER}/mergeslot.py::wake`")
    files = _suffix_tree(line, "apps/swarm-mcp/swarm_mcp/livegate/tabs.py")
    result = _run(md, files, symbols=SUFFIX_SYMBOLS)
    # Only the full path's own code-path edge: every new shape here has two answers.
    assert _got(result) == [("names_file", f"{WORKER}/mergeslot.py", "code-path", 0.95)]
    row = _by_id(result)["docs/d.md#d"]
    assert row["counts"]["ambiguous"] == 4  # `wake` is under 6 characters: no name at all
    assert row["ambiguous"] == ["livegate/tabs.py", "livegate/tabs.py::Tabs.Pool.claim",
                                "Pool.claim", f"{WORKER}/mergeslot.py::wake"]


def test_an_exact_path_keeps_its_exact_kind(md):
    result = _run(md, _suffix_tree(f"Read `{WORKER}/livegate/qatarget.py` and "
                                   f"`{WORKER}/cf_access.py:12` first."),
                  symbols=SUFFIX_SYMBOLS)
    assert _got(result) == [
        ("names_file", f"{WORKER}/cf_access.py", "code-path", 0.95),
        ("names_file", f"{WORKER}/livegate/qatarget.py", "code-path", 0.95)]


def test_prose_is_not_widened_to_suffixes(md):
    result = _run(md, _suffix_tree("See livegate/qatarget.py and agent_worker/cf_access.py."),
                  symbols=SUFFIX_SYMBOLS)
    assert result["edges"] == []


def test_fenced_code_still_makes_no_edge_with_the_new_rungs(md):
    mentions = ["`agent_worker/cf_access.py`", "`livegate/qatarget.py`",
                "`swarm_api/publishtopr.py`", "`livegate/tabs.py`",
                "`mergeslot.FirestoreMergeSlots.wake`", "`secretrelease.GATE_SLOTS`",
                "`agent_worker/accountpool.py::AccountPoolMixin._lease_account`",
                "`Origins.MAX_ORIGINS`", "livegate/qatarget.py"]
    body = "\n".join(mentions)
    for fence in ("```", "~~~~"):
        text = f"# D\n{fence}\n{body}\n{fence}\n"
        result = _run(md, _suffix_tree("x") | {"docs/d.md": text.encode()},
                      symbols=SUFFIX_SYMBOLS)
        assert result["edges"] == []
        assert _by_id(result)["docs/d.md#d"]["counts"]["ambiguous"] == 0


def test_the_suffix_lookup_needs_two_whole_segments(md):
    index = md.PathIndex(["a/b/c.py", "x/b/c.py", "a/qb/d.py", "e/f.py"])
    assert index.suffix("b/c.py") == ["a/b/c.py", "x/b/c.py"]
    assert index.suffix("a/b/c.py") == []  # the whole path is resolve's, not a suffix
    assert index.suffix("b/d.py") == []  # `qb` is not `b`: a whole segment only
    assert index.suffix("qb/d.py") == ["a/qb/d.py"]
    assert index.suffix("c.py") == [] and index.suffix("e/f.py") == []
    assert index.suffix("./b/../c.py") == [] and index.suffix("b//c.py") == []


def test_tables_are_prose_for_edges(md):
    line = "| `apps/api/main.py` | [util](../apps/api/util.py) |\n|---|---|\n| apps/other/x.py | x |"
    result = _run(md, _code_tree(line))
    got = sorted((e["to"], e["evidence"]) for e in result["edges"])
    assert got == [("apps/api/main.py", "code-path"), ("apps/api/util.py", "link"),
                   ("apps/other/x.py", "bare-path")]


# --- edges: code that names a doc --------------------------------------------------------

def test_code_lines_that_name_docs_and_sections(md):
    files: dict[str, bytes | None] = {
        "docs/design/plan.md": b"# Plan\n## 4.2 Parking\n## Rolling back\n## 4.2 Again\n",
        "docs/ci.md": b"# CI\n## 1.1 Jobs\n",
        "apps/w/park.py": (
            "# docs/design/plan.md says so\n"           # 1 doc
            "# docs/ci.md §1.1 jobs\n"              # 2 section by number
            "URL = 'docs/design/plan.md#rolling-back'\n"  # 3 section by anchor
            "# docs/design/plan.md §4.2 is ambiguous here\n"  # 4 number twice: doc only
            "# docs/ci.md §9.9 does not exist\n"    # 5 unresolved number: doc only
            "# docs/missing.md and README.md and ../../../docs/ci.md\n"  # 6 nothing
        ).encode(),
        "apps/w/README.md": b"see ../../docs/ci.md\n",  # Markdown is not a source file
        "bin/blob.bin": b"\x00docs/ci.md\x00",
        "big.py": b"# docs/ci.md\n" + b"#" * (1024 * 1024),
        "vendor/x.py": b"# docs/ci.md\n",
    }
    result = _run(md, files)
    code = [e for e in result["edges"] if e["evidence"].startswith("code-text")]
    got = sorted((e["from"], e["line"], e["kind"], e["to"], e["evidence"], e["confidence"])
                 for e in code)
    assert got == [
        ("apps/w/park.py", 1, "names_doc", "docs/design/plan.md", "code-text", 0.9),
        ("apps/w/park.py", 2, "names_section", "docs/ci.md#ci/11-jobs", "code-text-section", 0.8),
        ("apps/w/park.py", 3, "names_section", "docs/design/plan.md#plan/rolling-back",
         "code-text-section", 0.8),
        ("apps/w/park.py", 4, "names_doc", "docs/design/plan.md", "code-text", 0.9),
        ("apps/w/park.py", 5, "names_doc", "docs/ci.md", "code-text", 0.9),
    ]


def test_a_relative_doc_path_in_code_resolves_inside_the_tree_only(md):
    files: dict[str, bytes | None] = {
        "docs/ci.md": b"# CI\n",
        "apps/ui/src/x.ts": b"const d = '../../../docs/ci.md'\nconst e = '../../../../ci.md'\n",
    }
    result = _run(md, files)
    assert [(e["from"], e["line"], e["to"]) for e in result["edges"]] == [
        ("apps/ui/src/x.ts", 1, "docs/ci.md")]


# --- changelogs -----------------------------------------------------------------------

@pytest.mark.parametrize("name", ["CHANGELOG.md", "docs/changelog.md", "pkg/CHANGES.md",
                                  "RELEASE-NOTES.md", "NEWS.md", "HISTORY.md",
                                  "docs/release-notes/v1.md", "CHANGELOG-1.x.md"])
def test_a_changelog_keeps_its_sections_and_drops_its_edges(md, name):
    text = "# 1.0\n## Fixed\n- [api](apps/api/main.py) `apps/api/main.py` `helper_function`\n"
    files: dict[str, bytes | None] = {name: text.encode(), "apps/api/main.py": b"",
                                      "apps/w.py": f"# {name}\n".encode()}
    result = _run(md, files, symbols=SYMBOLS)
    assert [r["heading"] for r in _sections(result, name)] == [["1.0"], ["1.0", "Fixed"]]
    assert all(r["counts"]["edges"] == 0 for r in _sections(result, name))
    # Code that names the changelog still points at it.
    assert [(e["from"], e["to"]) for e in result["edges"]] == [("apps/w.py", name)]


def test_a_doc_merely_mentioning_history_is_not_a_changelog(md):
    files: dict[str, bytes | None] = {"docs/history-layer.md": b"# H\n`apps/api/main.py`\n",
                                      "apps/api/main.py": b""}
    assert len(_run(md, files)["edges"]) == 1


# --- malformed input ------------------------------------------------------------------

def test_non_utf8_bytes_yield_rows_not_an_exception(md):
    data = b"# Caf\xe9\n\xff\xfe broken \x80 bytes `apps/api/main.py`\n## Ok\n"
    result = _run(md, {"bad.md": data, "apps/api/main.py": b""})
    rows = _sections(result, "bad.md")
    assert [r["heading"] for r in rows] == [["Caf�"], ["Caf�", "Ok"]]
    assert len(_edges(result, to="apps/api/main.py")) == 1


@pytest.mark.parametrize("data", [
    b"", b"\n\n\n", b"\x00\x01\x02", b"#" * 10_000, b"`" * 10_000, b"[" * 5_000 + b"](" * 5_000,
    b"<!--" * 1000, b"---\n" * 1000, b"\r\r\r", b"\xef\xbb\xbf# Bom\n", b"# a\n" * 1000 + b"\xff",
])
def test_malformed_files_never_raise(md, data):
    result = _run(md, {"m.md": data, "docs/x.md": b"x\n"})
    assert isinstance(result["sections"], list)


FRAGMENTS = ["#", "# ", "## ", "\n", "\r\n", "`", "``", "```", "~~~", "<!--", "-->", "[", "]",
             "(", ")", "![", "]:", "|", "---", "===", " ", "    ", "a/b.md", "../", "x.md#a",
             "\u00a71.2", "> ", "- ", "1. ", "\x00", "::", "http://", "<", ">", "title: ",
             "word_fn", ".", "docs/x.md"]


def test_random_documents_never_raise(md):
    import random

    rng = random.Random(20261207)
    for _ in range(300):
        text = "".join(rng.choice(FRAGMENTS) for _ in range(rng.randint(0, 120)))
        data = text.encode() + bytes([rng.randint(0x80, 0xff)])
        files = {"docs/a.md": data, "docs/x.md": b"# A\n## 1.2 B\n", "a/b.md": data[::-1],
                 "src/c.py": data}
        result = _run(md, files, symbols=["src/c.py#word_fn"])
        assert len({s["id"] for s in result["sections"]}) == len(result["sections"])


def test_many_equal_headings_get_unique_ids_and_anchors(md):
    result = _run(md, {"h.md": b"# h\n" * 20_000 + b"## h\n" * 3})
    rows = result["sections"]
    assert len({r["id"] for r in rows}) == len({r["anchor"] for r in rows}) == 20_003
    assert rows[1]["id"] == "h.md#h-2" and rows[1]["anchor"] == "h-1"
    assert rows[-1]["id"] == "h.md#h-20000/h-3" and rows[-1]["anchor"] == "h-20002"


def test_the_module_loads_by_path_without_being_registered():
    spec = importlib.util.spec_from_file_location("markdown_unregistered", MARKDOWN)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.extract({"a.md": b"# A\n"}, withhold=_never)["sections"][0]["id"] == "a.md#a"


def test_bom_does_not_hide_the_first_heading(md):
    rows = _sections(_run(md, {"b.md": b"\xef\xbb\xbf# Bom\ntext\n"}), "b.md")
    assert [r["id"] for r in rows] == ["b.md#bom"]


def test_crlf_gives_the_same_rows_as_lf_except_the_digest(md):
    text = "---\ntitle: T\n---\nPre.\n# A\nSee `apps/api/main.py`.\n\nB\n===\n```\n# no\n```\n"
    lf = _run(md, {"c.md": text.encode(), "apps/api/main.py": b""})
    crlf = _run(md, {"c.md": text.replace("\n", "\r\n").encode(), "apps/api/main.py": b""})
    def strip(row: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in row.items() if k != "digest"}

    assert [strip(r) for r in lf["sections"]] == [strip(r) for r in crlf["sections"]]
    assert lf["edges"] == crlf["edges"]
    assert [r["heading"] for r in lf["sections"]] == [["T"], ["A"], ["B"]]
    raw = text.replace("\n", "\r\n").encode().split(b"\r\n")
    a_lines = b"".join(line + b"\r\n" for line in raw[4:7])
    assert _by_id(crlf)["c.md#a"]["digest"] == hashlib.sha256(a_lines).hexdigest()


# --- determinism and shape --------------------------------------------------------------

def test_the_same_input_gives_identical_rows_in_identical_order(md):
    files = dict(TREE)
    files.update(_code_tree("`apps/api/main.py` `helper_function` `Runner.start`"))
    files["apps/w.py"] = b"# docs/guide.md\n"
    first = _run(md, files, symbols=SYMBOLS)
    second = _run(md, dict(reversed(list(files.items()))), symbols=list(reversed(SYMBOLS)))
    assert first == second
    assert [(s["path"], s["lines"][0]) for s in first["sections"]] == sorted(
        (s["path"], s["lines"][0]) for s in first["sections"])
    keys = [(e["to"], e["from"], e["line"], e["kind"], e["evidence"]) for e in first["edges"]]
    assert keys == sorted(keys)
    assert set(first) == {"sections", "edges", "terms", "names", "truncated", "dropped"}
    for edge in first["edges"]:
        assert set(edge) == {"kind", "from", "to", "line", "evidence", "confidence"}


def test_the_module_is_pure(md):
    source = MARKDOWN.read_text()
    for banned in ("import subprocess", "import socket", "import random", "import time",
                   "datetime", "urllib.request", "open(", "os.environ", "import os"):
        assert banned not in source, banned


def test_the_generic_basenames_are_the_guard_scripts(md):
    script = CHANGED_GUARDS.read_text()
    match = re.search(r'^GENERIC_BASENAMES="([^"]*)"', script, re.MULTILINE)
    assert match is not None
    assert md.DOC_GENERIC_BASENAMES == frozenset(match.group(1).split())


# --- the shared resolver --------------------------------------------------------------

def test_the_history_miner_resolves_through_the_shared_resolver(md):
    hist = _load("repo_index_history", HISTORY)
    assert hist.PathIndex is md.PathIndex
    tree = hist.Tree(Path("/nonexistent"), [{"path": p} for p in (
        "apps/swarm-api/swarm_api/refusals.py", "docs/a.md", "docs/b/c.md", "pkg/setup.py")])
    assert isinstance(tree, md.PathIndex)
    assert tree.resolve("apps/swarm-api/swarm_api/refusals.py:12", "x") == (
        "apps/swarm-api/swarm_api/refusals.py", "file", "file")
    assert tree.resolve("b/c.md", "docs/a.md") == ("docs/b/c.md", "file", "file")
    assert tree.resolve("docs/b/", "x") == ("docs/b", "dir", "dir")
    assert tree.resolve("swarm_api.refusals.SWITCHES", "x") == (
        "apps/swarm-api/swarm_api/refusals.py", "file", "module")
    assert tree.resolve("refusals.py", "x") == (
        "apps/swarm-api/swarm_api/refusals.py", "file", "basename")
    assert tree.resolve("setup.py", "x") is None
    assert tree.resolve("https://x/docs/a.md", "x") is None
    index = md.PathIndex(["apps/swarm-api/swarm_api/refusals.py", "docs/a.md", "docs/b/c.md"])
    assert index.resolve("b/c.md", "docs/a.md", modules=False) == (
        "docs/b/c.md", "file", "relative")
    assert index.resolve("swarm_api.refusals", "x", modules=False) is None


# --- body terms (added 2026-12-08, after the document layer's third measurement) ---

#: Filler sections, so a term of one section is rare across the build.
_FILLER = "".join(f"## Filler {n}\n\nOrdinary prose number {n} about nothing much.\n\n"
                  for n in range(12))


def _terms(result: dict[str, Any]) -> dict[str, list[str]]:
    return {row["id"]: row["terms"] for row in result["terms"]}


def test_body_terms_come_from_the_sections_own_body_and_keep_identifiers_whole(md):
    doc = ("# Tools\n\n## Resolving kubectl\n\n"
           "Every script calls `kubectl_bin` from scripts/lib/common.sh, and "
           "swarm_redaction.rules masks the rest.\n\n"
           "## Fenced\n\nPlainword.\n\n```bash\nrun echo apply_manifest\n```\n\n"
           "### Child\n\nThe child talks about tapioca.\n\n" + _FILLER)
    terms = _terms(_run(md, {"docs/tools.md": doc.encode()}))
    parent = terms["docs/tools.md#tools/resolving-kubectl"]
    for term in ("kubectl_bin", "kubectl", "bin", "scripts/lib/common.sh", "common",
                 "swarm_redaction.rules", "redaction"):
        assert term in parent, (term, parent)
    # A fence's plain words do not count; only its identifiers do, whole and split.
    fenced = terms["docs/tools.md#tools/fenced"]
    assert {"apply_manifest", "apply", "manifest", "plainword"} <= set(fenced), fenced
    assert "echo" not in fenced and "run" not in fenced
    # A sub-section's words are its own, not its parent's.
    assert "tapioca" not in parent
    assert "tapioca" in terms["docs/tools.md#tools/fenced/child"]
    # The heading's own words are not body.
    assert "resolving" not in parent


def test_body_terms_are_deterministic_ranked_and_capped(md):
    words = " ".join(f"word{chr(97 + a)}{chr(97 + b)}" for a in range(26) for b in range(26))
    doc = f"# Big\n\n## Many\n\n{words}\n\nwordaa wordaa wordab.\n\n" + _FILLER
    files = {"docs/big.md": doc.encode(), "docs/other.md": (
        "# Other\n\n## Shares\n\nwordab and wordac again.\n").encode()}
    first, second = _run(md, files), _run(md, dict(reversed(list(files.items()))))
    assert first["terms"] == second["terms"]
    many = _terms(first)["docs/big.md#big/many"]
    assert len(many) <= md.MAX_BODY_TERMS
    assert sum(len(t.encode()) + 1 for t in many) <= md.MAX_BODY_TERM_BYTES
    # Said twice here and nowhere else: first; twice here and once elsewhere:
    # second; once here and once elsewhere: under every term only here. Ties
    # go by the term.
    assert many[:2] == ["wordaa", "wordab"], many
    assert many[2:] == sorted(many[2:]) and "wordac" not in many
    # Every row is one section's, in the sections' order.
    ids = [row["id"] for row in first["sections"]]
    assert [row["id"] for row in first["terms"]] == [i for i in ids if i in _terms(first)]


def _secrets_now() -> dict[str, str]:
    """Credential-shaped values built at runtime, never one literal."""
    import base64
    import secrets as random_secrets
    hexes = random_secrets.token_hex(20)
    standard = base64.b64encode(random_secrets.token_bytes(30)).decode()
    pem = base64.b64encode(random_secrets.token_bytes(144)).decode()
    return {
        "hex": hexes,
        "base64": random_secrets.token_urlsafe(24) + "Q9",
        # Standard base64 with `+`, `/` and `=` inside, each piece under 20.
        "standard": standard[:12] + "+" + standard[12:24] + "/" + standard[24:36] + "=" + "==",
        "pem1": pem[:64], "pem2": pem[64:128], "pem3": pem[128:],
        "bearer": "tk" + random_secrets.token_hex(4),
        "github": "gh" + "p_" + random_secrets.token_hex(12),
        "aws": "AK" + "IA" + random_secrets.token_hex(8).upper(),
        "google": "AI" + "za" + random_secrets.token_hex(12),
        "assigned": "hunter" + random_secrets.token_hex(2),
    }


@pytest.mark.parametrize("withhold", ["none", "never"])
def test_a_credential_shaped_token_in_a_body_is_never_stored(md, withhold):
    shaped = _secrets_now()
    marker = "PRIVATE " + "KEY-----"
    begin, end = "-----BEGIN " + marker, "-----END " + marker
    doc = ("# Keys\n\n## Rotation\n\n"
           f"The old value {shaped['hex']} and {shaped['base64']} went.\n"
           f"A pasted `{shaped['github']}` and {shaped['aws']} and {shaped['google']}.\n"
           f"password = {shaped['assigned']} is wrong.\n"
           f"A standard value {shaped['standard']} went too.\n"
           f"Authorization: Bearer {shaped['bearer']}\n\n"
           f"```\nexport API_TOKEN={shaped['hex']}\n```\n\n"
           f"{begin}\n{shaped['pem1']}\n{shaped['pem2']}\n{shaped['pem3']}\n{end}\n\n"
           f"```\n{begin}\n{shaped['pem2']}\n{shaped['pem1']}\n{end}\n```\n\n"
           "Rotation happens weekly.\n\n"
           + _FILLER)
    result = md.extract({"docs/keys.md": doc.encode()},
                        withhold=None if withhold == "none" else _never)
    stored = [t for row in result["terms"] for t in row["terms"]]
    for name, value in shaped.items():
        pieces = {value[i:i + 6].lower() for i in range(len(value) - 5)}
        assert not [t for t in stored if any(p in t for p in pieces)], name
    assert "rotation" in stored or "weekly" in stored, stored


def test_a_line_the_credential_check_flags_gives_no_term(md):
    doc = "# Notes\n\n## Odd\n\nplainword here.\nflaggedword: here.\n\n" + _FILLER
    result = md.extract({"docs/notes.md": doc.encode()},
                        withhold=lambda text: "flaggedword" in text)
    terms = _terms(result)["docs/notes.md#notes/odd"]
    assert "plainword" in terms and "flaggedword" not in terms


def test_the_secret_prefixes_mirror_the_shared_redaction_rules(md):
    """Every single-token provider rule of swarm_redaction.rules.RULES is in
    BODY_SECRET_PREFIXES and no other: the rules the extractor's image does not
    install, held equal here. Each shape is flagged by both."""
    rules = pytest.importorskip("swarm_redaction.rules")
    line_rules = {"private_key_block", "http_authorization", "http_authorization_scheme",
                  "key_value_assignment"}
    names = {rule.name for rule in rules.RULES} - line_rules
    assert names == {name for name, _prefix in md.BODY_SECRET_PREFIXES}
    import secrets as random_secrets
    tail = random_secrets.token_hex(12)
    samples = {"openai_key": "sk-" + "proj-" + tail, "google_oauth_access_token": "ya29." + tail,
               "jwt": "ey" + "J" + tail + tail, "google_api_key": "AI" + "za" + tail,
               "github_token": "gh" + "p_" + tail, "github_pat": "github" + "_pat_" + tail,
               "slack_token": "xo" + "xb-" + tail, "aws_access_key_id": "AK" + "IA" + tail.upper()}
    assert set(samples) == names
    for name, sample in samples.items():
        assert rules.redact(f"value {sample}").count > 0, name
        assert md._secret_shaped(sample), name


# --- names that are not symbols (added 2026-12-27, "Cause B") ------------------------

def _named(result: dict[str, Any]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for row in result["names"]:
        assert set(row) == {"name", "section"}
        found.setdefault(row["name"], []).append(row["section"])
    return found


def test_a_name_that_is_no_symbol_is_indexed_with_its_sections(md):
    doc = ("# Slots\n\n## Gate\n\nThe gate holds `GATE_SLOTS` and `GATE_SLOTS` again.\n\n"
           "## Proposal\n\nExport `transactional_snapshot()`, as `pkg.core.known_symbol` is; "
           "see `pkg/core.py::MAX_ORIGINS`.\n\n"
           "## Heading `GATE_SLOTS`\n\nText.\n\n"
           "## Not names\n\n`GATE_SLOTS = 3`, `short`, `a b`, `pkg/core.py`, plain OTHER_SLOTS.\n\n"
           "```\nFENCED_SLOTS\n```\n")
    files = {"docs/slots.md": doc.encode(), "pkg/core.py": b"def known_symbol():\n    pass\n"}
    result = _run(md, files, symbols=["pkg/core.py#known_symbol"])
    assert _named(result) == {
        "GATE_SLOTS": ["docs/slots.md#slots/gate", "docs/slots.md#slots/heading-gate_slots"],
        "transactional_snapshot": ["docs/slots.md#slots/proposal"],
        "MAX_ORIGINS": ["docs/slots.md#slots/proposal"]}
    # No node and no edge comes of one.
    assert not [e for e in result["edges"] if "SLOTS" in e["to"] or "ORIGINS" in e["to"]]


def test_a_name_that_is_a_symbol_is_not_in_the_names_index(md):
    doc = (b"# S\n\n`known_symbol`, `Outer.Inner.run`, `Inner.run`, `twice_named` and "
           b"`docs/gone.md::known_symbol`.\n")
    symbols = ["a.py#known_symbol", "a.py#Outer.Inner.run", "a.py#twice_named",
               "b.py#twice_named"]
    files = {"docs/s.md": doc, "a.py": b"", "b.py": b""}
    assert _run(md, files, symbols=symbols)["names"] == []
    # The same doc with no symbol indexed: every one of them is a text name.
    assert set(_named(_run(md, files))) == {"known_symbol", "Outer.Inner.run", "Inner.run",
                                            "twice_named"}


def test_a_changelog_gives_no_names(md):
    assert _run(md, {"CHANGELOG.md": b"# 1\n\n`GATE_SLOTS` went.\n"})["names"] == []


@pytest.mark.parametrize("withhold", ["none", "never"])
def test_a_credential_in_a_code_span_is_never_in_the_names_index(md, withhold):
    import secrets as random_secrets
    shaped = _secrets_now()
    # A letter first, so each is shaped like an identifier and only the
    # credential rules can refuse it.
    hexes = "a" + random_secrets.token_hex(20)
    base64_like = "Q" + random_secrets.token_hex(3) + "xyz" * 5 + "9Zk"
    pem_name = "Pem" + "".join(random_secrets.choice("ghijkmnp") for _ in range(12))
    marker = "PRIVATE " + "KEY-----"
    begin, end = "-----BEGIN " + marker, "-----END " + marker
    doc = ("# Keys\n\n## Rotation\n\n"
           f"`{hexes}` and `{base64_like}`; `{shaped['github']}`, `{shaped['aws']}`, "
           f"`{shaped['google']}`.\n"
           f"password = `{shaped['assigned']}` is wrong.\n"
           f"`password`: `{shaped['assigned']}` too.\n"
           f"- **Password**: `{shaped['assigned']}`\n"
           f"*password* = `{shaped['assigned']}`\n"
           f"Authorization: Bearer `{shaped['bearer']}`\n\n"
           f"{begin}\n`{pem_name}`\n{end}\n\n"
           f"`{begin} {pem_name} {end}`\n\nThen `GATE_SLOTS`.\n")
    result = md.extract({"docs/keys.md": doc.encode()},
                        withhold=None if withhold == "none" else _never)
    assert set(_named(result)) == {"GATE_SLOTS", "password"}


def _word() -> str:
    """A fresh value no shape check knows: short, letters only."""
    import secrets as random_secrets
    return "zq" + "".join(random_secrets.choice("ghjkmnpq") for _ in range(8))


@pytest.mark.parametrize("withhold", ["none", "never"])
@pytest.mark.parametrize("heading", ["## Middle", "Middle\n------"])
def test_a_heading_inside_a_key_block_does_not_end_the_block(md, withhold, heading):
    """The block is the document's: the section a heading opens inside it starts
    in the block, so nothing before the END line is stored, nor on it."""
    before, inside, prose, after = _word(), _word(), _word(), "GATE_SLOTS"
    marker = "PRIVATE " + "KEY-----"
    begin, end = "-----BEGIN " + marker, "-----END " + marker
    doc = (f"# Keys\n\n`{before}`\n\n{begin}\nabc\n\n{heading}\n\n`{inside}` {prose}\n"
           f"{end}\n\nThen `{after}` and afterword.\n\n" + _FILLER)
    result = md.extract({"docs/keys.md": doc.encode()},
                        withhold=None if withhold == "none" else _never)
    assert set(_named(result)) == {before, after}
    stored = {t for row in result["terms"] for t in row["terms"]}
    assert before in stored and "afterword" in stored, stored
    assert inside not in stored and prose not in stored, stored


def test_the_key_lines_of_a_document(md):
    marker = "PRIVATE " + "KEY-----"
    begin, end = "-----BEGIN " + marker, "-----END " + marker
    assert md._key_lines(["a", begin, "b", end, "c"]) == {2, 3, 4}
    assert md._key_lines([f"{begin} b {end}", "c"]) == {1}
    # A second block opened on the line that ends the first is still open.
    assert md._key_lines([begin, f"{end} {begin}", "b", end, "c"]) == {1, 2, 3, 4}
    # No END: to the end of the document. An END alone opens nothing.
    assert md._key_lines(["a", begin, "b", "# H", "c"]) == {2, 3, 4, 5}
    assert md._key_lines(["a", end, "b"]) == frozenset()


@pytest.mark.parametrize("line", [
    "api key: `{v}` {v}", "API Key = `{v}` {v}", "api_key: `{v}` {v}", "api-key: `{v}` {v}",
    "apikey: `{v}` {v}", "**Bearer** `{v}` {v}", "*bearer* `{v}` {v}", "_Bearer_ `{v}` {v}",
    "__Bearer__ `{v}` {v}", "Bearer `{v}` {v}"])
def test_the_api_key_and_bearer_keywords_as_written(md, line):
    value = _word()
    doc = "# Keys\n\nPlainword `GATE_SLOTS`.\n\n" + line.format(v=value) + "\n\n" + _FILLER
    result = _run(md, {"docs/keys.md": doc.encode()})
    assert set(_named(result)) == {"GATE_SLOTS"}
    stored = {t for row in result["terms"] for t in row["terms"]}
    assert "plainword" in stored and value not in stored, stored


@pytest.mark.parametrize("line", [
    # The keyword and its separator, or the bearer word, inside inline code and
    # the value in the prose after it.
    "`password:` {v}", "`password =` {v}", "`password=` {v}", "Set `the token:` {v} here.",
    "`Bearer ` {v}", "`Authorization: Bearer` {v}", "`bearer` {v}", "``secret:`` {v}",
    # The keyword alone in inline code, the separator outside it.
    "`password`: {v}", "`token` = {v}", "**`Password`**: {v}",
    # The same in a fence, where only an identifier counts.
    "```\n`password`: {v}_tail\n```"])
def test_a_keyword_in_inline_code_hides_the_prose_after_it(md, line):
    value = _word()
    doc = ("# Keys\n\n`GATE_SLOTS`, plainword " + line.replace("```\n", "\n\n```\n")
           .format(v=value) + "\n\n" + _FILLER)
    result = _run(md, {"docs/keys.md": doc.encode()})
    stored = {t for row in result["terms"] for t in row["terms"]}
    assert "plainword" in stored and value not in stored, stored
    assert "GATE_SLOTS" in _named(result)
    assert value not in _named(result)


def test_a_line_the_credential_check_flags_gives_no_name(md):
    doc = b"# N\n\n`plain_name` here.\nflagged: `other_name`.\n"
    result = md.extract({"docs/n.md": doc}, withhold=lambda text: "flagged" in text)
    assert set(_named(result)) == {"plain_name"}


def test_each_cap_of_the_names_index_drops_and_counts(md, monkeypatch):
    sections = "".join(f"## S{n}\n\n`popular_name` and `own_name_{n}`.\n\n" for n in range(4))
    doc = ("# Caps\n\n" + sections + "## Long\n\n`" + "long_name" * 4 + "`\n").encode()
    files = {"docs/caps.md": doc}
    full = _run(md, files)
    assert len(full["names"]) == 9 and full["dropped"] == {}

    monkeypatch.setattr(md, "MAX_NAME_SECTIONS", 3)
    result = _run(md, files)
    # The first in stored order are kept.
    assert _named(result)["popular_name"] == [f"docs/caps.md#caps/s{n}" for n in range(3)]
    assert result["dropped"] == {"markdown:names:sections": 1}
    # Not in `truncated`: the next run may still be built on this base.
    assert result["truncated"] == []

    monkeypatch.setattr(md, "MAX_NAME_CHARS", 20)
    result = _run(md, files)
    assert "long_name" * 4 not in _named(result)
    assert result["dropped"] == {"markdown:names:chars": 1, "markdown:names:sections": 1}

    monkeypatch.setattr(md, "MAX_NAME_ROWS", 5)
    result = _run(md, files)
    # A name that does not fit goes whole: `popular_name` has 3 rows, 1 is free.
    assert set(_named(result)) == {f"own_name_{n}" for n in range(4)}
    assert result["dropped"] == {"markdown:names:chars": 1, "markdown:names:rows": 3,
                                 "markdown:names:sections": 1}


def test_the_names_index_is_the_same_whatever_order_the_tree_is_given_in(md):
    files = {f"docs/{n}.md": b"# T\n\n`shared_name` and `other_name`.\n" for n in "cab"}
    assert _run(md, files)["names"] == _run(md, dict(sorted(files.items())))["names"]
    assert _named(_run(md, files))["shared_name"] == [f"docs/{n}.md#t" for n in "abc"]
