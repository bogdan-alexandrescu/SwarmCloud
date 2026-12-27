"""The lookup-side fixes of the document layer's second measurement
(benchmarks/document-layer/RESULTS.md, "Every question still missed, by
cause"): doc-search's ranking (cause D), docs-for on a class counting its
members (cause C), the hidden-edge count named per evidence kind, and two
overview answers (a credential-shaped community name in `--all`'s command
column; the ambiguous-name answer through the page helper).

The fixture trees are small and committed here, indexed by the real extractor
and written by the real writer (`repo_graph_shards`), read through the real
`Snapshot` behind the real `GraphServer`, as test_graph_lookup_documents.py
builds its own. One test uses hand-made community rows, and says so: the rows
it needs are ones the writer never produces.

`graph_lookup_doc_devset.jsonl` beside this file is the development set the
ranking was judged on (a question an engineer would ask, the section judged to
answer it). Its first version shared nine target sections with the benchmark's
questions, and a later review named a tenth (docs/notifications.md:32); those
rows were replaced, and `BENCHMARK_TARGETS` below keeps the ten (path, heading
line) pairs so that none comes back. The body-terms review (2026-12-08) named
an eleventh among the rows added for body terms (docs/design/failure-review.md:64);
it was replaced too and is kept with them. The list is stored here, never read from
the benchmark, and holds only the targets the overlap reviews named: it guards
against those, not against every benchmark target, so it does not show that no
other overlap remains. The
set's first-three hits on a real index of this repository are reported in the
change, not asserted here (an index of the whole repository is not a unit
test's fixture). It is held well-formed below.
"""

from __future__ import annotations

import json
import re
import secrets
import shlex
import shutil
from pathlib import Path

import graphmcp_fixtures as gf
import pytest
import repo_index_fixtures as fx

from agent_worker.contextpack import retrieve
from agent_worker.graphmcp import lookup, tools
from agent_worker.graphmcp import snapshot as snapshot_module
from agent_worker.graphmcp.snapshot import Snapshot, tokenize

DEVSET = Path(__file__).with_name("graph_lookup_doc_devset.jsonl")
#: Benchmark target sections (path, heading line) the development set once
#: shared, as the overlap reviews named them; no development row may target one.
BENCHMARK_TARGETS = frozenset({
    ("docs/concurrency.md", 113),
    ("docs/quota-management.md", 99),
    ("docs/cost-control.md", 237),
    ("docs/checkpointing.md", 353),
    ("docs/disaster-recovery.md", 81),
    ("docs/git-tokens.md", 359),
    ("docs/clone-bundles.md", 16),
    ("docs/runbooks/quota-throttled-tenant.md", 37),
    ("docs/runbooks/quota-throttled-tenant.md", 139),
    ("docs/notifications.md", 32),
    ("docs/design/failure-review.md", 64),
})

SHOP = "src/shop/cart.py"
#: Four sections of one document that all repeat the question's words, and one
#: section of another document that matches them less: the shape in which one
#: document took every first row.
CROWD = "docs/leases.md"
OTHER = "docs/slots.md"
#: A short heading that repeats one word of the question, against a section
#: whose heading and lead match most of the question.
ECHO = "docs/echo.md"
EXPLAINS = "docs/explains.md"
#: A section whose document's path names the question's topic.
RUNBOOK = "docs/runbooks/token-rotation.md"
PLAIN = "docs/handbook.md"
#: A section whose BODY, past its lead, answers the question, and a section
#: whose heading repeats one of its words (body terms, added 2026-12-08).
BODY = "docs/housekeeping.md"
HEADING = "docs/orphans.md"
#: The question, and a word of it only BODY's body holds.
BODY_QUESTION = ("which", "sweeper", "deletes", "orphaned", "blob")

FILES = {
    **fx.PYTHON_APP,
    SHOP: ("class Cart:\n"
           "    def add(self, item):\n        return item\n\n"
           "    def remove(self, item):\n        return item\n\n"
           "    def total(self):\n        return 0\n\n\n"
           "def checkout_basket(cart):\n    return cart.total()\n"),
    "docs/cart.md": ("# Cart\n\n## Changing the basket\n\n"
                     "Use `src/shop/cart.py::Cart.add` and `src/shop/cart.py::Cart.remove`.\n\n"
                     "## Totals\n\nThe sum comes from `Cart.total`.\n\n"
                     "## Paying\n\nPaying calls `src/shop/cart.py::checkout_basket`.\n"),
    CROWD: ("# Lease renewal\n\n"
            + "".join(f"## Lease renewal step {n}\n\nThe lease renewal step {n} of the lease "
                      "renewal.\n\n" for n in range(1, 5))),
    OTHER: ("# Slots\n\n## Giving the slot back\n\n"
            "A worker gives its slot back before the lease renewal fails.\n"),
    ECHO: "# Quota\n\n## Quota\n\nQuota, in short: the quota page.\n",
    EXPLAINS: ("# Waiting\n\n## Why a worker exits instead of sleeping\n\n"
               "It parks and gives back its slot while a provider limit holds the quota "
               "it needs, and a later attempt resumes from its checkpoint.\n"),
    RUNBOOK: "# Runbook\n\n## Order of the steps\n\nRevoke the old one last.\n",
    PLAIN: "# Handbook\n\n## Order of the steps\n\nWrite the plan first.\n",
    BODY: ("# Housekeeping\n\n## Nightly\n\nThis page is short.\n\n"
           "The sweeper deletes every orphaned blob once a day, after a grace period.\n"),
    HEADING: "# Orphans\n\n## Orphaned\n\nSee elsewhere.\n",
}


def _no_credentials(_text: str) -> bool:
    return False


def _write(dest: Path, manifest: dict, blobs: dict[str, bytes]) -> Path:
    writer = gf.load_tool("repo_graph_shards")
    (dest / "blobs").mkdir(parents=True, exist_ok=True)
    (dest / "manifest.json").write_bytes(json.dumps(manifest).encode())
    for hexdigest, data in blobs.items():
        (dest / "blobs" / f"{hexdigest}{writer.BLOB_SUFFIX}").write_bytes(data)
    return dest


def _build(root: Path, files: dict[str, str], terms: bool = True) -> dict:
    """The tree committed, extracted, mined and written as the indexer does;
    without `terms`, as an extractor from before body terms answered."""
    extract = gf.load_tool("repo_index_extract")
    history = gf.load_tool("repo_index_history")
    writer = gf.load_tool("repo_graph_shards")
    repo = fx.build_repo(root / "repo", files)
    facts = extract.extract(repo, extract.Budget())
    graph = json.loads(extract.dumps(extract.graph_document(facts)))
    context = history.build_context(repo, commit_sha=graph["commit_sha"], files=graph["files"])
    tracked = {path: text.encode() for path, text in files.items()}
    markdown = writer.markdown_rows(tracked.get, list(tracked),
                                    symbols=[s["id"] for s in graph["symbols"]],
                                    withhold=_no_credentials)
    if not terms:
        markdown["rows"].pop("terms")
    _key, manifest, blobs = writer.build(graph, tenant_id=gf.TENANT, repo_id=gf.REPO_ID,
                                         context=context, index=extract.index_document(facts),
                                         markdown=markdown)
    snapshot = _write(root / "snapshot", json.loads(manifest), dict(blobs))
    return {"repo": repo, "snapshot": snapshot}


def _deliver(tmp_path: Path, built: dict) -> Path:
    directory = tmp_path / "settings"
    lookup.write_launcher(directory, {"snapshot": str(built["snapshot"]),
                                      "workdir": str(built["repo"])})
    return directory / lookup.DELIVERY_NAME


def _apart(delivery: Path, *argv: str) -> tuple[list[str], list[str], int]:
    """(rows and head, trailers, exit) through `lookup.answer`'s two channels."""
    graph = lookup.Graph(delivery)
    out: list[str] = []
    notes: list[str] = []
    code = lookup.answer(graph, list(argv), out.append, note=notes.append)
    return "".join(out).splitlines(), "".join(notes).splitlines(), code


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> dict:
    return _build(tmp_path_factory.mktemp("lookup-ranking"), FILES)


@pytest.fixture
def staged(tmp_path, built) -> Path:
    return _deliver(tmp_path, built)


def _search(delivery: Path, *words: str) -> list[tuple[str, int]]:
    head, _notes, code = _apart(delivery, "doc-search", *words, "--limit", "1000")
    assert code == lookup.EXIT_OK, head
    found = [re.match(r"^(\S+?):(\d+)-\d+  ", row) for row in head[2:]]
    return [(m.group(1), int(m.group(2))) for m in found if m]


# --- doc-search ---------------------------------------------------------------------------

def test_one_document_does_not_take_every_first_row(staged):
    found = _search(staged, "lease", "renewal")
    crowd = [row for row in found if row[0] == CROWD]
    first = found[:lookup.DOC_FIRST_PER_DOCUMENT + 1]
    assert (OTHER, 3) in first, found
    assert sum(1 for path, _line in first if path == CROWD) <= lookup.DOC_FIRST_PER_DOCUMENT
    # The document's other sections are still answered, on the later rows.
    assert len(crowd) == 5, found


def test_a_heading_that_repeats_one_word_ranks_under_the_section_that_explains(staged):
    found = _search(staged, "quota", "exits")
    assert found[0] == (EXPLAINS, 3), found
    assert found.index((ECHO, 3)) > found.index((EXPLAINS, 3)), found


def test_a_documents_path_lifts_its_sections(staged):
    found = _search(staged, "token", "rotation", "order", "of", "steps")
    assert found[0] == (RUNBOOK, 3), found
    assert (PLAIN, 3) in found, found


def test_the_search_still_ranks_only_stored_fields(staged):
    # A word in a section's body past its lead that is not one of its few
    # stored body terms is never found: the search reads no checkout.
    head, notes, code = _apart(staged, "doc-search", "sleepingbeauty")
    assert code == lookup.EXIT_UNKNOWN, notes
    assert notes[0].startswith("unknown: no heading, lead or stored body term"), notes


def test_the_development_set_is_well_formed():
    rows = [json.loads(line) for line in DEVSET.read_text(encoding="utf-8").splitlines()]
    assert len(rows) >= 30
    places = {"docs/": 0, "docs/runbooks/": 0, "docs/design/": 0}
    for row in rows:
        assert set(row) == {"q", "path", "heading", "line"}, row
        assert row["path"].endswith(".md") and row["line"] >= 1, row
        folder = row["path"].rsplit("/", 1)[0] + "/"
        assert folder in places, row
        places[folder] += 1
        # The question is the engineer's words, not the heading's: it never
        # holds every word of a heading of two words or more.
        heading = set(tokenize(re.sub(r"^[0-9.]+\s+", "", row["heading"])))
        assert len(heading) < 2 or not heading <= set(tokenize(row["q"])), row
        assert (row["path"], row["line"]) not in BENCHMARK_TARGETS, row
    assert all(count >= 10 for count in places.values()), places
    assert len({(row["path"], row["line"]) for row in rows}) == len(rows)


# --- docs-for on a class ------------------------------------------------------------------

@pytest.mark.parametrize("subject", ["Cart", f"{SHOP}#Cart"])
def test_docs_for_a_class_counts_the_sections_naming_its_members(staged, subject):
    head, notes, code = _apart(staged, "docs-for", subject)
    assert code == lookup.EXIT_OK, (head, notes)
    rows = head[2:]
    changing = [r for r in rows if r.startswith("docs/cart.md:3-6  Cart > Changing the basket")]
    assert len(changing) == 1, rows
    # The reader sees which member the section names, and that it names two.
    assert f"names `{SHOP}#Cart.add` (code-symbol-id 0.95); 2 edges" in changing[0], rows
    # The same shown-confidence gate: `Cart.total` is a qualified name under it.
    assert not any(r.startswith("docs/cart.md:7-") for r in rows), rows
    assert any(n.startswith("not shown: 1 weaker mention under confidence "
                            f"{retrieve.DOC_MIN_CONFIDENCE}: 1 code-qualname") for n in notes)
    # A function of the same file named by another section is not a member.
    assert not any("checkout_basket" in r for r in rows), rows


def test_docs_for_a_method_counts_only_that_method(staged):
    head, notes, code = _apart(staged, "docs-for", f"{SHOP}#Cart.add")
    assert code == lookup.EXIT_OK, (head, notes)
    rows = head[2:]
    assert len(rows) == 1 and "names it (code-symbol-id 0.95)" in rows[0], rows
    assert "; 2 edges" not in rows[0], rows


# --- docs-for reads only the named document's sections -----------------------------------
#: Documents in one directory, so one `sections` shard holds them all over many
#: 4 KiB pages; the class is named in the first, a middle and the last.
MANY = [f"docs/d{n:03d}.md" for n in range(100)]
NAMING = (MANY[0], MANY[57], MANY[-1])


@pytest.fixture(scope="module")
def many(tmp_path_factory) -> dict:
    files = {SHOP: FILES[SHOP]}
    for doc in MANY:
        mention = "Use `src/shop/cart.py::Cart.add`.\n\n" if doc in NAMING else ""
        files[doc] = (f"# Document {doc}\n\n"
                      + "".join(f"## Part {n} of {doc}\n\nThe part {n} lead of {doc}, long "
                                f"enough to fill a page sooner.\n\n" for n in range(6))
                      + f"## Members\n\n{mention}The end.\n")
    return _build(tmp_path_factory.mktemp("lookup-many-docs"), files)


def _asked(delivery: Path, monkeypatch) -> list[dict]:
    """Every `sections` question an answer asks, recorded."""
    asked: list[dict] = []
    real = lookup.Graph.ask

    def ask(self, arguments, *, tool="lookup"):
        if arguments.get("layer") == "sections":
            asked.append(dict(arguments))
        return real(self, arguments, tool=tool)

    monkeypatch.setattr(lookup.Graph, "ask", ask)
    return asked


def test_docs_for_reads_the_named_documents_rows_not_their_whole_shard(tmp_path, many,
                                                                       monkeypatch):
    staged = _deliver(tmp_path, many)
    whole_pages = len(_asked_pages(staged))
    asked = _asked(staged, monkeypatch)
    head, _notes, code = _apart(staged, "docs-for", f"{SHOP}#Cart")
    assert code == lookup.EXIT_OK, head
    for doc in NAMING:
        assert any(r.startswith(f"{doc}:") and "Members" in r for r in head[2:]), head
    # The whole shard is many pages; the answer read a few probes and each
    # naming document's own pages, never the shard end to end.
    assert whole_pages > 10, whole_pages
    assert all(a.get("fields") == list(lookup.DOCS_FOR_FIELDS) for a in asked), asked
    assert len(asked) < whole_pages / 2, (len(asked), whole_pages)


def _asked_pages(delivery: Path) -> list[dict]:
    """The pages a whole read of the `docs` sections shard takes, asking
    only the fields docs-for prints, as the read without the seek does."""
    graph = lookup.Graph(delivery)
    answers: list[dict] = []
    cursor = None
    while True:
        answer = graph.ask({"layer": "sections", "key": "docs",
                            "fields": list(lookup.DOCS_FOR_FIELDS),
                            **({"cursor": cursor} if cursor else {})}, tool="index")
        answers.append(answer)
        cursor = answer.get("next_cursor")
        if cursor is None:
            return answers


def test_the_seek_finds_every_documents_rows_as_the_whole_read_does(tmp_path, many):
    staged = _deliver(tmp_path, many)
    # One graph for the whole reads (the shard is read once and cached) and
    # one for the seeks, which never read from or write to that cache.
    whole, seeking = lookup.Graph(staged), lookup.Graph(staged)
    for doc in MANY:
        expected = lookup._sections_of(whole, doc, lookup.DOCS_FOR_FIELDS)
        found = lookup._seek_document(seeking, "docs", doc)
        assert found == expected and len(found) == 8, doc
    assert not seeking.shards, seeking.shards.keys()
    # A document the shard does not hold is found nowhere, and answered [].
    assert lookup._seek_document(seeking, "docs", "docs/zz.md") == []
    assert lookup._seek_document(seeking, "docs", "docs/a.md") == []


def test_a_section_the_seek_misses_is_read_from_the_whole_shard(tmp_path, many,
                                                                 monkeypatch):
    staged = _deliver(tmp_path, many)
    expected = _apart(staged, "docs-for", f"{SHOP}#Cart")
    monkeypatch.setattr(lookup, "_seek_document", lambda *_args: [])
    assert _apart(staged, "docs-for", f"{SHOP}#Cart") == expected


# --- overview -----------------------------------------------------------------------------

def test_overview_all_never_prints_a_credential_shaped_community_name(tmp_path_factory,
                                                                    tmp_path):
    # The secret is built at run time, never written down as one literal.
    secret = "ghp_" + secrets.token_hex(18)
    where = f"src/{secret}"
    files = {
        f"{where}/hub.py": "def hub():\n    return 1\n",
        **{f"{where}/m{n}.py": f"from .hub import hub\n\n\ndef m_{n}():\n    return hub()\n"
           for n in range(3)},
        "src/plain/core.py": "def core():\n    return 1\n",
        **{f"src/plain/p{n}.py": f"from .core import core\n\n\ndef p_{n}():\n    return core()\n"
           for n in range(3)},
        "docs/readme.md": "# Readme\n\nSee `src/plain/core.py`.\n",
    }
    built = _build(tmp_path_factory.mktemp("lookup-secret-dir"), files)
    stored = Snapshot(built["snapshot"]).shard("communities", "*").rows
    names = retrieve.community_names(stored)
    hiding = [ident for ident, name in names.items() if secret in name]
    assert hiding, names
    delivery = _deliver(tmp_path, built)
    head, notes, code = _apart(delivery, "overview", "--all")
    assert code == lookup.EXIT_OK, (head, notes)
    assert not any(secret[4:12] in line for line in head + notes), head
    for ident in hiding:
        row = next(r for r in head if f"  {ident}  " in r)
        assert row.startswith(f"{lookup.COMMAND} overview {ident}  "), row
        page, _notes, page_code = _apart(delivery, *row.split("  ")[0].split()[1:])
        assert page_code == lookup.EXIT_OK and all(
            line.startswith(f"overview/{ident}:") for line in page[2:]), page


def test_an_ambiguous_community_name_is_answered_in_capped_pages(staged, monkeypatch):
    # HAND-MADE ROWS: namesakes with no file of their own keep a shared label
    # (`community_names`), and only such rows share a name; the writer never
    # produces a community without a file, so these rows are built here.
    shared = "src/same"
    count = 300
    rows = [{"id": f"c{n:03}", "label": shared, "files": []} for n in range(count)]
    monkeypatch.setattr(lookup, "_whole_rows", lambda *_a, **_k: (rows, 0))
    head, notes, code = _apart(staged, "overview", shared)
    assert code == lookup.EXIT_AMBIGUOUS, (head, notes)
    size = sum(len(line.encode()) + 1 for line in head + notes)
    assert size <= tools.ANSWER_CAP
    assert f"ambiguous: {count} communities are named '{shared}'; open one by its id" in notes
    assert re.match(rf"^cut \d+ of {count}; next page: ", notes[-1]), notes
    listed = [r for r in head if r.startswith(f"{lookup.COMMAND} overview c")]
    assert listed and listed[0] == f"{lookup.COMMAND} overview c000  c000  0 files"
    # The next page is the trailer's exact command, and it continues the list.
    words = shlex.split(notes[-1].split("; next page: ", 1)[1])[1:]
    after, after_notes, after_code = _apart(staged, *words)
    assert after_code == lookup.EXIT_AMBIGUOUS
    assert [r for r in after if r.startswith(f"{lookup.COMMAND} overview c")][0] == \
        f"{lookup.COMMAND} overview c{len(listed):03}  c{len(listed):03}  0 files"


# --- body terms (added 2026-12-08) ---------------------------------------------------

def test_a_section_whose_body_answers_outranks_one_that_repeats_a_word_in_its_heading(staged):
    found = _search(staged, *BODY_QUESTION)
    assert found[0] == (BODY, 3), found
    assert found.index((HEADING, 3)) > found.index((BODY, 3)), found


def test_body_terms_order_rows_and_are_never_printed(staged):
    head, notes, code = _apart(staged, "doc-search", *BODY_QUESTION, "--limit", "1000")
    assert code == lookup.EXIT_OK, head
    text = "\n".join(head + notes)
    # "sweeper" is only in the body past the lead: it ordered the rows and is
    # printed nowhere, nor is the section's body.
    assert "sweeper" not in text and "grace period" not in text
    assert f"{BODY}:3-" in text


@pytest.fixture(scope="module")
def built_before_terms(tmp_path_factory) -> dict:
    return _build(tmp_path_factory.mktemp("lookup-ranking-before"), FILES, terms=False)


def _stripped(built: dict, dest: Path) -> dict:
    """The index `built` with its terms layer as an older image's sweep leaves
    it: the manifest names none of it."""
    shutil.copytree(built["snapshot"], dest)
    manifest = json.loads((dest / "manifest.json").read_text())
    manifest.pop(snapshot_module.TERMS_KEY)
    manifest.pop("markdown_terms")
    (dest / "manifest.json").write_text(json.dumps(manifest))
    return {"repo": built["repo"], "snapshot": dest}


QUESTIONS = (BODY_QUESTION, ("lease", "renewal"), ("quota", "exits"),
             ("token", "rotation", "order", "of", "steps"))


def test_without_the_terms_layer_doc_search_ranks_as_it_did_before_body_terms(
        tmp_path, built, built_before_terms):
    before = _deliver(tmp_path / "before", built_before_terms)
    absent = _deliver(tmp_path / "absent", _stripped(built, tmp_path / "stripped"))
    with_terms = _deliver(tmp_path / "with", built)
    for words in QUESTIONS:
        old = _apart(before, "doc-search", *words, "--limit", "1000")
        assert _apart(absent, "doc-search", *words, "--limit", "1000") == old, words
    # The section only its body answers is not found without the layer, and is
    # first with it.
    assert (BODY, 3) not in _search(absent, *BODY_QUESTION)
    assert _search(with_terms, *BODY_QUESTION)[0] == (BODY, 3)
    # The ranking function itself: no terms is exactly the four-field ranking.
    sections = Snapshot(built["snapshot"]).markdown("sections")
    for words in QUESTIONS:
        assert lookup._doc_rank(sections, " ".join(words), {}) == \
            lookup._doc_rank(sections, " ".join(words))


# --- docs-for on a name that is no indexed symbol (added 2026-12-27, "Cause B") -------------

#: The benchmark's three names, as its gold sections write them: a proposed
#: function, a constant named through its module, and a constant beside its file.
CONTRACT = "docs/contract.md"
SECRETS = "docs/workspace-secrets.md"
QA = "docs/qa.md"
NAME_FILES = {
    **FILES,
    CONTRACT: ("# Requests\n\n## Export the snapshot helper\n\n"
               "Export it under a public name, `transactional_snapshot`.\n\n"
               "## How it would be tested\n\nCall `transactional_snapshot()` twice.\n\n"
               "## What is true today\n\nThe gate holds it (`secretrelease.GATE_SLOTS`).\n"),
    SECRETS: "# Secrets\n\n## The slot\n\nHeld in the heap (`secretrelease.GATE_SLOTS`).\n",
    QA: ("# QA\n\n## Origins\n\nAt most eight (`livegate/qatarget.py` `MAX_ORIGINS`).\n\n"
         "## Prose\n\nMAX_ORIGINS again, and `checkout_basket`, a `questions.json`.\n"),
}


@pytest.fixture(scope="module")
def built_named(tmp_path_factory) -> dict:
    return _build(tmp_path_factory.mktemp("lookup-names"), NAME_FILES)


def _label(name: str) -> str:
    return f"text match: `{name}` appears in a code span; it is not an indexed symbol"


@pytest.mark.parametrize("asked, rows", [
    ("transactional_snapshot", [
        (f"{CONTRACT}:3-6", "Requests > Export the snapshot helper", "transactional_snapshot"),
        (f"{CONTRACT}:7-10", "Requests > How it would be tested", "transactional_snapshot")]),
    ("GATE_SLOTS", [
        (f"{CONTRACT}:11-13", "Requests > What is true today", "secretrelease.GATE_SLOTS"),
        (f"{SECRETS}:3-5", "Secrets > The slot", "secretrelease.GATE_SLOTS")]),
    ("MAX_ORIGINS", [(f"{QA}:3-6", "QA > Origins", "MAX_ORIGINS")]),
])
def test_docs_for_a_name_that_is_no_symbol_answers_labelled_text_matches(
        tmp_path, built_named, asked, rows):
    staged = _deliver(tmp_path, built_named)
    head, notes, code = _apart(staged, "docs-for", asked)
    assert code == lookup.EXIT_OK
    assert head[2:] == [f"{where}  {title}  {_label(name)}" for where, title, name in rows]
    assert notes == [f"cut 0 of {len(rows)}"]
    assert _apart(staged, "docs-for", f"{asked}()")[0] == head


def test_text_matches_page_as_edge_rows_do(tmp_path, built_named):
    staged = _deliver(tmp_path, built_named)
    head, notes, code = _apart(staged, "docs-for", "GATE_SLOTS", "--limit", "1")
    assert code == lookup.EXIT_OK and len(head) == 3
    assert notes == ["cut 1 of 2; next page: swarm-lookup docs-for GATE_SLOTS "
                     "--offset 1 --limit 1"]


def test_a_name_with_a_symbol_answers_exactly_as_it_did_before_the_names_index(
        tmp_path, built_named, monkeypatch):
    staged = _deliver(tmp_path / "with", built_named)
    before = tmp_path / "before-snapshot"
    shutil.copytree(built_named["snapshot"], before)
    manifest = json.loads((before / "manifest.json").read_text())
    del manifest[snapshot_module.NAMES_KEY], manifest["markdown_names"]
    (before / "manifest.json").write_text(json.dumps(manifest))
    older = _deliver(tmp_path / "before", {"repo": built_named["repo"], "snapshot": before})
    # Even were the index to hold a symbol's name, it would not be read for one.
    real = Snapshot.text_names

    def poisoned(self: Snapshot) -> dict[str, list[str]]:
        extra = {name: [f"{QA}#qa/prose"] for name in ("checkout_basket", "Cart", "Cart.add")}
        return {**real(self), **extra} if self.text_names_cap() else {}

    monkeypatch.setattr(Snapshot, "text_names", poisoned)
    for argv in (("checkout_basket",), ("Cart",), ("Cart.add",), (f"{SHOP}#Cart",), (SHOP,),
                 (), ("Cart", "--from-code")):
        old = _apart(older, "docs-for", *argv)
        assert _apart(staged, "docs-for", *argv) == old, argv
        assert "text match" not in "\n".join(old[0])
    # An index from before the names answers a name that is no symbol as it did.
    head, notes, code = _apart(older, "docs-for", "GATE_SLOTS")
    assert code == lookup.EXIT_UNKNOWN and len(head) == 2
    assert len(notes) == 1 and notes[0].startswith("UNKNOWN: no section names `GATE_SLOTS`")


# `json` ends `questions.json`, but is too short to be matched as the end of a name.
@pytest.mark.parametrize("asked", ["NOBODY_NAMES_THIS", "GATE_SLOT", "json"])
def test_docs_for_an_unknown_name_with_no_text_match_is_unknown(tmp_path, built_named, asked):
    head, notes, code = _apart(_deliver(tmp_path, built_named), "docs-for", asked)
    assert code == lookup.EXIT_UNKNOWN and len(head) == 2
    assert len(notes) == 1 and notes[0].startswith(f"UNKNOWN: no section names `{asked}`")


def test_a_name_in_as_many_sections_as_the_index_keeps_says_so(tmp_path, built_named,
                                                               monkeypatch):
    monkeypatch.setattr(Snapshot, "text_names_cap", lambda self: 2)
    _head, notes, _code = _apart(_deliver(tmp_path, built_named), "docs-for", "GATE_SLOTS")
    assert notes == ["not shown: any section past the 2 the index keeps for one name",
                     "cut 0 of 2"]


def test_the_shortest_name_matched_by_its_end_is_the_extractors():
    assert lookup.TEXT_TAIL_CHARS == gf.load_tool("repo_index_markdown").MIN_NAME_CHARS
