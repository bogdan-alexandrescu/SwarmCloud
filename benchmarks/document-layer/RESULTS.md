# Document layer: results of the offline measurement

The second half of the Measurement lane of
[the document-layer design](../../docs/design/document-layer.md), section "How
it will be measured before it is turned on", run as [METHOD.md](METHOD.md)
fixed it before the first run. The question set, gold answers, bars and
`score.py` are the first half's and were not changed.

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

**Outcome: three of the four bars the scorer applies are missed, and the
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
