# Document layer: the question set, the gold answers and the offline scorer

This directory holds both halves of the **Measurement** lane of
[the document-layer design](../../docs/design/document-layer.md), section "How
it will be measured before it is turned on". The design requires the questions
and the bars to exist **before the extractor's first run**; the first half
committed them, and the second half ran the layer against them:

* `questions.jsonl`: the question set with gold answers and tempting wrong
  answers (first half, unchanged);
* `score.py`: a pure offline scorer (standard library only) that checks the
  set, verifies its pointers against a commit and scores a file of answers
  (first half, unchanged);
* [`METHOD.md`](METHOD.md): how each bar is computed, committed before the
  first run;
* `run.py`: the harness. One command,
  `python3 benchmarks/document-layer/run.py`, builds the real index at the gold
  commit, answers every question through the real `swarm-lookup`, runs the
  grep-and-read baseline and `score.py`, and writes every file below;
* [`RESULTS.md`](RESULTS.md): the numbers, bar by bar, and every miss written
  up;
* the run's outputs: `answers-layer.jsonl`, `answers-baseline.jsonl`,
  `score-layer.txt`, `score-layer.json`, `score-baseline.txt`, `build.json`,
  `lookups.jsonl`, `diagnosis.json` and `edge-sample.tsv` (300 edges, each
  with an independent agent's verdict; a person's audit of thirty is pending);
* this README.

The sections below are the first half's and describe the question set and the
scorer as they were written, before any run.

Gold commit: `9b2d6f9d18f362830bc6cb330908dcf541237b2e`

Written: 2026-12-07.

Every gold and tempting pointer is a line range of the documents **at that
commit**. A later edit to a document does not move them. Score against an index
built at that commit, or re-derive the moved pointers by hand and say so.

---

## The questions

66 questions. The design asks for 20 of each of three kinds. The brief for this
lane added a fourth kind, questions with no answer in the documents. That kind
is scored on its own and no design bar applies to it.

| kind | the design's name for it | count | gold answer |
|---|---|---|---|
| `explains` | "Which doc explains this?" | 20 | one whole-section pointer each (the design allows one to three) |
| `says` | "What does this section say the code must do?" | 20 | one narrow line range, plus `requirement`, the one requirement in it, paraphrased |
| `names` | "Which sections name this file or symbol?" | 20 (12 files, 8 symbols) | the full set of sections that name the `subject`, 1 to 8 each, 100 pointers in all |
| `undocumented` | not a design kind; the brief's | 6 | none: `"answer": "not documented"` |

Each question also carries `traits`, so the brief's mix can be read off the
set. A question can carry several.

| trait | meaning | count |
|---|---|---|
| `where` | where is it documented | 21 |
| `rule` | what must hold when I change X | 18 |
| `how-to` | how do I do X: a runbook or procedure | 13 |
| `nested` | the gold sits at heading level 4 or deeper, or three or more headings deep | 21 |
| `odd-title` | the gold heading does not use the question's words | 4 |
| `tempting` | a wrong document or section looks like the answer | 41 |
| `file` / `symbol` | a `names` subject that is a path or a symbol | 12 / 9 |

By kind: `explains` has where 20, tempting 17, nested 6, how-to 4, odd-title 4
and symbol 1. `says` has rule 18, nested 8, tempting 7 and how-to 4. `names` has
file 12, symbol 8, nested 7 and tempting 14. `undocumented` has how-to 5,
tempting 3 and where 1.

The gold pointers cover 45 distinct documents across `docs/`, `docs/runbooks/`,
`docs/design/`, `CONTRACT.md` and `CLAUDE.md`. The set excludes the design
document itself and Markdown under `fixtures`, `testdata` and `__snapshots__`,
as the design does.

### The format

One JSON object per line:

```json
{"id": "explains-07", "kind": "explains", "traits": ["how-to", "where"],
 "question": "the question as an agent would ask it mid-task",
 "gold": [POINTER],
 "tempting": [POINTER + {"why": "why it is wrong"}],
 "note": "how the gold answer was derived"}
```

`says` questions add `requirement`. `names` questions add `subject`.
`undocumented` questions have `"gold": []` and `"answer": "not documented"`.

A `POINTER` is
`{"path", "heading", "heading_line", "lines", "evidence"}`.

* `heading` is the full heading path, outermost first, as the design's section
  `heading` field is.
* `heading_line` is the line of the section's heading. A scorer can map it to
  the design's section id, `<path>#<slug path>`.
* `lines` is the section's own body for a whole-section pointer, from its
  heading to the line before the next heading of any level. For a `says` gold
  it is the narrow range that holds the requirement.
* `evidence` is a short phrase copied from inside `lines`. The verifier uses it
  to show that the range holds the answer.

61 of the 66 questions carry `tempting` pointers. Five carry none:
`names-09` and `names-18`, where no plausible wrong section turned up, and three
`undocumented` questions whose topic no document comes near.

### How the gold answers were derived

The answers were derived the way a person reads documents, never by a tool
under test. For each question, the author ran `git grep -n` over the tracked
Markdown at the gold commit, opened every hit and read the lines around it,
then chose the section that answers. Each question's `note` records the search
and the reading. The extractor
(`images/agent-runtime-indexer/repo-index/repo_index_markdown.py`) was not read,
imported or run, and no lookup command, graph tool or model answered any
question.

* **`names` sets.** For each subject, the tracked Markdown was searched for the
  full path, the basename and the bare symbol name. Every hit was read. Several
  hits in one section count once. A hit inside fenced code does not count,
  because the design makes no edge from a fence. None of the 20 subjects had a
  hit inside a fence.
  * **Look-alike files.** The look-alike pairs (`qa_target.py` and
    `livegate/qatarget.py`, `cf_access.py` and `livegate/cfaccess.py`,
    `publishpr.py` and `swarm_api/publishtopr.py`, `pluginconfig.py` and its
    neighbours) were separated by reading. Each of the 12 file basenames is
    unique in the tree (`git ls-files | grep -c /<basename>$` is 1).
  * **A second, independent pass.** Each set was then rebuilt by a word-bounded
    match on the basename or symbol name over every tracked Markdown file. The
    pass skipped fences and mapped each hit to its section with the heading
    lister in `score.py`. It gave exactly the hand-built set for all 20 subjects:
    no section missing and none extra.
* **`undocumented` questions.** Each `note` gives the searches that came back
  empty, or came back only with hits on another meaning of the word.

### How every pointer was verified

```bash
python3 benchmarks/document-layer/score.py verify --commit 9b2d6f9d18f362830bc6cb330908dcf541237b2e
```

The command reads each file with `git show <commit>:<path>`. For every gold and
tempting pointer, it checks four things:

* the path exists at the commit;
* `heading_line` is a heading, outside fences and front matter;
* that heading's path equals `heading`;
* `lines` lies inside that heading's subtree and holds `evidence`.

On 2026-12-07 it printed
`verified 185 pointers in 66 questions at 9b2d6f9d18f362830bc6cb330908dcf541237b2e: 0 problem(s)`.

The verifier's heading lister is a plain reading of headings (ATX and setext).
It is not the extractor and does not compute slugs.

On top of the verifier, the questions' authors read every gold range while
writing it. In a second read, all 20 `explains` ranges and seven `says`
ranges were opened again to confirm that each answers the question asked. That
read narrowed two `says` questions (`says-03`, `says-06`) to the one
requirement their range holds.

---

## The bars, copied verbatim from the design

> **The bars, set now, before any run.**
>
> * **Edges.** Precision of 0.98 or more for `link`, `link-anchor`, `code-path`
>   and `code-symbol-id` edges. 0.85 or more for every other kind shown in the
>   pack. Any kind below its bar has its confidence lowered under 0.8, which keeps
>   it out of the pack, before anything is turned on.
> * **"Which doc explains this?"** A gold section in docs-for's or doc-search's
>   first three lines for at least 16 of 20.
> * **"What does this section say?"** The section subcommand prints the gold
>   lines, with the right line numbers, for at least 19 of 20.
> * **"Which sections name this?"** Recall of at least 0.8 against the
>   hand-built sets, at the precision above.
> * **Tokens.** Tokens spent per correct answer at most 0.6 times those of the
>   same questions answered with `grep` and file reads, the terse baseline of the
>   measured facts.
> * **Overview.** The map within 1,500 tokens on this repository, and every
>   community name a path that exists.
>
> If a bar is missed, the layer stays off and the miss is written up in the
> lane's pull request, with the numbers.

The scorer applies four of these bars: explains, says, names and tokens. It
prints the other two, edge precision and the overview, as "not measured by this
scorer". Edge precision needs 300 sampled edges judged by a person, and the
overview needs the built map. Both come from the run.

---

## The scorer

```bash
python3 benchmarks/document-layer/score.py check
python3 benchmarks/document-layer/score.py verify [--commit SHA]
python3 benchmarks/document-layer/score.py score --answers layer.jsonl [--baseline grep.jsonl] [--json]
```

An answers file has one line per question:

```json
{"id": "...", "pointers": [{"path": "...", "lines": [a, b]}], "output_bytes": N, "output": "...", "unknown": false}
```

`pointers` are ranked, best first. `output_bytes` is what the agent read to
reach the answer. When it is absent, the UTF-8 length of `output` is used. A
question with no line in the file is scored as unanswered: wrong, and zero
bytes.

What it prints for each question and each kind:

* **Correct, by kind:**
  * **`explains`:** a pointer among the first three overlaps a gold section's
    lines in the same file.
  * **`says`:** a pointer's range covers the gold range. When `output` is given,
    it must also hold the gold `evidence`, so the printed lines are the gold
    lines.
  * **`names`:** every gold section is matched and no pointer is false. Recall
    and precision are pooled over the 20 subjects, and the bar applies to the
    pooled recall. Macro recall is printed beside it.
  * **`undocumented`:** the answer has no pointer. Any pointer is a false one.
* **Answer size:** bytes and approximate tokens, `ceil(bytes / 4)`, the way the
  context pack counts. It also prints tokens per correct answer.
* **False pointers:** pointers that match no gold section. For `explains`, only
  the first three count, since a later line is not read.
* **Tempting hits:** pointers that land on a recorded tempting wrong section.
* **The bars:** MET, MISSED or not measured. The tokens bar needs `--baseline`,
  the same questions answered with `grep` and file reads, scored the same way.

Unit tests: `tests/unit/scripts/test_document_layer_benchmark.py`, beside the
other benchmark tests in `tests/unit/scripts/`.
