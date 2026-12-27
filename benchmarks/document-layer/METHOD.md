# Document layer: how each bar is computed

This is fixed **before the first run**. The second half of the design's
Measurement lane ([document-layer.md](../../docs/design/document-layer.md),
"How it will be measured before it is turned on") is carried out exactly as
written here by `run.py`, one command, with no judgement during the run. The
question set, the gold answers, the bars and `score.py` are the first half's
and are not changed.

**No language model answers or judges any of the 66 questions**, in the
layer's arm or in the baseline. Every argument passed to a lookup is derived
mechanically from the question's own fields (`question`, `subject`), never
from `gold`, `tempting`, `requirement` or `note`. The one place the gold is
read during answering is the baseline's stopping rule (below), which the brief
names; it is stated where it applies.

## 1. The index

1. **The tree.** `run.py` adds a detached `git worktree` of the gold commit
   named in `README.md` (`9b2d6f9d…`) under a scratch directory outside the
   repository (`$TMPDIR/doc-layer-bench`, else the system temp directory). When
   the commit is not in the local clone (a shallow clone), it runs
   `git fetch --depth=1 origin <sha>` first. The worktree is removed at the end.
2. **The extractor.** The indexer's own entry point on main,
   `images/agent-runtime-indexer/repo-index/repo_index_extract.py --repo <tree>
   --out <scratch>/repo-index.json --graph-out <scratch>/repo-graph.json
   --no-lsp`, run by the repository's `.venv` interpreter (which carries the
   pinned tree-sitter grammars). `--no-lsp` because no language server is
   installed here; the document layer's symbol edges are resolved against the
   extracted symbol ids, which do not depend on the language-server pass.
3. **The writer.** The indexer's own shard writer on main,
   `repo_graph_shards.py write --store <scratch>/store --tenant bench
   --repo-id bench --graph <scratch>/repo-graph.json --index
   <scratch>/repo-index.json --repo <tree> --no-sweep`. This calls
   `mine_markdown` (the extractor `repo_index_markdown.extract`) and
   `repo_index_overview.render` exactly as the index job does. No manifest,
   shard or row is shaped by hand.
4. **The snapshot.** The written commit's `manifest.json` and every blob it
   names are copied into `<scratch>/snapshot/` (`manifest.json`, `blobs/`), the
   staged-snapshot layout `measure_latency` stages and
   `agent_worker.graphmcp.snapshot.Snapshot` reads.
5. **The command.** `agent_worker.graphmcp.lookup.write_launcher` writes the
   real `swarm-lookup` launcher and its delivery
   (`{"snapshot": <scratch>/snapshot, "workdir": <tree>}`) under
   `<scratch>/agent/`. Every lookup below is that launcher run as a
   subprocess, as an agent runs it; its stdout and stderr together are "what
   the agent read".
6. **Build measures.** Wall time of the extractor and of the writer; and, on
   their own, wall time of one call to the writer's `mine_markdown` on the
   same tree and graph document (the markdown layer alone). Size: the stored
   (compressed) and raw bytes of the blobs the manifest names under
   `markdown_shards`; the `markdown` block's counts; and the number of
   section and edge rows read back through the worker reader.

## 2. The layer's arm: which subcommand answers which kind

Every lookup runs with the command's defaults unless stated. "Paging" means:
while the last line is a `cut N of M; next page: <command>` trailer with N > 0,
run that exact next-page command too; all pages count as read. Pagination is
capped at 20 pages per question.

| kind | subcommand | arguments, derived from the question |
|---|---|---|
| `explains` (20) | `doc-search` | the `question` text verbatim, as one argument, `--limit 3` |
| `says` (20) | `section` | `DOC.md` and the section name parsed from `question` (below) |
| `names` (20) | `docs-for` | the `subject` (below), paged |
| `undocumented` (6) | `doc-search` | the `question` text verbatim, `--limit 3` |

**`explains`.** `doc-search` is the subcommand for a behaviour named in words;
`docs-for` takes a path or a symbol, which these questions do not give. The
design's bar reads the first three lines, so the answer is asked for three
rows (`--limit 3`). The question text goes in whole; the index's own tokenizer
drops what it does not keep.

**`says`.** Parsed from `question` with two fixed regular expressions:

* the document: the first token matching `(?:[\w.-]+/)*[\w.-]+\.mdx?`;
* the section name: the first single-quoted run, `'…'`, whose opening quote
  follows the start of the text, a space or `(`, and whose closing quote is
  followed by the end of the text, a space or one of `).,?;:` (so the
  apostrophes in `I'm` or `job's` do not delimit it). When the name contains
  ` > `, the part after the last ` > ` is passed (the subcommand matches one
  heading or the full heading path, not a partial path).

Then `swarm-lookup section DOC.md NAME`, paged by `--from-line` until the
section's own body has been printed. Two fallbacks, both mechanical:

* no document in the text: `doc-search NAME --limit 3`, and the first row's
  path is the document;
* no quoted name: `doc-search <question> --limit 3`; the first row whose
  path is the document gives the name, the last part of its printed heading
  path.

If `section` answers `ambiguous` (exit 3), nothing more is asked: the answer
has no pointer. If it answers unknown (exit 4), likewise.

**`names`.** `docs-for SUBJECT`, paged. A subject of the form `PATH::NAME`
(a partial path and a symbol) is asked as `docs-for NAME`; when that is
ambiguous (exit 3), the one printed candidate whose path ends with `/PATH` (or
equals it) is asked again as `docs-for <its path>#NAME`. Any other subject is
passed as written.

## 3. From the printed answer to the scorer's format

`score.py` takes one JSON line per question: `pointers`, `output`,
`output_bytes`.

* **`output_bytes`** is the UTF-8 byte count of everything the lookups for that
  question printed (stdout and stderr, every page and every fallback call).
* **`pointers`** are the printed rows' locations, in printed order:
  * `doc-search` and `docs-for` rows start `PATH:FIRST-LAST  …`, giving
    `{"path", "lines": [FIRST, LAST]}`; a row `PATH:LINE  …` (a code line,
    not a section) gives `[LINE, LINE]`. Header, frame and trailer lines are
    not rows.
  * `section` prints one line per document line, `PATH:N  text`. Its pointer
    is `[first N printed, last N printed]`.
* **`output`** is given for `section` answers only: the printed document text
  with each line's `PATH:N  ` location removed, lines joined by newlines, so
  the scorer's evidence check reads the document's words rather than the
  location prefixes. For the other kinds `output` is omitted (the scorer does
  not read it there).
* **Line numbers are checked.** For every `section` answer `run.py` compares
  each printed `PATH:N  text` with line N of that file in the gold tree, and
  reports every mismatch (a `WITHHELD` line is reported as withheld, not as a
  mismatch). A mismatch makes that answer wrong in RESULTS.md, whatever the
  scorer says.
* **`undocumented`.** The layer has no "not documented" answer other than zero
  rows; any row it prints is a pointer, as the scorer counts it.

## 4. Tokens

The context pack's own estimate, `ceil(bytes / 4)`
(`apps/agent-worker/agent_worker/contextpack/build.py`, `-(-size // 4)`), which
is also `score.py`'s `tokens`. The bar is `score.py`'s: tokens per correct
answer over the 60 design questions, the layer's arm divided by the baseline's,
at most 0.6.

## 5. The grep-and-read baseline (the token bar's denominator)

Fixed, scripted and run over the same gold tree, the tracked Markdown files
(`git ls-files '*.md' '*.mdx'` at the gold commit). Sections are found with
`score.py`'s own heading lister (`headings`), so a "section" is a heading's own
body, as the gold pointers are. Bytes are counted as an agent's tools print
them: a grep hit as `path:line:text`, a file read as `N<TAB>text` per line
(the Read tool's numbered format).

**Key terms of a question.** The words of `question` (`[A-Za-z0-9_]+`),
lower-cased, at least four characters long, not in the fixed stopword list in
`run.py`, de-duplicated, in order.

* **`explains` and `undocumented`.** (1) A case-insensitive, word-bounded grep
  for any key term over the Markdown files; each hit line is scored by how
  many distinct key terms it holds; the agent reads the 20 best hit lines
  (score, then path, then line), as `path:line:text`. (2) In that order, the
  agent reads the section that holds each hit, each section once, at most
  three sections. **Stopping rule (the brief's):** it stops after the first
  section read that overlaps a gold section. Pointers are the sections read,
  in order. An `undocumented` question has no gold, so it reads three.
* **`says`.** The document and section name parsed as in section 2 (same
  fallbacks, done with grep: no document means a grep for the name over all
  Markdown files and the first hit's file). (1) `grep -n` for the name, fixed
  string, in that document: the hit lines are read. (2) The section whose
  heading line is the first hit that is a heading is read whole. Pointer: that
  section's lines; `output`: its text.
* **`names`.** (1) A word-bounded, fixed-string grep over the Markdown files
  for the subject's basename (a path) or its symbol name (a symbol; for
  `PATH::NAME`, `NAME`): every hit line is read. (2) For every file with a
  hit, the agent lists its headings (`grep -n '^#'`, read as hit lines) to
  place each hit. Pointers: the distinct sections holding a hit, in path and
  line order. A hit inside a code fence is not removed: grep does not know
  fences.

## 6. Overview

* **Size.** `swarm-lookup overview` (the map, the `*` page), paged; its bytes,
  as tokens by section 4, must be at most 1,500.
* **Names.** `swarm-lookup overview --all`, paged, lists every community's
  page name. Each name must be a path that exists at the gold commit: a
  tracked file, or a directory holding tracked files, in the gold tree (a
  trailing `/` is ignored). Every name that is not is listed.

## 7. Edge precision: a sample for a person to judge

All edges are read back through the worker reader (the `index` tool over the
`doc_edges` layer, every key, every page). They are grouped by `evidence`.
300 are drawn with `random.Random(20261207)`:

* allocation: 300 split evenly over the evidence kinds present, the remainder
  one each to the kinds in sorted order; a kind with fewer edges than its
  share gives all of them, and what it could not give is split again over the
  others the same way, until 300 are placed or every edge is taken;
* within a kind: `sample` over the kind's edges sorted by
  (`from`, `to`, `line`), so the draw does not depend on read order.

The sample is written to `edge-sample.tsv`: id, evidence, kind, confidence,
from, to, line, the source line's text at the gold commit, an empty
`person_verdict` column, and a separate `automated_check` column. The
automated check is **not** a verdict: it says only whether the source line
holds the target's last path part or symbol name in plain text. **The design's
edge bar needs a person's verdicts; RESULTS.md reports it as neither met nor
missed until a person fills `person_verdict`.**

`agent_verdict` (`right` or `wrong`) and `agent_reason` (one sentence) were added after `automated_check` and filled for every row by an independent agent, on the owner's decision of 2026-12-10, from the document text and the target alone.
`person_verdict` stays for the owner's 30-row spot check of the agent's verdicts.

## 8. Outputs

Committed: `run.py`, `answers-layer.jsonl`, `answers-baseline.jsonl`,
`score-layer.txt` (the scorer's output with `--baseline`), `score-layer.json`,
`build.json` (build measures, overview, line-number checks), `lookups.jsonl`
(every command run per question and what it printed), `edge-sample.tsv`, `RESULTS.md`. Scratch (the tree, graph,
store, snapshot, launcher) stays under the scratch directory and is removed
unless `--keep` is given.

## Amendment, 2026-12-08: the tree (after review; nothing above changed)

Step 1 of section 1 as written above indexed a `git worktree` of the running
clone. The writer's history and rules layers (`repo_index_history.py`, a
`git log` over the 90 days before the indexed commit) read that clone's
history, and a worktree shares it, so the overview rows and the graph's bytes
depended on how deep the running clone happened to be: a review re-run in
another clone got 2,701 stored overview rows where the first run got 2,513.
From this amendment on, `run.py` (`clone`) indexes a standalone clone of the
gold commit in `<scratch>/tree` that holds the commit's **whole ancestry**
(fetched from the running clone when that is complete, else from its `origin`;
it stops if the result is shallow), so the build depends on the gold commit
alone. The running clone still gets `git fetch --depth=1 origin <sha>` when it
lacks the commit, because `score.py` reads the gold files from it. No question,
gold pointer, bar, lookup argument or scoring rule changed.

## Second run, 2026-12-08: what changes in the harness and why (nothing above changed)

Written before the second run. Between the first run and the second, these
product changes merged to `main`: the shard writer splits an oversize markdown
shard into parts `<key>`, `<key>#2`, … instead of dropping its rows; the
extractor links unique path suffixes, `PATH::NAME` members and qualified-name
tails under evidence kinds of their own; and `swarm-lookup` shows only
confident `docs-for` rows, matches numbered headings, lists every community in
`overview --all`, prints the map's snapshot header once and observes freshness
once per lookup.

Only one of them changes something `run.py` reads, and it changes one parser.

* **`overview --all` row names.** When two communities have the same page
  name, a row of `overview --all` now opens the community by its id
  (`swarm-lookup overview c0006`) and puts the name in a note on that row:
  `named '<name>' as N other(s) …: open it by its id`. The first run's parser
  took the words after `swarm-lookup overview` as the name. Under the new
  format it would read the id `c0006` as a page name and count it as a name
  that is not a path. That reads the product wrongly. From the second run on,
  `measure_overview` and `diagnose` take a row's name from its
  `named '<name>'` note when the row has one, and from the command otherwise.
  The section 6 check is unchanged: every name must be a path that exists at
  the gold commit. A namesake's name is checked once per row, as before.

What does **not** change, with the reason:

* **Split shards.** The worker reader presents a key's parts as one shard
  (`snapshot.shard_parts`). So `lookup._layer` still lists one key per
  directory, and `lookup._all_rows` still reads every row. Section 1 step 6
  counts the blobs named under `markdown_shards`. The digests are taken from
  the whole block, so parts are counted with no change.
* **`docs-for`'s `not shown: N weaker mention(s) …` line.** It is not a
  `PATH:N` row, so section 3 does not make a pointer of it. It is printed, so
  it counts in `output_bytes`, like every other note. A subject with only weak
  edges now exits 4 (UNKNOWN) with no rows. Section 2 acts on an exit code only
  for exit 3 (`PATH::NAME`), so this changes nothing in the harness.
* **Numbered headings, the header printed once, and freshness observed once per
  lookup.** These change what is printed and how long it takes. They do not
  change how the printed text is parsed.

No question, gold pointer, bar, lookup argument or scoring rule changed. The
scratch directory is kept for the second run (`--keep`) only so that the
stored size of each markdown shard part can be read from the manifest
afterwards. That changes nothing the run computes.

## Amendment, 2026-12-27: who judges the edge sample (nothing above changed)

This records the owner's decision of 2026-12-10. It replaces one rule of
section 7: that the edge bar needs a person's verdict on every sampled edge.
The draw, the sample size, the seed and the bars do not change.

* **An independent agent reads all 300 sampled edges** and writes
  `agent_verdict` (`right` or `wrong`) and `agent_reason` for each, from the
  document text and the target alone. This is done and merged.
* **A person audits thirty rows** drawn at random across the evidence kinds, and
  writes their own verdict in `person_verdict`.
* **When the person agrees with the agent on at least 27 of the 30, the agent's
  verdicts stand** as the sample's verdicts, and each kind's precision is
  computed from them against its bar.

**The audit is still pending as of this amendment.** Until it is done,
RESULTS.md gives the agent's figure for each kind, labelled as awaiting the
person's audit, and reports the edge bar as neither met nor missed.

## Fourth run, 2026-12-27: what changes in the harness and why (nothing above changed)

Written before the fourth run and before the harness change. Since the third
run (`61bc233`), these product changes are in the code under measurement:

* the extractor stores each section's distinctive body terms, and `doc-search`
  ranks with them as a fifth field;
* the extractor stores the names that inline code holds and no symbol answers
  to, and `docs-for` falls back to them, labelling each row a text match;
* on this branch, two fixes to what those two layers refuse to store.

`run.py` changes in three places. None answers, asks or scores a question.

1. **`edge-sample.tsv` keeps the verdicts.** The third run's `write_tsv` writes
   the file from scratch and would drop `agent_verdict` and `agent_reason`,
   which an agent added after that run. From this run on, a
   drawn row takes `agent_verdict`, `agent_reason` and `person_verdict` from the
   committed file when its edge is unchanged: the same evidence, kind, from, to,
   line and source line. The confidence is not part of that, because the
   verdicts were given from the document text and the target alone. A row whose
   edge is not in the committed file has all three columns empty. `build.json`
   records under `edge_sample` how many rows kept a verdict and how many have
   none. The draw is unchanged.
2. **The two new layers' bytes.** They are stored under manifest keys of their
   own (`markdown_terms_shards`, `markdown_names_shards`), so section 1 step 6's
   count of `markdown_shards` does not see them. `build.json` gives them beside
   it, under `markdown_terms_bytes` and `markdown_names_bytes`.
   `markdown_bytes` keeps its meaning, so it still compares with earlier runs.
3. **The label of a false text-match row.** `diagnosis.json` groups the false
   `names` pointers by the edge printed on the row. A text match prints no edge
   and would be counted as `unparsed`; it is counted as `text match`.

What does **not** change, with the reason:

* **A text-match row is a pointer.** It is printed as a `docs-for` row,
  `PATH:FIRST-LAST  …`, so section 3 counts it like any other: right when it
  lands on a gold section, false when it does not.
* **The body terms** change the order of `doc-search`'s rows, not their format.
* The snapshot already holds every blob the writer stored, so both new layers
  are staged with no change.

No question, gold pointer, bar, lookup argument or scoring rule changed. The
command is run twice, and RESULTS.md says whether the answers files were
byte-identical.
