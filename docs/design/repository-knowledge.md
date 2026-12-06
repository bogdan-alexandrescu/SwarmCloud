# Repository knowledge for agents: what graphify would add, and the plan

Status: **evaluation and plan, nothing built; the last section records the
owner's decisions of 2026-12-06 and the one question still open.** Written 2026-12-06 against `main` at
`059b5ad`; the claims about this platform in the sections on what agents get
today, the evaluation and the plan were checked against the code on 2026-12-06
(archived issue none: this is a design note). The third-party tool was first
read from source at its release 0.9.127, and was then measured on this
repository on 2026-12-06 (the section "Measured on this repository"); the full
report of that measurement is kept with the operator, not in this repository.
Every number below about this platform comes from the code or from the saved
measurement reports named beside it; every claim about the tool comes from its
source or from that measurement, and the section on what the tool is says where
its own evidence is thin.

The owner asked on 2026-12-05 for an in-depth evaluation of graphify (an
open-source tool that turns a folder of code and documents into a knowledge
graph with lookup commands for coding agents) and of integrating it deeply into
how agents here learn a repository, with two purposes: better output per task
(quality, speed, fewer defects), and far fewer tokens, with no agent reading
more of a repository than its task needs.

## What agents get today, and what was measured

The platform already has a purpose-built index ([knowledge-graph.md](knowledge-graph.md),
[repo-index.md](../repo-index.md)): one tree-sitter pass for Python,
TypeScript, JavaScript, Go and HCL, then a language-server pass (pyright, tsserver, gopls, terraform-ls) that
upgrades call and reference edges to a confidence of 0.95, or 0.8 where the
call goes through an inferred receiver type; symbol-to-test and
file-to-test maps; routes; co-change and merged-change history; rules that
name a path; communities; search terms. It is content-addressed, pinned to a
commit, served per workspace behind a ticket, and paged in answers of at most
4 KiB.

An agent meets it three ways: a context pack of at most 16 KiB written before
the agent starts, a `code-graph` skill with one `slice` query, and a hint line
when it greps for an identifier, at most three a step and never twice for one
name (the same hook also appends a one-line pointer to the prompt of every
subagent).

What the measurements say (the code intelligence report of 2026-11-06, the two
experiment reports, the token report of 2026-10-28 and the improvement plan of
2026-11-23):

| Measured | Result |
|---|---|
| Steps that had the graph and called it | 62 of 903 |
| Graph questions against all other tool calls | 65 against 154,934 |
| Graph calls in about 19,000 tasks | 299 |
| Lanes merged, with the graph against without | 82% against 80% (chance 0.84) |
| Implement step, with against without | 54 against 45 turns, cost up about 12% |
| Text searches as a share of build-step calls | 53% to 71% |
| Tokens entering context from searches and file reads | 10.6% and 11.6% |
| Tokens written per session before any work | 20,000 to 26,000 |
| Tokens a typical turn re-reads | 54,000 |

**The finding that shapes this plan: the index is good and agents do not use
it.** They search text and read files. A second, weaker graph placed behind the
same kind of tool would be ignored the same way. Whatever is adopted has to
change what the agent does at the moment it is about to grep or open a file.

The token figures also bound the prize. Better lookup can shrink the search and
read share (about 22% of tokens entering context) and the number of turns. It
does not touch the session prefix or the re-read of history; those are separate
work.

## What graphify is

Read from its source; file references are in the research notes of this work.

* **Pipeline.** Code is parsed with tree-sitter for about forty languages, with
  no language model. A model is used only for documents, images and
  transcripts, for optional extra inferred edges and for naming clusters, and
  all of that can be switched off.
* **Graph.** Nodes for code, documents, papers, images, rationale and concepts.
  Edges such as calls, imports, inherits, contains, references, cites,
  rationale-for and semantically-similar, each marked extracted, inferred or
  ambiguous.
* **Analysis without a model.** Communities, the most connected nodes,
  import cycles, a report and one generated page per community.
* **Lookups.** Seven terse shell commands that answer with `file:line` lines
  (definition, callers, callees, a call chain, importers, tests, a file's
  outline), a bounded read of one section of a file, an `affected` query, and
  thirteen tools over a tool server.
* **Adoption layer.** It installs a skill, a section in the agent's instruction
  file, and hooks that run before every search and every file read. The hooks
  add a line pointing at the graph; a strict mode refuses the first read or
  search of a session.

Where it is **stronger** than the platform's index:

* Documents, design notes and "why" comments are nodes in the same graph as
  code, with edges between them. Here a document is only a row that names a
  path.
* Symbols for languages the index treats as whole files: shell, SQL,
  Dockerfile, YAML, Makefile.
* The shape of its answers. A shell command that prints `file:line` is what an
  agent already does with grep; a JSON answer from a deferred tool is not.
* The hooks. They act at the moment of the grep or the read, every time,
  where the platform's hint fires at most three times a step, once per name.
* An overview a newcomer can read: clusters, hubs and suggested questions.

Where it is **weaker**:

* Call resolution has no type checker. Its own source records a lookup that
  found callers in three files where a text search found them in about nine
  more. An agent that trusts an incomplete caller list ships a defect.
* Tests are linked only by a call from a test path.
* Freshness is a nudge, not a pin to a commit. One graph file is rewritten
  whole on every build and loaded whole into memory; there is no paging and no
  workspace isolation.
* Its evidence for coding work is thin: the headline saving is one 52-file
  corpus measured by its authors, token counts with no check that answers
  were right; the one code benchmark is six questions.
* It moves fast: 268 releases in eight months, and each of its upgrades
  re-extracts everything and can change node ids.

Licence: Apache 2.0 with a notice file to reproduce; earlier parts under MIT.


## Measured on this repository

The tool, release 0.9.127, was run with no language model in its own
environment on a copy of this repository's tree at commit `059b5ad` (5,808
tracked files), in a container with 6 CPUs and 8 GiB of memory. The numbers
below are measured; they are not estimates.

**Cost.**

* Install: 161.4 MiB, 31 packages.
* First build with no model: 400 s wall on 6 CPUs; about 5.9 GiB peak summed
  across its worker processes (an upper bound; the largest single process was
  1.0 GiB). Its graph file is 184.5 MB (144,957 nodes, 411,412 edges).
* An update after editing two files took 269 s and 307 s, about 70% of a full
  build, with no cache hits on 1,150 files.
* Each lookup command reloads the graph file: 3.7 s per command.

**What it adds without a model.**

* No Markdown at all: documents are extracted only with a language model, so
  the document layer was not seen.
* 27,095 "rationale" nodes that are the first line of a docstring attached to
  its own definition. Of 5 sampled, 4 were attached correctly; one was attached
  to a class whose name differs only by case and underscore.
* 1,403 nodes from shell scripts, and YAML key structure.
* Nothing from Dockerfiles or Makefiles. Terraform needs an optional extra.

**Lookup quality.** On 20 recently changed symbols, three questions each
(definition, callers, tests), against callers verified by reading:

| Source | Caller files found, of 57 | False callers |
|---|---|---|
| The platform's own slice query | 56 | none |
| The tool's graph | 53 | none |
| A careful text search | 56 | 34 false hits |

Definitions: all three found 20 of 20. Tests: the tool's tests lookup found 17
of 54 test files and answered "no tests" for 15 of the 20 symbols.

**Answer size** for the same 20 symbols (characters divided by four, an
approximation):

| Source | Tokens |
|---|---|
| The tool's terse answers | about 7,840 |
| Text search | about 13,435 |
| The platform's slice | about 19,375 (approximated from its 4 KiB page cap; 15 of 20 answers filled a page) |

The consequence: the platform's index is the most accurate source and today the
most expensive to read, costlier than the text search it is meant to replace.
The terse line format is where the saving is.

## Evaluation

Replacing the index with graphify would trade measured strengths (precise
edges, tests, a pinned commit, isolation, paging) for breadth, and would not by
itself fix the measured problem. The measurement settles a second question: the
tool cannot supply the knowledge layer without a language model, and what it
supplies without one the platform's index already has or can read from the
definition (its rationale nodes are the first line of a docstring on the
definition that holds it; its shell and YAML nodes are structure that a
definition read shows).

**Reasons against adopting the tool as a dependency now:**

* 400 s and about 5.9 GiB per build, beside an index job that already runs.
* Updates that are not incremental on this repository: an update after editing
  two files cost about 70% of a full build.
* 3.7 s per lookup, because each command reloads the graph file.
* Weaker callers (53 of 57 against 56) and far weaker test mapping (17 of 54
  test files) than the platform's index.
* A release cadence that re-extracts everything on each upgrade.

What is worth taking is three things it does that the platform does not, built
over the platform's own index:

* **The interaction.** Terse shell lookups, an outline and a bounded section
  read, and hooks at the grep and the read. The terse lookups (their pull
  request is open) and the hooks are being built over the platform's own index,
  where they are more precise than the tool's and reach the agent where it
  already works.
* **The document layer.** Documents as nodes with edges to code. The tool
  cannot do this without a language model; the platform's own indexer can do
  the structural part with no model and no new dependency (see the plan).
* **The overview.** One short map per repository and per community, built once
  per index version and shared by every agent, in place of each agent
  rediscovering the layout.

Lessons carried in from the owner's context project, which apply to all three:
show exact source with a list of what was left out and the call that fetches
it; mark each fact proven or heuristic and never present a heuristic as a
dependency; hand out pointers instead of copies; set the pass bars before a
run; count a saving only from provider-reported usage and judge by task
outcome. A caller list that may be incomplete must say so.

## Plan

Each step ends in a measurement and stops if its bar is missed.

**Measure the tool (done).** The tool was built with no model on this
repository at a pinned commit and release; the results are in "Measured on this
repository". It was a measurement only, with no product change, and it is why
the plan, as decided on 2026-12-06, does not run the tool in the index job.

**Terse lookups over the platform's own index.** A small command in the agent
image, backed by the staged snapshot or the service: definition, callers,
callees, tests, importers, outline, section, affected. Output is `file:line`
lines, bounded, with a final line naming what was cut and how to get it, and a
marker on any list that may be incomplete. A new value of the existing
per-workflow `graph_shape` switch (today `skill`, `tools` or `off`; the
accepted words are listed in `swarm_api.validation` and
`agent_worker.graphstage.SHAPES`, and both must learn the new one) selects it.
No new dependency. The measured saving sets its bar: an answer to the three
questions (definition, callers, tests) for a symbol should cost no more than
the tool's, about 390 tokens per symbol on the measured sample, while keeping
the platform's accuracy (56 of 57 caller files, no false ones, and its test
map).

**Hooks at the search and the read.** Behind the same switch: before a text
search for an identifier, answer from the index and say so; before a read of a
large file, offer its outline and the section. A strict mode is a separate arm,
never a default.

**The document layer.** Built by the platform's own indexer with no language
model and no new dependency: Markdown sections as nodes, with edges to the
files and symbols a section names and to the paths it links. It is stored under
its own top-level manifest key (as `context_shards` and `document_shards` are:
the control plane refuses a layer it does not know under `shards` or
`index_shards`, and the worker's snapshot reader loads only the layers it names,
so it must be taught the new one), keyed by the platform's own ids and commit,
and served through the existing service with its tickets, isolation and paging.
Its design is to be written before it is built. Nothing of graphify runs in the
index job or in an agent's container.

**The overview.** A map of at most 1,500 tokens per repository and one page
per community, generated in the index job from the graph with no language
model (the structure from the graph, each purpose the author's own lead line),
referenced from the context pack by pointer.

**The experiment, under the agent quality program's rules.** Arms set by the
per-workflow switch on every step: today's skill; terse lookups; terse lookups
with hooks; those plus the document layer and the overview. Stock graphify is
not an arm, since the owner decided that nothing of it is installed. At least three runs an arm on
tasks with a hidden suite. Bars set before the run: cost per accepted task at
most 0.85 of today's arm, accepted-task rate no lower, graph answers used in at
least half of implement steps. Tokens are provider-reported.

What each step touches, and how it is undone:

| Step | Touches | Undo |
|---|---|---|
| Measure the tool | nothing in the product | none needed |
| Terse lookups; hooks at the search and the read | agent image, runner prompt and hooks, one switch value | switch value off |
| The document layer | the platform's indexer, manifest (a new layer), service readers; no new dependency | drop the layer key; readers ignore an absent layer |
| The overview | index job, context pack renderer | pointer line off |
| The experiment | workflow specs only | none needed |

Nothing in the plan is irreversible, and nothing changes a deployment's
settings by itself: every step ships behind a switch that is off.

## Risks

* **A wrong answer trusted.** Mitigation: language-server edges first; every
  list marked complete or possibly incomplete; the experiment counts defects.
* **A lookup that costs more than it saves.** The platform's slice is today
  costlier to read than text search. Mitigation: the bar set in the terse
  lookups step, checked in the experiment.
* **A document layer that guesses.** An edge from a section to a symbol it
  merely mentions may be wrong. Mitigation: mark such edges heuristic; its
  design is written and reviewed before it is built.
* **Slower merges.** Only the document layer touches the index job, and it adds
  no dependency; its build seconds are stated before it is proposed for merge.
* **A saving that is not one.** Mitigation: the experiment's bars and provider
  usage.

## Decisions of the owner, and what is still open

**Decided on 2026-12-06.**

* **The tool is not adopted as a dependency.** Ideas only: nothing of the tool
  is installed. The platform keeps building the tool's two good ideas over its
  own, more accurate index, which are terse file-and-line lookups and hooks
  that answer at a search or a file read, together with a document layer in its
  own indexer. The two alternatives were declined: running the tool as an
  extractor in the index job, and running it with a language model.
* **Documents are never sent to a language model.** This answers the document
  layer's question whether a workspace may ever opt in to model-written
  summaries of document sections: never. The index job stays free of any
  language model; agents get the author's own lead and the section text.

**Still open, not yet asked.**

* **Whether a strict hook** (the first read or search of a session refused) may
  run as one arm of the experiment.
