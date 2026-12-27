# Document layer: results of the offline measurement

The offline measurement of
[the document-layer design](../../docs/design/document-layer.md), section "How
it will be measured before it is turned on", run as [METHOD.md](METHOD.md) and
its dated amendments fix it. It has been run four times. **The figures that
hold now are the [fourth run's](#fourth-run-2026-12-27), of 2026-12-27.** The
three earlier runs are kept below, before it, as history. The
question set, the gold answers, the bars and `score.py` have not changed since
before the first run.

**Outcome now: the layer stays off.**

| bar | threshold | fourth run | verdict |
|---|---|---|---|
| explains | at least 16 of 20 | 14 of 20 | **MISSED** |
| says | at least 19 of 20 | 19 of 20 | MET |
| names, recall | at least 0.8 | 0.517 | **MISSED** |
| tokens per correct answer, against the baseline | at most 0.6 | 0.059 | MET |
| overview, size | at most 1,500 tokens | 1,481 | MET, with the map cut to 16 of 48 communities |
| overview, names | every one a path | 0 of 48 are not | MET |
| edge precision | 0.98 or 0.85, by kind | 293 of 300 right by the agent's reading, **awaiting the person's audit** | **neither met nor missed** |

No language model answered or scored any question, in any run. The edge sample
is the one thing an agent has judged, on the owner's decision of 2026-12-10.
Timings vary from run to run: every time given on this page is wall clock in
one container, and small differences between runs mean nothing.

## First run, 2026-12-07 (re-run 2026-12-08)

From here to "Second run" is the record of the first run. Its figures are
history; its causes are followed up in the later runs' sections.

* Gold commit: `9b2d6f9d18f362830bc6cb330908dcf541237b2e`. Product code: `main`
  at `96ba24d` (the indexer, writer, overview, reader and `swarm-lookup` used).
* Run on 2026-12-07 with one command:
  `python3 benchmarks/document-layer/run.py`. It was run three times with the
  same method; the answers files were byte-identical each time.
* Re-run on 2026-12-08, twice, after a review found that the build figures
  did not reproduce (see "Build of the markdown layer" below). Every answer,
  score, diagnosis and edge-sample file came out byte-identical to the
  2026-12-07 run; only the build figures and the timings changed.
* **The method was committed before the harness and the results.** On this
  branch, `10fd9a2dd5203872ca170a34c8ccfabd228c05bc` ("fix the method before
  the first run", parent `96ba24d` on `main`) adds `METHOD.md` alone;
  `eaaa1774dba63f620acd0e7afc1c02909b7f1558` adds `run.py` alone; and
  `9648d5cba638644ce8bd5b532a33727af41db16e` adds every result file. A
  `--depth=1` clone shows only the last of these; `git fetch --unshallow`
  shows all three. All three carry the same commit time, so the order is
  their parentage, not their clocks. `METHOD.md`, `questions.jsonl` and
  `score.py` are identical between `10fd9a2d` and `9648d5c`
  (`git diff --stat 10fd9a2d 9648d5c -- <those three>` prints nothing).
  `9648d5c` added 115 lines to `run.py`: the `diagnose` step, the map-name
  check in `measure_overview` and the call that writes `diagnosis.json`; no
  line that answers or scores a question. After that, `METHOD.md` changed
  only by the appended, dated amendment on the tree (2026-12-08).
* No language model answered or judged any question, in either arm.
* **A second run was made on 2026-12-08, after product fixes merged.** It is
  reported in [Second run](#second-run-2026-12-08) at the end of this file.
  The first run's figures, from this section's heading to that one, are
  unchanged.
* **A third run was made on 2026-12-08**, after the overview and lookup fixes
  merged. It is reported in [Third run](#third-run-2026-12-08) after the second
  run's section, which is also kept unchanged.
* **A fourth run was made on 2026-12-27**, after the body terms and the names
  index merged. It is reported in [Fourth run](#fourth-run-2026-12-27), last.

**Outcome of the first run: three of the four bars the scorer applies are missed, and the
overview bar is missed too. Under the design, the layer stays off.** The token
bar is met, but the layer answered only 23 of the 60 design questions
correctly (the baseline answered 43).

## The bars

| bar | threshold | measured | verdict |
|---|---|---|---|
| explains: a gold section in the first three lines of docs-for or doc-search | at least 16 of 20 | **5 of 20** | **MISSED** |
| says: the section subcommand prints the gold lines with the right line numbers | at least 19 of 20 | **12 of 20** (line numbers right in all 12 printed answers) | **MISSED** |
| names: recall against the hand-built sets | at least 0.8 | **0.600** (60 of 100), precision 0.462 | **MISSED** |
| tokens per correct answer, layer / grep-and-read baseline | at most 0.6 | 856.7 / 8,302.5 = **0.103** | MET |
| overview: the map within 1,500 tokens | at most 1,500 | **1,764** tokens as `swarm-lookup overview` prints it (2 pages) | **MISSED** |
| overview: every community name a path that exists | all | **5 of 44** names from `overview --all` are not paths; 3 of the 20 names in the map are not paths | **MISSED** |
| edge precision per evidence kind | 0.98 (`link`, `link-anchor`, `code-path`, `code-symbol-id`), 0.85 (others) | 300 edges sampled in [`edge-sample.tsv`](edge-sample.tsv); **no person has judged them** | **neither met nor missed: needs a person's verdicts** |
| undocumented (no bar; reported on its own) | none | 0 of 6 (doc-search printed rows for all six) | no bar |

The scorer's own output is [`score-layer.txt`](score-layer.txt) (with
`--baseline`) and [`score-layer.json`](score-layer.json). The baseline's own
score is in [`score-baseline.txt`](score-baseline.txt).

### Both arms, by kind

| kind | layer correct | layer tokens | baseline correct | baseline tokens |
|---|---|---|---|---|
| explains | 5 / 20 | 6,245 | 3 / 20 | 204,196 |
| says | 12 / 20 | 7,393 | 20 / 20 | 6,626 |
| names | 6 / 20 (recall 0.600, precision 0.462) | 6,067 | 20 / 20 (recall 1.000, precision 1.000) | 146,185 |
| design kinds together | **23 / 60** | 19,705 | **43 / 60** | 357,007 |
| undocumented | 0 / 6 | 1,812 | 0 / 6 | 34,960 |

**The token bar is met for a reason that does not help the layer.** The
baseline reads whole sections and every grep hit, so it spends about 18 times
more tokens. But the layer gets far fewer answers right. The ratio says each
correct layer answer was cheap; it does not say the layer answers. Read the
token bar together with the three misses above, never on its own.

## Build of the markdown layer at the gold commit

| measure | value |
|---|---|
| extractor (`repo_index_extract.py --no-lsp`), whole tree | 45.3 s |
| writer (`repo_graph_shards.py write`: shards, context layers, markdown layer, overview) | 37.4 s |
| markdown layer alone (one `mine_markdown` call on the same tree and graph) | 7.4 s |
| markdown layer stored (gzip), in 481 blobs | 1,998,013 bytes (1.9 MiB) |
| markdown layer raw | 16,436,999 bytes (15.7 MiB): `doc_edges` 7.9 MB, `doc_out` 5.0 MB, `sections` 3.3 MB, `overview` 0.3 MB |
| whole graph, for scale | 268,081,974 raw bytes, 22,122,692 stored |
| overview rows stored | 2,701 (`markdown:overview:budget` dropped 59) |
| history the tree was indexed with | the gold commit's whole ancestry, 205 commits, not shallow |
| sections extracted / stored | 5,958 / **4,512** (1,446 cut by the writer) |
| edges extracted / stored in `doc_edges` | 28,817 / 28,649 (168 cut) |
| edges stored in `doc_out` | 19,095 (9,722 cut) |
| documents with sections in the index | 232 (283 Markdown files are tracked at the commit) |
| gold sections of the 60 design questions that are in the index | 68 of 100 |

Stored edges by evidence kind: `code-path` 8,149, `code-name` 6,140,
`code-basename` 3,851, `code-text` 3,077, `code-text-section` 2,444,
`code-qualname` 1,778, `code-symbol-id` 1,213, `link` 933, `link-anchor` 576,
`bare-path` 424, `code-relative` 64.

All figures are from [`build.json`](build.json). Times are wall clock in this
container, one run each.

**Why these differ from the 2026-12-07 figures.** The first run reported a
whole graph of 265,213,820 raw / 21,820,353 stored bytes, 2,513 overview rows,
39 rows dropped by the overview budget, 289,194 raw overview bytes and a
16,420,114-byte markdown layer. A review re-run in another clone got the
figures above. The cause: the writer's history and rules layers
(`repo_index_history.py`, a `git log` over the 90 days before the indexed
commit) feed the overview and the context shards, and `run.py` indexed a
`git worktree` of the running clone, which shares that clone's history. A
`--depth=1` clone (what `run.py` fetches when the gold commit is missing)
gives one commit; a deeper clone gives the window. So the build depended on
the clone, not on the gold commit. `run.py` now indexes a standalone clone of
the gold commit holding its whole ancestry and stops if that clone is shallow
([METHOD.md](METHOD.md), amendment of 2026-12-08). The section, edge and
`doc_out` rows, the answers and the map as printed (1,764 tokens; 1,497 in
its rows) did not change: the dropped overview rows were all past the map's
budget. Two runs on 2026-12-08 from fresh clones printed the same build
figures, and they equal the review's re-run.

## The misses, and their likely causes in the product

Each cause was read from the index's own rows and the printed output by
`run.py`'s `diagnose` step ([`diagnosis.json`](diagnosis.json)). Every lookup and
its full output is in [`lookups.jsonl`](lookups.jsonl).

### Cause 1 (the largest): the writer's 1 MiB shard cap drops whole documents

`images/agent-runtime-indexer/repo-index/repo_graph_shards.py:1205-1222`
(`_markdown_layers`) keys `sections` by the document's directory and holds each
shard to `MAX_MARKDOWN_SHARD_BYTES` (1 MiB, line 357). It keeps rows in path
order and drops the rest, and a shard is never split. On this repository the
`sections/docs` shard lost 1,044 sections and `sections/docs/design` lost 402.
Of the 61 Markdown files directly in `docs/`, only the first 20 in path order
(up to `docs/concurrency.md`) have any section in the index. The `markdown`
block names each cut in `truncated`, but no reader warns about it:
`section` prints `unknown: no section of ... matches`, and doc-search simply
never ranks these documents. The same rule cut 9,722 rows from
`doc_out/docs` and `doc_out/docs/design`, and 168 from
`doc_edges/apps/swarm-api/swarm_api`.

It accounts for:

* **explains:** 12 of the 15 misses. The gold document has no section in the
  index: explains-03, 06, 07, 09, 11, 12, 13, 15, 16, 17, 18 and 19.
* **says:** 6 of the 8 misses. The same is true for says-04
  (`docs/git-tokens.md`), 05 (`docs/cost-control.md`), 15
  (`docs/working-in-this-repository.md`), 17 (`docs/disaster-recovery.md`), 19
  and 20 (`docs/multi-tenancy.md`).
* **names:** 6 of the 40 missed gold sections. These are in
  `docs/design/visual-qa-any-app.md`, `docs/design/workspace-secrets.md` (3) and
  `docs/workflows.md` (2).

How many of these questions the layer would answer without the cut was **not
measured**. Building shards any other way than the writer does would be a
hand-shaped index, and METHOD.md rules that out.

### Cause 2: partial paths and module-qualified names are never linked

The hand-built `names` sets count mentions such as `agent_worker/cf_access.py`,
`livegate/qatarget.py`, `swarm_api/publishtopr.py`, `livegate/tabs.py`,
`mergeslot.FirestoreMergeSlots.wake`, `secretrelease.GATE_SLOTS` and
`agent_worker/accountpool.py::AccountPoolMixin._lease_account`. The extractor
makes no edge from any of them:

* `repo_index_markdown.py:299-329` (`PathIndex.resolve`) resolves a mention
  only if it is a full tracked path, a directory, a path relative to the
  document, a dotted module (not in code spans, `modules=False` at line 907) or
  a unique basename with no `/`. A unique path suffix such as
  `livegate/qatarget.py` matches none of these rules.
* `repo_index_markdown.py:899-905`: `PATH::NAME` links only when `PATH` is the
  full tracked path.
* `repo_index_markdown.py:917-930`: a dotted name links only through the
  symbol table's qualified names. `module.Class.method` and `module.CONST`, as
  written here, found none.

This accounts for most of the 34 missed gold sections in indexed documents:
names-03, 04, 05, 06, 07, 11, 14, 16 and 17.

### Cause 3: names that are not one indexed symbol

* names-13 `transactional_snapshot` is not a symbol at the gold commit. The
  documents mention a proposed public name. `docs-for` answers `UNKNOWN`
  (exit 4), the documented answer for zero rows.
* names-19 `MAX_ORIGINS`: `docs-for` answers `UNKNOWN`. Its mentions are bare
  `code-name`s, and the extractor links a bare name only when exactly one
  symbol has it (`repo_index_markdown.py:927-930`); otherwise it only counts
  the name as ambiguous.

### Cause 4: docs-for on a file also lists sections that name a symbol in it

All 42 false `names` pointers come from this. Each is a row
`names \`<file>#<symbol>\`` with heuristic evidence: `code-name` (0.5) 38
times and `code-qualname` (0.75) 4 times. `lookup.py:296-298` (`_docs_for`)
keeps every edge whose target starts with `<file>#`. So a bare word such as
`create` or `run`, linked to some symbol of the file, lists its section as
naming the file. The worst cases are names-06 (25 false rows) and names-01
(9). This is why pooled precision is 0.462. Under the design's bar, a 0.5
`code-name` edge should not be shown at all until its kind's precision is
judged (see the edge section below).

### Cause 5: doc-search ranks only headings and leads

The remaining 3 `explains` misses (explains-02, 04 and 10) have their gold
section in the index. `doc-search` scores only the heading path and the
200-character lead (`lookup.py:1240-1279`, by design). Its first three rows
were neighbouring or unrelated sections:

* explains-04 got three other sections of the right runbook.
* explains-02 got `docs/architecture.md` "Admission (scheduler)" first.
* explains-10 got `docs/acceptance.md` three times.

### Cause 6: the section subcommand matches no heading without its number

says-18 asks for `'What is left behind'`. The heading is
`4. What is left behind`. `lookup.py:937-948` (`_match`) tries an exact match,
then a case-folded one, then a prefix of the heading. It never tries the
heading without its leading number, so it answers `unknown`. says-05 has the
same shape (`3. Spot is off, ...`), but its document is also cut (cause 1).

### The one miss that is the harness's method, not the product

says-13 names no section in quotes (`CONTRACT.md invariants: ...`). METHOD.md's
fallback asks `doc-search` with the question and takes the first row in
`CONTRACT.md`. The first three rows were all in
`docs/design/runner-sizes.md`, so no section was asked for. That is still a
layer answer (doc-search's ranking), but a different fixed fallback might have
found it.

### The overview

* **Size.** The map's own rows are 5,988 bytes, 1,497 tokens: the renderer
  keeps its budget (`markdown:overview:budget` dropped 59 rows to do so). As
  `swarm-lookup overview` prints it, the map does not fit one 4 KiB answer
  (`DOC_CAP`, `lookup.py`). The command prints it in two pages, and each page
  repeats the snapshot header and the repository-text frame. Together that is
  7,056 bytes, **1,764 tokens**. METHOD.md fixed the printed size as the
  measure, so the bar is missed. If only the stored rows counted, it would
  pass, by 3 tokens.
* **Names that are not paths.** The disambiguation rule adds ` (2)`, ` (3)`
  to a name that is already taken. It is in
  `repo_index_overview.py:84-87` and `contextpack/retrieve.py:640-668`, and its
  docstring says "the name stays a path a reader can check". The suffixed names
  are not paths. `--all` lists `apps/swarm-api/swarm_api/routes (2)`,
  `apps/swarm-api/swarm_api/schedtypes (2)` and `apps/swarm-ui/src (2)`, `(3)`
  and `(4)`. The map lists `routes (2)`, `routes (3)` and `schedtypes (2)`.
* **`overview --all` misses the four largest communities**, and so names the
  others differently from the map. The map says 48 communities; `--all` lists
  44. Missing are c0001 `apps/agent-worker/agent_worker` (120 files), c0005
  `apps/swarm-api/swarm_api/routes` (102), c0019 `apps/swarm-ui/src/voice` (159)
  and c0021 `apps/swarm-ui/src/charts` (131).
  * Likely cause: `_overview` (`lookup.py:1284-1307`) reads the `communities`
    layer through `_index`. `_index` counts a row too large for one 4 KiB page
    as `omitted` (`tools.py:369`, `ONE_ROW_OVER`) and drops it, and those four
    rows carry the longest file lists.
  * With those rows gone, `community_names` numbers the namesakes differently:
    the map's `routes (3)` (c0010) is `routes (2)` in `--all`, and the map's
    `routes (2)` (c0006) is plain `routes`. So `swarm-lookup overview` given a
    name the map prints can open a different page, or none.

### Latency (no bar; a product finding)

Median wall time of one `swarm-lookup` call on this snapshot was:

* `doc-search`: 46.7 s (28 calls, max 48.3 s);
* `docs-for`: 22.7 s (21 calls);
* `section`: 15.0 s (20 calls).

That is with four lookups at a time, in the 2026-12-08 run whose files are
committed (the 2026-12-07 run measured 36.1, 15.4 and 11.4 s; wall times vary
from run to run). On 2026-12-07 a single `doc-search` alone took 27-31 s, and
a profile of one `doc-search` showed:

* it asks the graph server for 978 pages of 4 KiB (`_all_rows` over every
  `sections` shard);
* each page runs `Freshness.observe`, one `git status` subprocess
  (`server.py:86`, then `freshness.py:224-229`);
* that is 24 of its 30 seconds.

The terse hooks' 2-second limit (`HOOK_SECONDS`) could never fit such an
answer.

## Edge precision: the sample for a person

[`edge-sample.tsv`](edge-sample.tsv) holds 300 edges drawn with seed `20261207`,
stratified by evidence kind as METHOD.md section 7 fixes:

* 28 each of `bare-path`, `code-basename` and `code-name`;
* 27 each of `code-path`, `code-qualname`, `code-relative`, `code-symbol-id`,
  `code-text`, `code-text-section`, `link` and `link-anchor`.

Each row gives the edge, its evidence kind, its confidence, its source and
target, and the source line's text at the gold commit. The `person_verdict`
column is empty.

**The design's edge bar needs a person's verdicts. It is NOT yet met or
missed.** No agent's reading of the edges was made. The `automated_check`
column is not a verdict: it records only whether the source line contains the
target's last path part or symbol name in plain text. That holds for all 273
sampled edges of the ten kinds other than `code-text-section`. For
`code-text-section` it holds for 0 of 27, because the check compares a heading
slug with code text, so it says nothing there. A literal match does not make
an edge right. Cause 4 above shows `code-name` edges that match literally and
are still wrong for the question asked.

## What the harness could not measure

* **Edge precision.** It needs the person's verdicts above.
* **The language-server pass.** The index was built with `--no-lsp`, because
  no language server is installed here. The markdown layer's symbol edges
  resolve against the extracted symbol ids, not the language-server edges, so
  the layer's rows should not depend on it. The code graph's call edges and
  the overview's "most called" figures do, and they were not measured with the
  pass on.
* **Build time in the indexer image.** The times above are this container's,
  on the repository's `.venv` interpreter. The indexer image's own
  interpreter, CPU limit and memory were not measured, and neither was the
  peak memory of the build.
* **The bars without the shard cut.** It is not known how many questions the
  layer would answer if the writer kept every section (see cause 1).
* **The online arm.** The design's per-workflow switch and A/B arm are not
  part of this offline lane.

## Reproducing

```bash
python3 benchmarks/document-layer/run.py            # about 10 minutes here
python3 benchmarks/document-layer/score.py score \
  --answers benchmarks/document-layer/answers-layer.jsonl \
  --baseline benchmarks/document-layer/answers-baseline.jsonl
```

`run.py` fetches the gold commit into the running clone if it lacks it
(`git fetch --depth=1`), for `score.py`. It indexes a standalone clone of the
gold commit with its whole ancestry under `$TMPDIR/doc-layer-bench/tree`
(objects from the running clone when that is complete, else from its
`origin`) and removes that directory at the end (`--keep` keeps it).

## Second run, 2026-12-08

* Product code: `main` at `47a9df4`. Since the first run, these changes have
  merged:
  * the shard writer splits an oversize markdown shard into `<key>#<n>` parts,
    where it used to drop rows;
  * the extractor links unique path suffixes, `PATH::NAME` members and
    qualified-name tails, each under an evidence kind of its own;
  * `swarm-lookup` shows only confident `docs-for` rows, matches numbered
    headings, lists every community in `overview --all`, prints the map's
    snapshot header once, and observes freshness once per lookup.
* **Not merged yet:** the change that gives overview communities real path
  names and tightens the map's budget. The two overview bars were expected to
  read as before. They do (see below).
* **Order of the commits.** `82503a4` adds the METHOD.md addendum "Second run"
  alone. `e46b330` then makes the one harness change it describes. `44be13e`
  holds the run's outputs. This section comes after all three.
* **The harness change, and why it was needed.** `overview --all` now names a
  community by its id when two communities share a page name, and puts the
  name in a `named '<name>' as N other…` note on that row. The first run's
  parser would have read the id as the page name. `run.py` now takes the name
  from the note when a row has one. No row at the gold commit had such a note:
  each of the 48 rows printed its own name. So in this run the change altered
  no figure. Nothing else in the harness changed: the lookup arguments, the
  paging, the pointer parsing and the scoring are the first run's.
* Command:
  `python3 benchmarks/document-layer/run.py --keep` (`--keep` only kept the
  scratch directory, so the shard parts could be measured afterwards). It ran
  once and took about 5 minutes. No language model answered or judged any
  question.
* The baseline arm's answers and score came out byte-identical to the first
  run's (`answers-baseline.jsonl` and `score-baseline.txt` did not change).

**Outcome: two of the four bars the scorer applies are now met (says and
tokens). Explains and names are still missed, and so are both overview bars.
The edge bar is still waiting for a person's verdicts. Under the design, the
layer stays off.**

### The bars, first run and second run

| bar | threshold | first run | second run | verdict now |
|---|---|---|---|---|
| explains: a gold section in the first three lines | at least 16 of 20 | 5 of 20 | **12 of 20** | **MISSED** |
| says: the gold lines with the right line numbers | at least 19 of 20 | 12 of 20 | **19 of 20** (line numbers right in all 19 printed answers; 0 mismatches) | MET |
| names: pooled recall, with its precision | recall at least 0.8, at the edge precision | 0.600 (36 of 60 gold sections), precision 0.462 | **0.367 (22 of 60)**, precision **1.000** (0 false pointers) | **MISSED** |
| tokens per correct answer, layer / grep-and-read baseline | at most 0.6 | 856.7 / 8,302.5 = 0.103 | 558.1 / 8,302.5 = **0.067** | MET |
| overview: the map within 1,500 tokens, as printed | at most 1,500 | 1,764 (2 pages) | **1,731** (2 pages, 6,924 bytes) | **MISSED** |
| overview: every community name a path that exists | all | 5 of 44 `--all` names, 3 of 20 map names are not paths | **6 of 48** `--all` names, **3 of 20** map names are not paths | **MISSED** |
| undocumented, on its own | no bar | 0 of 6 | 0 of 6 (doc-search printed 3 rows for each) | no bar |
| edge precision per evidence kind | 0.98 (`link`, `link-anchor`, `code-path`, `code-symbol-id`), 0.85 (others shown) | 300 edges sampled, not judged | **sample redrawn** (below), not judged | **neither met nor missed: needs a person's verdicts** |

**A correction to the first run's names figures.** The first run's table above
says "0.600 (60 of 100)", and its cause 1 and cause 2 count 40 and 34 missed
gold sections. The scorer's own figures are different. The 20 `names`
questions have **60** gold sections, not 100; 100 is the gold count of all 60
design questions. The first run found 36 and missed 24. The recall, 0.600, was
right. Every names count in this section comes from `score-layer.json`.

#### Both arms, by kind (second run)

| kind | layer correct | layer tokens | baseline correct | baseline tokens |
|---|---|---|---|---|
| explains | 12 / 20 | 5,872 | 3 / 20 | 204,196 |
| says | 19 / 20 | 9,962 | 20 / 20 | 6,626 |
| names | 3 / 20 (recall 0.367, precision 1.000) | 3,141 | 20 / 20 | 146,185 |
| design kinds together | **34 / 60** | 18,975 | **43 / 60** | 357,007 |
| undocumented | 0 / 6 | 1,784 | 0 / 6 | 34,960 |

The token bar is met for the same reason as before, and should again be read
together with the misses. The layer's correct answers are cheap, but it still
answers fewer questions than grep and reading (34 against 43).

### Build of the markdown layer (second run)

| measure | first run | second run |
|---|---|---|
| extractor, whole tree (`--no-lsp`) | 45.3 s | 50.2 s |
| writer | 37.4 s | 40.9 s |
| markdown layer alone (`mine_markdown`) | 7.4 s | 8.2 s |
| sections extracted / stored | 5,958 / 4,512 (1,446 cut) | 5,958 / **5,958** (none cut) |
| edges extracted / stored in `doc_edges` | 28,817 / 28,649 (168 cut) | 30,654 / **30,654** (none cut) |
| edges stored in `doc_out` | 19,095 (9,722 cut) | **30,654** (none cut) |
| rows the reader counted as omitted | not recorded | 0 sections, 0 edges |
| documents with sections in the index (283 Markdown files tracked) | 232 | **282** |
| gold sections of the 60 design questions in the index | 68 of 100 | **100 of 100** |
| markdown layer stored (gzip) / raw | 1,998,013 / 16,436,999 bytes, 481 blobs | 2,454,481 / 21,599,331 bytes, 495 blobs |
| raw, per layer | `doc_edges` 7.9 MB, `doc_out` 5.0 MB, `sections` 3.3 MB, `overview` 0.3 MB | `doc_edges` 8.5 MB, `doc_out` 8.5 MB, `sections` 4.4 MB, `overview` 0.3 MB |
| overview rows stored | 2,701 (`markdown:overview:budget` dropped 59) | 2,703 (`markdown:overview:budget` dropped 60) |
| whole graph, raw / stored | 268,081,974 / 22,122,692 bytes | 273,244,306 / 22,579,160 bytes |

**Shards split into parts.** No markdown row was cut. The 1 MiB cap
(`MAX_MARKDOWN_SHARD_BYTES`, `repo_graph_shards.py:361`) now splits five keys
into parts. These are raw sizes of each part's blob:

* `sections/docs`: `docs` 271,547 · `docs#2` 1,032,469 · `docs#3` 466,335
  bytes.
* `sections/docs/design`: `docs/design` 1,032,036 · `docs/design#2` 329,961.
* `doc_out/docs`: `docs` 497,738 · `#2` 999,722 · `#3` 1,001,984 · `#4`
  109,326.
* `doc_out/docs/design`: `docs/design` 1,027,513 · `#2` 1,018,542 · `#3`
  838,843.
* `doc_edges/apps/swarm-api/swarm_api`: the key 987,932 · `#2` 195,380.

Every other key is one blob under the cap. The largest unsplit blobs are
`doc_edges/docs/design` (820,008) and `doc_edges/docs` (719,231).

**The whole-graph ceiling dropped nothing.** `MAX_COMMIT_BYTES`
(`repo_graph_shards.py:274`, 256 MiB) is compared with the *stored* bytes,
22,579,160. None of the drop steps at `repo_graph_shards.py:1411-1444` ran.
The manifest's `truncated` names only:

* `symbol_test_map`, which is the extractor's own derived-map budget
  (`repo_index_extract.py:264`), not the ceiling;
* the markdown block's `markdown:overview:budget`, the renderer's map budget
  (60 rows).

**Stored edges by evidence kind** (first run in brackets):

| kind | edges |
|---|---|
| `code-path` | 8,149 (8,149) |
| `code-name` | 6,304 (6,140) |
| `code-basename` | 3,855 (3,851) |
| `code-text` | 3,077 (3,077) |
| `code-text-section` | 2,444 (2,444) |
| `code-qualname` | 1,778 (1,778) |
| **`code-path-suffix`** | **1,461 (new)** |
| `code-symbol-id` | 1,213 (1,213) |
| `link` | 933 (933) |
| `link-anchor` | 576 (576) |
| `bare-path` | 424 (424) |
| **`code-path-symbol`** | **376 (new)** |
| `code-relative` | 64 (64) |

The extractor's other new kind, `code-qualname-tail`, made **no** edge at the
gold commit.

Confidences as stored:

* `code-symbol-id` and most `code-path` (7,091): 0.95;
* `code-text`: 0.9;
* `code-relative`: 0.85;
* `bare-path`, `code-text-section` and 1,058 `code-path`: 0.8;
* `code-path-suffix`, `code-path-symbol` and `code-qualname`: 0.75;
* `code-basename` and `code-name`: 0.5.

### Lookup latency (no bar), beside the first run

| subcommand | first run, median (2026-12-08 files) | second run, median | second run, max | calls |
|---|---|---|---|---|
| `doc-search` | 46.7 s | **3.17 s** | 3.75 s | 28 |
| `docs-for` | 22.7 s | **1.46 s** | 3.03 s | 20 |
| `section` | 15.0 s | **1.99 s** | 2.18 s | 20 |

The run used four lookups at a time, as in the first run. The likely cause of
the drop is that freshness is now observed once per lookup, not once per page.
That was 24 of a `doc-search`'s 30 seconds in the first run's profile. The
second run did not profile a lookup. `doc-search` still takes longer than the
terse hooks' 2-second `HOOK_SECONDS`.

### Every question still missed, by cause

Each miss was read from [`diagnosis.json`](diagnosis.json) and
[`lookups.jsonl`](lookups.jsonl). For the `names` misses, the edge rows from
each missed gold section were also read back from the kept snapshot through
the worker reader (`lookup._all_rows` over `doc_edges`). That read was only
for diagnosis: no answer or score depends on it.

#### Cause A (new; the largest): docs-for hides the extractor's new links under its confidence gate

`_docs_for` (`apps/agent-worker/agent_worker/graphmcp/lookup.py:970-971`) keeps
only edges at `DOC_MIN_CONFIDENCE` or more, which is 0.8
(`apps/agent-worker/agent_worker/contextpack/retrieve.py:125`). Weaker edges
are counted on one line: `not shown: N weaker mentions (confidence under
0.8, a guess from a bare word)`. The extractor gives its new kinds 0.75
(`images/agent-runtime-indexer/repo-index/repo_index_markdown.py:211-223`):

* `code-path-suffix`;
* `code-path-symbol`;
* `code-qualname`;
* `code-qualname-tail`, which gets 0.6.

So every edge the first run's cause 2 asked for now exists, and none of them
is shown. The note's wording, "a guess from a bare word", is also wrong for a
`livegate/qatarget.py` path suffix.

This cause accounts for **28 of the 38 missed gold sections**, in 13
questions. By the kind of the hidden edge:

* `code-path-suffix` (0.75), 12 sections:
  * names-03: 3 sections;
  * names-04, 05, 06 and 07: 2 sections each;
  * names-11: 1 section.

  For example, names-03 printed 4 of its 8 sections and `not shown: 9 weaker
  mentions`.
* `code-basename` (0.5), 7 sections: names-01 (1), 03 (1), 08 (2), 11 (1) and
  12 (2).
* `code-qualname` (0.75), 4 sections: names-15 (1) and 16 (3).
* `code-name` (0.5), 5 sections: names-15 (2), 16 (1), 18 (1) and 20 (1).

**names-15, 18 and 20 were correct in the first run and are now wrong.**
Their gold edges are `code-name` or `code-qualname`, which used to be shown.
names-15 and 18 now answer `UNKNOWN` (exit 4) with only the `not shown` line.

The gate removed every false pointer, so precision went from 0.462 to 1.000.
It also removed true pointers, and recall fell from 0.600 to 0.367.

#### Cause B (first run's cause 3, now 9 sections): the name is not an indexed symbol

The extractor resolves a code-span name only against the graph's symbol ids
(`repo_index_markdown.py:996-1011`). Those ids hold functions, classes and
methods. No module-level constant or proposed name is among the graph's
106,848 symbols: there is no id ending `#GATE_SLOTS`, `#MAX_ORIGINS` or
`#transactional_snapshot`. So no edge is made, and `docs-for` answers
`UNKNOWN` (exit 4) with no `not shown` line.

* names-13 `transactional_snapshot`: 4 sections. A proposed name, as in the
  first run.
* names-17 `GATE_SLOTS`: 2 sections. Written `secretrelease.GATE_SLOTS`. It is
  a constant at `secretrelease.py:107`, not a symbol, so the new
  qualified-name tail rule has nothing to match.
* names-19 `MAX_ORIGINS`: 2 sections. A constant in two files. **This corrects
  the first run's cause 3**, which said the name was ambiguous between
  symbols. It is not a symbol at all.
* names-11: 1 section. `docs/design/live-browser.md:1058` names `tabs.py` in
  plain prose, outside a code span. That section has no edge to the file.

#### Cause C (new): docs-for on a class does not count edges to its members

names-14 asks `docs-for AccountPoolMixin`. The symbol resolves to
`accountpool.py#AccountPoolMixin`. With a `#` in the target, `_docs_for` keeps
only edges whose target is exactly that symbol (`lookup.py:961-964`).

The gold section (`docs/BUILD_PROMPT_V2.md:424`) has two `code-symbol-id` edges
at 0.95, to `AccountPoolMixin._lease_account` and
`AccountPoolMixin._account_credential_env`. Neither is counted, and the answer
is `UNKNOWN` (exit 4).

The same rule would still hide 2 of names-16's sections, whose edges go to
`FirestoreMergeSlots.wake`, even if cause A were removed.

This cause accounts for 1 section here, and 2 more sit behind cause A.

#### Cause D (first run's cause 5, now 8 questions): doc-search ranks headings and leads only

`_doc_search` (`lookup.py:1356-1395`) runs BM25 over each section's heading
path and 200-character lead, and nothing else (line 1364). Every gold section
is now in the index, so all 8 `explains` misses are ranking misses:

* **explains-02, 04 and 10** were missed in the first run too. Their gold
  section is not on the first page of 16 to 18 rows. In explains-02, a newly
  indexed `docs/design/workflow-pause.md` section now ranks above the first
  run's first row.
  explains-04 got three sections of the quota documents. explains-10 got
  `docs/acceptance.md` three times again.
* **explains-08 regressed.** It was correct in the first run, with the gold at
  rank 2. Sections of `docs/gke-dispatch-403.md` are now indexed and take
  ranks 1 and 2 ("The 403 that means 404 … Kubernetes authorises before it
  resolves"). Those sections were cut in the first run. The gold is now at
  rank 4.
* **explains-12, 13, 17 and 19.** The gold document was cut in the first run
  and is now indexed, but it does not rank in the first three:
  * explains-19's gold, `docs/waiting.md` "Where it is served", is at rank 5.
    The first three rows are other sections of the same document;
  * explains-12, 13 and 17 are not on the first page (13 to 15 rows), behind
    sections that repeat the question's words in their headings.

The ranks were read from one diagnostic `doc-search` per question with
`--limit 40` (one 4 KiB page). They were not used in any answer.

#### The one says miss: the harness's fixed fallback (unchanged)

says-13 still names no section in quotes. METHOD.md's fallback asks
`doc-search` with the whole question, and all three first rows are in
`docs/design/runner-sizes.md` ("FROZEN CONTRACT: change requests > RS-1 …").
No `CONTRACT.md` section is on the first page, so no section was asked for.

### First-run causes: gone, and remaining

| first-run cause | now | questions recovered |
|---|---|---|
| 1. the 1 MiB shard cap dropped whole documents | **gone**: no row cut, 100 of 100 gold sections indexed | **14**: explains-03, 06, 07, 09, 11, 15, 16, 18 (8); says-04, 05, 15, 17, 19, 20 (6; says-05 also needed cause 6). Its other 4 explains questions (12, 13, 17, 19) are now ranking misses (cause D). Its 6 names sections are indexed and still missed (causes A and B). |
| 2. partial paths and qualified names never linked | **gone in the extractor** (1,461 `code-path-suffix` and 376 `code-path-symbol` edges). **Replaced by cause A**: `docs-for` hides those edges. | 0 questions |
| 3. names that are not one indexed symbol | **remains** (cause B), now also names-17 | 0 |
| 4. docs-for on a file lists sections that name a symbol in it | **gone**: 42 false pointers became 0, precision 1.000. It was removed by the same gate that causes A. | 0 questions directly. 3 correct names answers were lost (names-15, 18, 20). |
| 5. doc-search ranks only headings and leads | **remains** (cause D), now 8 questions (explains-08 regressed) | 0 |
| 6. section did not match a numbered heading | **gone** | **2**: says-18, and says-05 together with cause 1 |
| harness fallback for says-13 | remains | 0 |
| overview `--all` missed the four largest communities | **gone**: `--all` lists all 48, and the map and `--all` agree on every name and id | (an overview check, not a question) |
| overview: ` (2)` names are not paths | **remains** (fix not merged) | — |
| overview: the printed map is over 1,500 tokens | **remains** (fix not merged) | — |

Net: the design questions answered went from 23 to 34. That is 15 recovered
(8 explains, 7 says) and 4 lost: explains-08, and names-15, 18 and 20 to the
gate. names-02, 09 and 10 stayed correct.

### The overview (second run)

As the brief expected, both bars read as before:

* **Size.** `swarm-lookup overview` printed the map in two pages, 6,924 bytes,
  **1,731 tokens**. That is 33 fewer than the first run, because the second
  page no longer repeats the snapshot header. The map's own rows are 5,969
  bytes (1,493 tokens), within the renderer's budget, but the printed answer
  still does not fit one 4 KiB page (`DOC_CAP`, `lookup.py:158`).
* **Names.** `overview --all` lists **48** communities. That is every one: the
  first run's four missing rows are back. The map's heading says 48 as well,
  and the map and `--all` now give each id the same name.
* **Names that are not paths.** Six of the 48 `--all` names are not paths:
  * `apps/swarm-api/swarm_api/routes (2)` and `routes (3)`;
  * `apps/swarm-api/swarm_api/schedtypes (2)`;
  * `apps/swarm-ui/src (2)`, `(3)` and `(4)`.

  Three of them are in the map: the `routes` and `schedtypes` names. The
  ` (n)` suffix is still added at `repo_index_overview.py:259-260` and
  `contextpack/retrieve.py:666-667`. The count went from 5 to 6 because the
  first run's `--all` was missing c0005 (`routes`), and its namesakes were
  numbered without it.

### Edge precision (second run): the sample must be redrawn, and was

The first run's [`edge-sample.tsv`](edge-sample.tsv) was drawn from 11
evidence kinds. The extractor now makes two more, `code-path-suffix` and
`code-path-symbol`, and the `code-name` and `code-basename` populations
changed (6,140 → 6,304 and 3,851 → 3,855). METHOD.md section 7 splits 300
evenly over the kinds present, so the old sample is no longer drawn from the
same edges.

`run.py` redrew the sample from this run's 30,654 edges with the same seed
(`20261207`) and the same rule:

* 24 of `bare-path`, the remainder going to the first kind in sorted order;
* 23 each of the other 12 kinds, including the two new ones.

It is committed in `44be13e` with the `person_verdict` column empty, checked:
0 of 300 rows have a verdict. **Any verdicts given on the first run's sample
do not carry over.** None had been given.

The bar stays **neither met nor missed** until a person judges the new
sample. The design applies the 0.85 bar to every kind shown in the pack. The
pack now shows only kinds at 0.8 or more, so `code-path-suffix`,
`code-path-symbol`, `code-qualname`, `code-basename` and `code-name` are kept
out until their judged precision justifies raising them. Their judgement
decides whether cause A can be lifted.

### Conclusion the design draws (second run)

**The layer stays off.** Four bars block it:

* **explains: 12 of 20**, against 16. Cause D: doc-search ranks headings and
  leads only.
* **names: recall 0.367**, against 0.8. Mainly cause A: the confidence gate
  hides the new edge kinds. Then causes B and C.
* **overview, size: 1,731 tokens**, against 1,500. Its fix is not merged.
* **overview, names: 6 of 48 not paths.** Its fix is not merged.

Edge precision is also unjudged. Even with every other bar met, the layer
could not be switched on until a person fills `person_verdict` in the redrawn
sample.

says (19 of 20) and tokens (0.067) are met.

### What this run did not verify

* Edge precision: it needs a person.
* The language-server pass, build time in the indexer image, and peak memory,
  as in the first run.
* Whether lowering the gate, or raising the new kinds' confidence, would bring
  names recall over 0.8. Changing either is a product decision that depends on
  the edge verdicts. It was not tried, because tuning so that a bar passes is
  ruled out.
* The run was made once, not three times as the first run was. Its answers
  were not checked for repeatability against a second run.

## Third run, 2026-12-08

* Product code: `main` at `61bc233`. Since the second run (`47a9df4`), these
  product changes have merged:
  * `9b00de8`: overview communities that share a directory are named by a
    tracked path, and the map's budget counts the map as it is printed
    (`repo_index_overview.py`, `contextpack/retrieve.py`);
  * `61bc233`: `doc-search` ranks by BM25F over weighted fields with at most
    three sections of one document among the first ten rows; `docs-for` on a
    class counts edges to its members and finds a document's sections by
    seeking in the `sections` shard; the hidden-rows line names each hidden
    edge's evidence kind (`lookup.py`).
  * The extractor (`repo_index_markdown.py`) and the shard writer did not
    change: `git diff --stat 47a9df4 61bc233` names neither.
* **No harness change was forced, so neither METHOD.md nor `run.py` changed.**
  Every format, exit code and argument the harness reads was checked against
  `lookup.py` at `61bc233`:
  * the `PATH:FIRST-LAST  …` rows, the `cut N of M; next page:` trailer and
    the `  score ` separator in `doc-search` rows are unchanged;
  * `doc-search --limit 3`, `section DOC.md NAME`, `docs-for SUBJECT` and
    `docs-for PATH#NAME` are still accepted. No subcommand gained an option
    (`git diff 47a9df4 61bc233 -- …/lookup.py` adds no `add_argument`). The
    "seek a document's sections" is internal to `docs-for`: it changes how
    the rows are read, not what an agent asks;
  * exit 3 (ambiguous) and exit 4 (unknown) mean what they meant;
  * the reworded hidden-rows line (`not shown: N weaker mentions under
    confidence 0.8: 13 code-name, …`, `lookup.py:197`) is still not a
    `PATH:N` row. It is counted in `output_bytes`, as before;
  * `overview --all` now opens a row by its id, with no `named '<name>'` note,
    when the redaction rules withhold the name (`lookup.py:1679-1686`). The
    harness would read such an id as the page name. At the gold commit no row
    was opened by its id: all 48 rows printed their name. So nothing changed
    in what the harness reads.
* **Order of the commits.** `4b583e0` holds the run's outputs. This section
  comes after it. There is no METHOD.md addendum and no harness commit,
  because nothing forced one.
* Command: `timeout 1800 python3 benchmarks/document-layer/run.py --keep`. It
  exited 0 in about 5 minutes. `--keep` only kept the scratch directory, so
  the misses could be diagnosed from the same index afterwards. No language
  model answered or judged any question.
* `answers-baseline.jsonl`, `score-baseline.txt` and `edge-sample.tsv` came
  out byte-identical to the second run's.

**Outcome: four of the six measured bars are met: says, tokens, and now both
overview bars. Explains (11 of 20) and names (recall 0.383) are still missed,
and the edge bar still waits for a person's verdicts. Under the design, the
layer stays off.**

### The bars, three runs

| bar | threshold | first run | second run | third run | verdict now |
|---|---|---|---|---|---|
| explains: a gold section in the first three lines | at least 16 of 20 | 5 of 20 | 12 of 20 | **11 of 20** | **MISSED** |
| says: the gold lines with the right line numbers | at least 19 of 20 | 12 of 20 | 19 of 20 | **19 of 20** (0 line-number mismatches in the 19 printed answers) | MET |
| names: pooled recall, with its precision | recall at least 0.8, at the edge precision | 0.600 (36 of 60), precision 0.462 | 0.367 (22 of 60), precision 1.000 | **0.383 (23 of 60)**, precision **1.000** (0 false pointers); macro recall 0.400 | **MISSED** |
| tokens per correct answer, layer / grep-and-read baseline | at most 0.6 | 856.7 / 8,302.5 = 0.103 | 558.1 / 8,302.5 = 0.067 | **574.1 / 8,302.5 = 0.069** | MET |
| overview: the map within 1,500 tokens, as printed | at most 1,500 | 1,764 (2 pages) | 1,731 (2 pages) | **1,481** (2 pages, 5,923 bytes) | **MET**, with the map cut to 16 of 48 communities |
| overview: every community name a path that exists | all | 5 of 44 `--all` names, 3 of 20 map names not paths | 6 of 48, 3 of 20 not paths | **0 of 48** `--all` names, **0 of 16** map names not paths | **MET** |
| undocumented, on its own | no bar | 0 of 6 | 0 of 6 | 0 of 6 (doc-search printed 3 rows for each, 18 false pointers) | no bar |
| edge precision per evidence kind | 0.98 (`link`, `link-anchor`, `code-path`, `code-symbol-id`), 0.85 (others shown) | 300 sampled, not judged | redrawn, not judged | **same sample, still current** (below), 0 of 300 judged | **neither met nor missed: needs a person's verdicts** |

#### Both arms, by kind (third run)

| kind | layer correct | layer tokens | baseline correct | baseline tokens |
|---|---|---|---|---|
| explains | 11 / 20 | 6,331 | 3 / 20 | 204,196 |
| says | 19 / 20 | 9,967 | 20 / 20 | 6,626 |
| names | 4 / 20 (recall 0.383, precision 1.000) | 3,221 | 20 / 20 | 146,185 |
| design kinds together | **34 / 60** | 19,519 | **43 / 60** | 357,007 |
| undocumented | 0 / 6 | 1,870 | 0 / 6 | 34,960 |

The layer still answers fewer design questions than grep and reading (34
against 43). Its correct answers stay cheap, which is why the token bar is met.

### Build of the markdown layer and lookup latency, three runs

| measure | first run | second run | third run |
|---|---|---|---|
| extractor, whole tree (`--no-lsp`) | 45.3 s | 50.2 s | 43.0 s |
| writer | 37.4 s | 40.9 s | 38.0 s |
| markdown layer alone (`mine_markdown`) | 7.4 s | 8.2 s | 7.46 s |
| sections extracted / stored | 5,958 / 4,512 | 5,958 / 5,958 | 5,958 / 5,958 |
| edges stored in `doc_edges` / omitted by the reader | 28,649 / not recorded | 30,654 / 0 | 30,654 / 0 |
| documents with sections in the index (of 283) | 232 | 282 | 282 |
| gold sections of the 60 design questions in the index | 68 of 100 | 100 of 100 | 100 of 100 |
| markdown layer stored (gzip) / raw | 1,998,013 / 16,436,999 bytes, 481 blobs | 2,454,481 / 21,599,331 bytes, 495 blobs | 2,454,428 / 21,598,874 bytes, 495 blobs |
| overview rows stored (`markdown:overview:budget` dropped) | 2,701 (59) | 2,703 (60) | 2,699 (64) |
| whole graph, raw / stored | 268,081,974 / 22,122,692 bytes | 273,244,306 / 22,579,160 bytes | 273,243,849 / 22,579,107 bytes |
| `doc-search` latency, median (max), calls | 46.7 s | 3.17 s (3.75 s), 28 | **3.80 s (5.74 s)**, 28 |
| `docs-for` latency, median (max), calls | 22.7 s | 1.46 s (3.03 s), 20 | **1.42 s (2.25 s)**, 20 |
| `section` latency, median (max), calls | 15.0 s | 1.99 s (2.18 s), 20 | **2.32 s (2.50 s)**, 20 |

Edges by evidence kind are the second run's, kind for kind (13 kinds, 30,654
in all). Only the overview layer's bytes moved, by the renderer's change. The
run used four lookups at a time, as before. `doc-search` is 0.6 s slower at
the median than in the second run. The likely cause is the new ranking, which
tokenizes three more fields per matching row (`lookup.py:1554-1610`). It was
not profiled. It is still over the terse hooks' 2-second `HOOK_SECONDS`.

### Every question still missed, by cause

Each miss was read from [`diagnosis.json`](diagnosis.json) and
[`lookups.jsonl`](lookups.jsonl). Two diagnostic reads of the kept index were
also made. No answer or score depends on them:

* every `doc_edges` and `sections` row, read through the worker reader
  (`lookup._all_rows`), to see each missed gold section's edges to the
  subject;
* one `doc-search QUESTION --limit 40` per missed `explains` question (one
  4 KiB page, 11 to 16 rows), to find the gold's rank.

What each missed `names` question printed: its exit code, how many of its
gold sections it printed (none of its rows was false), and its `not shown`
line, by evidence kind. The causes below explain the missing sections.

| question | subject | exit | gold sections printed | `not shown` line |
|---|---|---|---|---|
| names-01 | `accountpool.py` | 0 | 1 of 2 | 13 code-name, 1 code-basename |
| names-03 | `qatarget.py` | 0 | 4 of 8 | 4 code-qualname, 3 code-path-suffix, 1 code-basename, 1 code-name |
| names-04 | `cf_access.py` | 0 | 1 of 3 | 2 code-path-suffix |
| names-05 | `cfaccess.py` | 0 | 1 of 3 | 2 code-path-suffix |
| names-06 | `publishpr.py` | 0 | 1 of 3 | 46 code-name, 2 code-path-suffix |
| names-07 | `publishtopr.py` | 0 | 2 of 4 | 2 code-path-suffix, 1 code-qualname |
| names-08 | `aimd.py` | 0 | 1 of 3 | 2 code-basename, 1 code-qualname |
| names-11 | `tabs.py` | 4 | 0 of 3 | 2 code-path-suffix, 1 code-basename, 1 code-path-symbol |
| names-12 | `pluginconfig.py` | 0 | 2 of 4 | 4 code-name, 2 code-basename |
| names-13 | `transactional_snapshot` | 4 | 0 of 4 | none |
| names-15 | `RemoteMergeSlots` | 4 | 0 of 3 | 2 code-name, 1 code-qualname |
| names-16 | `mergeslot.py::FirestoreMergeSlots` | 4 | 0 of 4 | 3 code-qualname, 1 code-name |
| names-17 | `GATE_SLOTS` | 4 | 0 of 2 | none |
| names-18 | `is_challenge_host` | 4 | 0 of 1 | 1 code-name |
| names-19 | `MAX_ORIGINS` | 4 | 0 of 2 | none |
| names-20 | `credential_env_from_account` | 0 | 2 of 3 | 1 code-name |

#### Cause A (remains; the largest): docs-for hides edges under its confidence gate

`_docs_for` keeps only edges at `DOC_MIN_CONFIDENCE` or more
(`lookup.py:1095-1096`; 0.8 at `contextpack/retrieve.py:125`). The extractor
gives these kinds less than that (`repo_index_markdown.py:211-223`):
`code-path-suffix`, `code-path-symbol` and `code-qualname` get 0.75,
`code-qualname-tail` gets 0.6, and `code-basename` and `code-name` get 0.5.
The hidden edges are now counted by kind on the `not shown` line. For example,
names-03 printed 4 of its 8 sections and `not shown: 9 weaker mentions under
confidence 0.8: 4 code-qualname, 3 code-path-suffix, 1 code-basename, 1
code-name`. They are still not shown.

The second run's figures hold: **28 of the 37 missed gold sections, in 13
questions.** By the kind of the hidden edge from each missed section:

* `code-path-suffix` (0.75), 12 sections:
  * names-03: 3 sections;
  * names-04, 05, 06 and 07: 2 sections each;
  * names-11: 1 section.
* `code-basename` (0.5), 7 sections: names-01 (1), 03 (1), 08 (2), 11 (1) and
  12 (2).
* `code-qualname` (0.75), 4 sections:
  * names-15: 1 section;
  * names-16: 3 sections. Two of them link `FirestoreMergeSlots.wake`. Since
    `61bc233`, those member edges are counted for the class, so the second
    run's cause C no longer hides them. The gate still does.
* `code-name` (0.5), 5 sections: names-15 (2), 16 (1), 18 (1) and 20 (1).
  names-15 and 18 still answer `UNKNOWN` (exit 4) with only the `not shown`
  line.

#### Cause B (remains, unchanged): the name is not an indexed symbol

9 sections, in 4 questions. The extractor resolves a code-span name only
against the graph's symbol names (`repo_index_markdown.py:996-1011`). Module
constants and proposed names are not symbols, so no edge is made and
`docs-for` answers `UNKNOWN` (exit 4) with no `not shown` line:

* names-13 `transactional_snapshot`: 4 sections;
* names-17 `GATE_SLOTS`: 2 sections;
* names-19 `MAX_ORIGINS`: 2 sections;
* names-11: 1 section (`docs/design/live-browser.md:1058`), where `tabs.py`
  is named in plain prose. It has no edge to the file.

#### Cause D (remains; now 9 questions): doc-search ranks headings, leads and paths, not bodies

`_doc_rank` (`lookup.py:1554`) now scores four fields per section: its own
heading, the headings above it, its 200-character lead, and the document's
path and title (`lookup.py:1584-1586`, weights at `lookup.py:1536`). It still
reads no body text. Every gold section is indexed, so all 9 `explains` misses
are ranking misses. The gold's rank on the first page:

* **Not on the first page.**
  * explains-02 (14 rows). The first row is again
    `docs/design/workflow-pause.md` "P2. Scheduler".
  * explains-04 (16 rows). The first row is the same runbook's "Why the target
    is low, and why it stays low", ahead of the gold "Do it" section.
  * explains-10 (15 rows). The first three rows are again `docs/acceptance.md`
    and `docs/lane-queue.md`.
  * explains-12 (12 rows). Three `docs/design/user-profile.md` sections and a
    contract request.
  * explains-13 (14 rows). `docs/checkpointing.md` "The lease while a
    checkpoint is written" is first.
  * explains-17 (12 rows). `docs/cost-control.md` "8. Costly mistakes" is
    first: the right document, the wrong section (the gold is "5. Timeouts
    are a cost control").
* **On the page, below the first three.**
  * explains-08, rank 9; it was rank 4 in the second run. The two
    `docs/gke-dispatch-403.md` sections and `kubernetes/README.md` still lead.
  * explains-19, rank 13; it was rank 5. `docs/waiting.md`'s first three
    sections fill rows 1 to 3. The per-document limit
    (`DOC_FIRST_PER_DOCUMENT` = 3, `lookup.py:1550`) then pushes the
    document's fourth section, the gold "Where it is served", past the first
    ten rows (`DOC_DIVERSE_ROWS`, `lookup.py:1551`).
  * **explains-16, rank 6: right in the second run, wrong now.** The question
    asks why "scripts pick a kubectl binary by checking fixed locations".
    Rows 1 to 3 are `docs/runbooks/typesafe-egress.md` "Checking one
    cluster by hand", an audit section headed `scripts/configure-kubectl.sh:66`, and
    `kubernetes/README.md`. Each holds "kubectl" together with "scripts" or
    "checking" in its heading or lead (the first row's lead names
    `kubectl_bin` in `scripts/lib/common.sh`). The gold `docs/versions.md`
    "2. kubectl: why it is resolved explicitly" matches fewer of the
    question's words in its heading and lead. The likely cause is the new path field and the square-root
    coverage scaling (`DOC_COVERAGE`, `lookup.py:1545`), which both favour
    rows that match more of the question's words.

#### The one says miss: the harness's fixed fallback (unchanged)

says-13 names no section in quotes. METHOD.md's fallback asks `doc-search`
with the whole question. Its first three rows are a
`docs/contract-change-requests.md` request and two
`docs/design/runner-sizes.md` sections. No `CONTRACT.md` row is on the first
page, so no section was asked for.

### Second-run causes: gone, and remaining

| second-run cause | now | questions recovered |
|---|---|---|
| A. docs-for's confidence gate hides the new edge kinds | **remains**, 28 sections in 13 questions (now named per kind on the `not shown` line) | 0 |
| B. the name is not an indexed symbol | **remains**, 9 sections in 4 questions | 0 |
| C. docs-for on a class does not count its members' edges | **gone** (`61bc233`) | **1**: names-14 (`AccountPoolMixin`, through `code-symbol-id` edges to two of its methods). names-16's two member sections are now counted, but they are still hidden by cause A. |
| D. doc-search ranks headings and leads only | **remains** under the new ranking, 9 questions | 0. explains-16 was lost. explains-08 fell from rank 4 to 9, and explains-19 from 5 to 13. |
| says-13: the harness's fixed fallback | remains | 0 |
| overview: ` (n)` names are not paths | **gone** (`9b00de8`): every `--all` and map name is a tracked path | (an overview bar) |
| overview: the printed map is over 1,500 tokens | **gone** (`9b00de8`): 1,481 tokens as printed | (an overview bar) |

**Right in the second run and wrong now:** explains-16 only.
**Wrong in the second run and right now:** names-14 only. Net: 34 design
questions, as before.

### The overview (third run)

* **Size: met.** `swarm-lookup overview` printed the map in two pages, 5,923
  bytes, **1,481 tokens**. The renderer's last line says what it cut to stay
  within 1,500 tokens: "communities 32, entry points 9, house rules 3". So
  the map now shows 16 of 48 communities (20 before), 1 of its 1,000 entry
  points and routes, and none of its 3 house rules. That fits the bar, but it is a smaller map.
  The answer is still two pages because the 4 KiB page cap
  (`DOC_CAP`, `lookup.py:161`) is under the map's size.
* **Names: met.** `overview --all` lists 48 communities. Every name is a
  tracked path at the gold commit, and so is every one of the map's 16. The
  map and `--all` agree on every id and name. A namesake is now named by a
  tracked file in its community. For example, the 102-file `routes`
  community is `apps/swarm-api/swarm_api/accountholds.py`, and a 68-file one
  is `apps/swarm-api/swarm_api/__init__.py`. Each is a path that exists, as
  the bar asks. Whether such a name tells an agent what is in a 100-file
  community is not something the bar measures.

### Edge precision (third run): the committed sample is still current

The extractor did not change between the second run and this one. This run
read back the same 30,654 edges, with the same count in each of the 13
evidence kinds. `run.py` drew the sample again with the same seed
(`20261207`) and the same rule. The result, `edge-sample.tsv`, is
byte-identical to the file committed for the second run. So **the committed
sample is drawn from the current edge population and was not redrawn.** Its
`person_verdict` column is empty: 0 of 300 rows are judged.

Verdicts on an older sample do not carry over. That means the first run's
sample, which was drawn from 11 kinds before the extractor added
`code-path-suffix` and `code-path-symbol`. None were ever given. The bar stays
**neither met nor missed** until a person judges this sample. Those verdicts
on `code-path-suffix`, `code-path-symbol`, `code-qualname`, `code-basename`
and `code-name` also decide whether cause A can be lifted.

### A different way to ask, not measured

No subcommand gained an option, so METHOD.md's fixed mapping stays valid and
was run as written. Two other ways an agent might ask were not measured,
because switching to either would change the method after seeing the results:

* **explains: a few key words instead of the whole question.** An agent might
  pass `doc-search` a few key words. The whole question carries words like
  "scripts" and "checking" that now count in the coverage share and can match
  the new path field. In explains-16 they likely lifted three other rows above
  the gold.
* **says-13: `section CONTRACT.md` with a heading picked from the document's
  outline.** An agent with no quoted name might list the document's headings
  and pick one, rather than `doc-search`. The fixed fallback cannot do that
  without a judgement.

### Conclusion the design draws (third run)

**The layer stays off.** Three bars block it:

* **explains: 11 of 20**, against 16. Cause D: doc-search's ranking reads no
  section body. The re-judged ranking recovered no benchmark question and lost
  one (explains-16).
* **names: recall 0.383 (23 of 60)**, against 0.8, at precision 1.000. Cause
  A: the confidence gate hides 28 of the 37 missed sections. Cause B accounts
  for the other 9: names that are not indexed symbols.
* **edge precision: not judged.** Even with every other bar met, the layer
  could not be switched on until a person fills `person_verdict` in
  `edge-sample.tsv`.

Met: says (19 of 20), tokens (0.069), overview size (1,481 tokens) and
overview names (0 of 48 not paths).

### What this run did not verify

* Edge precision: it needs a person.
* The language-server pass, build time in the indexer image, and peak memory,
  as in the earlier runs.
* Whether lowering the gate, or raising the new kinds' confidence, would bring
  names recall over 0.8. It was not tried: that is a product decision that
  depends on the edge verdicts, and tuning so a bar passes is ruled out.
* The run was made once. Its answers were not checked for repeatability
  against a second run of this commit.
* A withheld community name in `overview --all`. It did not occur at the gold
  commit, so the harness's reading of such a row was not exercised.
* Why `doc-search` became slower: not profiled.

## Fourth run, 2026-12-27

* Product code: `main` at `c5caf10` and this branch's three fixes to what the
  Markdown indexer refuses to store. Since the third run (`61bc233`):
  * `d6c6e43`: each section's distinctive body terms are stored, and
    `doc-search` ranks with them as a fifth field;
  * `c5caf10`: the names that inline code holds and no symbol answers to are
    stored, and `docs-for` falls back to them as labelled text matches;
  * this branch: a key block is the whole document's, not one section's, the
    keyword pattern accepts two more spellings, and it is also read on a line
    as written, so a keyword in inline code counts
    ([the repository index design](../../docs/repo-index.md), "What a credential
    keyword covers"). No tracked Markdown file on this branch holds a key block.
* **The harness changed in three places, fixed in METHOD.md first** ("Fourth
  run"). In this branch's history `METHOD.md` is `958cc2c`, `run.py` is
  `cd09a88`, and the results come after both. The changes keep the edge
  verdicts on a re-run, count the bytes of the two new layers and label a
  false text-match row. None asks, answers or scores a question.
* **Run twice, one after the other, and the answers files were byte-identical**:
  `answers-layer.jsonl` and `answers-baseline.jsonl`. So were the three score
  files, `diagnosis.json` and `edge-sample.tsv`. `lookups.jsonl` differs only in
  its `seconds`, and `build.json` only in timings. The committed files are the
  second run's. It was given `--keep`, only so the diagnosis below could read
  the index.
* Nothing in the indexer, the lookup or the harness was tuned to a score.

### The bars, four runs

| bar | threshold | first | second | third | fourth run | verdict now |
|---|---|---|---|---|---|---|
| explains: a gold section in the first three lines | at least 16 of 20 | 5 | 12 | 11 | **14 of 20** | **MISSED** |
| says: the gold lines with the right line numbers | at least 19 of 20 | 12 | 19 | 19 | **19 of 20** | MET |
| names: pooled recall, with its precision | recall at least 0.8, at the edge precision | 0.600, precision 0.462 | 0.367, precision 1.000 | 0.383, precision 1.000 | **0.517 (31 of 60)**, precision **1.000** (0 false pointers); macro recall 0.550 | **MISSED** |
| tokens per correct answer, layer / baseline | at most 0.6 | 0.103 | 0.067 | 0.069 | 493.8 / 8,302.5 = **0.059** | MET |
| overview: the map within 1,500 tokens, as printed | at most 1,500 | 1,764 | 1,731 | 1,481 | **1,481** (2 pages, 5,923 bytes) | MET, with the map cut to **16 of 48 communities** |
| overview: every community name a path that exists | all | 5 of 44 not | 6 of 48 not | 0 of 48 not | **0 of 48** not, 0 of the map's 16 not | MET |
| undocumented, on its own | no bar | 0 of 6 | 0 of 6 | 0 of 6 | 0 of 6 (18 false pointers) | no bar |
| edge precision per evidence kind | 0.98 (`link`, `link-anchor`, `code-path`, `code-symbol-id`), 0.85 (others shown) | not judged | not judged | not judged | agent's reading 293 of 300, **awaiting the person's audit** | **neither met nor missed** |

#### Both arms, by kind (fourth run)

| kind | layer correct | layer tokens | baseline correct | baseline tokens |
|---|---|---|---|---|
| explains | 14 / 20 | 6,071 | 3 / 20 | 204,196 |
| says | 19 / 20 | 9,991 | 20 / 20 | 6,626 |
| names | 7 / 20 (recall 0.517, precision 1.000) | 3,688 | 20 / 20 | 146,185 |
| design kinds together | **40 / 60** | 19,750 | **43 / 60** | 357,007 |
| undocumented | 0 / 6 | 1,875 | 0 / 6 | 34,960 |

The layer still answers fewer design questions than grep and reading, 40
against 43.

**Wrong in the third run and right now:** explains-08, explains-17 and
explains-19; names-13, names-17 and names-19. **Right in the third run and
wrong now:** none.

### Build and lookup latency (fourth run)

| measure | third run | fourth run |
|---|---|---|
| extractor, whole tree (`--no-lsp`) | 43.0 s | 44.9 s (45.0 s in the other run) |
| writer | 38.0 s | 52.5 s (53.4 s) |
| markdown layer alone (`mine_markdown`) | 7.46 s | **21.45 s** (21.30 s) |
| sections stored / edges stored | 5,958 / 30,654 | 5,958 / 30,654 |
| markdown layer stored / raw | 2,454,428 / 21,598,874 bytes | 2,454,428 / 21,598,874 bytes |
| body terms stored / raw | none | 436,670 / 1,982,892 bytes, 37 blobs |
| names index stored / raw | none | 265,061 / 4,023,620 bytes, 34 blobs (its section cap cut 326 rows) |
| whole graph, raw / stored | 273,243,849 / 22,579,107 bytes | 279,250,361 / 23,280,838 bytes |
| `doc-search`, median (max), 28 calls | 3.80 s (5.74 s) | 4.72 s (7.03 s); median 4.73 s in the other run |
| `docs-for`, median (max), 20 calls | 1.42 s (2.25 s) | 1.54 s (2.63 s) |
| `section`, median (max), 20 calls | 2.32 s (2.50 s) | 2.41 s (2.69 s) |

**Timings vary from run to run**, as the other run's figures show, and the
third run was made on another day. The markdown pass is the one difference too
large for that: about 14 s more, in both runs. The likely cause is the body
terms and the names index, which are new work in that pass. It was not
profiled. `doc-search` is still over the terse hooks' 2-second limit.

### Every question still missed, by cause

The 6 `explains`, 13 `names` and 1 `says` misses were read from
[`diagnosis.json`](diagnosis.json) and [`lookups.jsonl`](lookups.jsonl). The
kept index was then read as in the third run: every edge of each missed
section, and one `doc-search QUESTION --limit 40` per missed `explains`
question. No answer or score depends on those reads.

#### Cause A (remains; now almost all of names): docs-for hides edges under its confidence gate

**28 of the 29 missed gold sections, in 13 questions.** They are the same 28 as
in the third run. Each has an edge to the subject, and `docs-for` does not show
an edge under confidence 0.8. By the strongest hidden edge of each section:

| evidence kind | confidence | missed sections | questions |
|---|---|---|---|
| `code-path-suffix` | 0.75 | 12 | names-03, 04, 05, 06, 07, 11 |
| `code-basename` | 0.5 | 7 | names-01, 03, 08, 11, 12 |
| `code-name` | 0.5 | 5 | names-15, 16, 18, 20 |
| `code-qualname` | 0.75 | 4 | names-15, 16 |

With this gate the names bar cannot be met: recall reached 31 of 60, 48 are
needed, and only one missed section is lost to anything else. Whether to lift a
kind over the gate waits for the edge verdicts, and was not tried.

#### Cause B (almost gone): the name is not an indexed symbol

The names index recovered **8 of the 9 sections**: names-13 (4), names-17 (2)
and names-19 (2). The ninth remains: names-11's
`docs/design/live-browser.md:1058` names `tabs.py` in plain prose, which makes
no edge and no name.

#### Cause D (remains; now 6 questions): doc-search ranks other sections first

The body terms put three gold sections in the first three rows: explains-08 (now
rank 1), 17 (rank 3) and 19 (rank 2). In the other six the gold is indexed and
ranked too low:

| question | gold's rank on the first page | what leads |
|---|---|---|
| explains-02 | not on it (14 rows) | `docs/design/dispatch-refusals.md`, then two `docs/design/workflow-pause.md` sections |
| explains-04 | not on it (17 rows) | the right runbook's "Why the target is low, and why it stays low", ahead of its "Do it" |
| explains-10 | 5 | three `docs/acceptance.md` sections |
| explains-12 | 6 | two `docs/design/user-profile.md` sections, then the right document's section on preferences |
| explains-13 | not on it (15 rows) | `docs/checkpointing.md` "The lease while a checkpoint is written" |
| explains-16 | 6 | `docs/runbooks/typesafe-egress.md`, then two audit sections on scripts |

The likely cause is that the leading rows share more of the question's words in
their headings, leads or stored terms than the gold does. A section keeps at
most 16 body terms. Which field decided each order was not measured.

#### The one says miss: the harness's fixed fallback (unchanged)

says-13 names no section in quotes. The fallback's `doc-search` again put no
`CONTRACT.md` row on the page, so no section was asked for.

### The overview (fourth run)

The map is unchanged from the third run. It fits the bar because it is cut: it
shows **16 of 48 communities**, 1 of 1,000 entry points and routes and none of
the 3 house rules. Its last line says so. The bar asks only that the printed
map be within 1,500 tokens, so it is met as written; it does not say the map is
complete. `overview --all` lists all 48.

### Edge precision (fourth run): the agent's figure, awaiting the person's audit

**How many rows changed: none.** The draw gave the same 300 edges, so all 300
rows keep their `agent_verdict` and `agent_reason`, and no row is without one.

The rule is the owner's of 2026-12-10 (METHOD.md, amendment of 2026-12-27): the
agent's verdicts stand once a person has audited thirty rows and agrees on at
least 27. **That audit is pending: 0 rows have a `person_verdict`.** So this
table is the agent's reading alone and calls no bar.

| evidence kind | its bar | confidence | agent: right of sampled (awaiting audit) |
|---|---|---|---|
| `link` | 0.98 | 1.0 | 23 of 23 |
| `link-anchor` | 0.98 | 1.0 | 23 of 23 |
| `code-path` | 0.98 | 0.95 or 0.8 | 23 of 23 |
| `code-symbol-id` | 0.98 | 0.95 | 23 of 23 |
| `bare-path` | 0.85 | 0.8 | 24 of 24 |
| `code-relative` | 0.85 | 0.85 | 23 of 23 |
| `code-text` | 0.85 | 0.9 | 23 of 23 |
| `code-text-section` | 0.85 | 0.8 | 23 of 23 |
| `code-path-suffix` | 0.85 if shown | 0.75, hidden | 22 of 23 (0.957) |
| `code-path-symbol` | 0.85 if shown | 0.75, hidden | 23 of 23 |
| `code-qualname` | 0.85 if shown | 0.75, hidden | 23 of 23 |
| `code-basename` | 0.85 if shown | 0.5, hidden | 23 of 23 |
| `code-name` | 0.85 if shown | 0.5, hidden | 17 of 23 (0.739) |
| all | | | **293 of 300** |

The sample is stratified, so the total is not the precision of all 30,654
edges. A kind has 23 or 24 rows, so one wrong row moves it by about 0.04: a
clean count is weak evidence for a bar as high as 0.98.

### Conclusion the design draws (fourth run)

**The layer stays off.** Three bars block it:

* **explains: 14 of 20**, against 16 (cause D);
* **names: recall 0.517**, against 0.8, at precision 1.000 (cause A: the
  confidence gate);
* **edge precision: awaiting the person's audit** of thirty rows.

### What this run did not verify

* The person's audit of the edge sample.
* Whether showing any hidden evidence kind would bring names recall over 0.8.
* Why the markdown pass takes longer, beyond the likely cause above.
* The language-server pass, build time in the indexer image and peak memory, as
  in the earlier runs.
