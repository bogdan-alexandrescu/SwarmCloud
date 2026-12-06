# Repository knowledge for agents: what graphify would add, and the plan

Status: **evaluation and plan, nothing built; §6 holds the questions that are
the owner's.** Written 2026-12-06 against `main` at `059b5ad`; the claims about
this platform in §1, §3 and §4 were checked against the code on 2026-12-06
(archived issue none: this is a design note). The third-party tool was read
from source at its release 0.9.127; it was not run. Every number below about this platform comes from the code or from the saved
measurement reports named beside it; every claim about the tool comes from its
source, and §2 says where its own evidence is thin.

The owner asked on 2026-12-05 for an in-depth evaluation of graphify (an
open-source tool that turns a folder of code and documents into a knowledge
graph with lookup commands for coding agents) and of integrating it deeply into
how agents here learn a repository, with two purposes: better output per task
(quality, speed, fewer defects), and far fewer tokens, with no agent reading
more of a repository than its task needs.

## 1. What agents get today, and what was measured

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

## 2. What graphify is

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

1. Documents, design notes and "why" comments are nodes in the same graph as
   code, with edges between them. Here a document is only a row that names a
   path.
2. Symbols for languages the index treats as whole files: shell, SQL,
   Dockerfile, YAML, Makefile.
3. The shape of its answers. A shell command that prints `file:line` is what an
   agent already does with grep; a JSON answer from a deferred tool is not.
4. The hooks. They act at the moment of the grep or the read, every time,
   where the platform's hint fires at most three times a step, once per name.
5. An overview a newcomer can read: clusters, hubs and suggested questions.

Where it is **weaker**:

1. Call resolution has no type checker. Its own source records a lookup that
   found callers in three files where a text search found them in about nine
   more. An agent that trusts an incomplete caller list ships a defect.
2. Tests are linked only by a call from a test path.
3. Freshness is a nudge, not a pin to a commit. One graph file is rewritten
   whole on every build and loaded whole into memory; there is no paging and no
   workspace isolation.
4. Its evidence for coding work is thin: the headline saving is one 52-file
   corpus measured by its authors, token counts with no check that answers
   were right; the one code benchmark is six questions.
5. It moves fast: 268 releases in eight months, and each of its upgrades
   re-extracts everything and can change node ids.

Licence: Apache 2.0 with a notice file to reproduce; earlier parts under MIT.

## 3. Evaluation

Replacing the index with graphify would trade measured strengths (precise
edges, tests, a pinned commit, isolation, paging) for breadth, and would not by
itself fix the measured problem.

The value is in three things it does that the platform does not:

* **A. The interaction.** Terse shell lookups, an outline and a bounded section
  read, and hooks at the grep and the read. Built over the platform's own
  index these are more precise than graphify's and reach the agent where it
  already works.
* **B. The knowledge layer.** Documents, rationale and the file-level languages
  as nodes, with edges to code, extracted without a model. graphify can be the
  extractor for this layer inside the index job, with its output converted into
  a new layer of the index and served by the platform's own service.
* **C. The overview.** One short map per repository and per community, built
  once per index version and shared by every agent, in place of each agent
  rediscovering the layout.

Lessons carried in from the owner's context project, which apply to all three:
show exact source with a list of what was left out and the call that fetches
it; mark each fact proven or heuristic and never present a heuristic as a
dependency; hand out pointers instead of copies; set the pass bars before a
run; count a saving only from provider-reported usage and judge by task
outcome. A caller list that may be incomplete must say so.

## 4. Plan

Each stage ends in a measurement and stops if its bar is missed.

**Stage 0. Measure the tool on this repository (no product change).** In an
agent container, at a pinned commit and a pinned release with its hash, build
graphify's graph with no model. Record build time, peak memory, graph size and
install size. On a fixed set of forty questions drawn from recent merged
changes, compare three ways of answering (the platform's `slice`, graphify's
terse commands, text search plus reads) for correctness against the
language-server edges, and for answer size in tokens. Record what its document
and rationale nodes cover that the index does not.

**Stage 1. Terse lookups over the platform's own index.** A small command in
the agent image, backed by the staged snapshot or the service: definition,
callers, callees, tests, importers, outline, section, affected. Output is
`file:line` lines, bounded, with a final line naming what was cut and how to
get it, and a marker on any list that may be incomplete. A new value of the
existing per-workflow `graph_shape` switch (today `skill`, `tools` or `off`;
the accepted words are listed in `swarm_api.validation` and
`agent_worker.graphstage.SHAPES`, and both must learn the new one) selects it.
No new dependency.

**Stage 2. Hooks at the grep and the read.** Behind the same switch: before a
text search for an identifier, answer from the index and say so; before a read
of a large file, offer its outline and the section. A strict mode is a separate
arm, never a default.

**Stage 3. The knowledge layer.** graphify runs in the index job only, pinned,
with no model and no network, on the checked-out tree. Its document, rationale
and extra-language nodes and their edges are converted into a new manifest
layer, keyed by the platform's own ids and commit, stored under its own
top-level manifest key (as `context_shards` and `document_shards` are: the
control plane refuses a layer it does not know under `shards` or
`index_shards`, and the worker's snapshot reader loads only the layers it
names, so it must be taught the new one), and served through the
existing service with its tickets, isolation and paging. Nothing of graphify
runs in an agent's container and nothing of it is served directly.

**Stage 4. The overview.** A map of at most 1,500 tokens per repository and
one page per community, generated in the index job from the graph (no model
for the structure; the existing index agent may write the one-line purposes),
referenced from the context pack by pointer.

**Stage 5. The experiment, under the agent quality program's rules.** Arms set
by the per-workflow switch on every step: today's skill; terse lookups; terse
lookups with hooks; those plus the knowledge layer and the overview; and stock
graphify as its authors ship it, as the outside baseline. At least three runs
an arm on tasks with a hidden suite. Bars set before the run: cost per accepted
task at most 0.85 of today's arm, accepted-task rate no lower, graph answers
used in at least half of implement steps. Tokens are provider-reported.

What each stage touches, and how it is undone:

| Stage | Touches | Undo |
|---|---|---|
| 0 | nothing in the product | none needed |
| 1, 2 | agent image, runner prompt and hooks, one switch value | switch value off |
| 3 | index job image (new dependency: image scan and build time), manifest (a new layer), service readers | drop the layer key; readers ignore an absent layer |
| 4 | index job, context pack renderer | pointer line off |
| 5 | workflow specs only | none needed |

Nothing in the plan is irreversible, and nothing changes a deployment's
settings by itself: every stage ships behind a switch that is off.

## 5. Risks

* **A wrong answer trusted.** Mitigation: language-server edges first; every
  list marked complete or possibly incomplete; the experiment counts defects.
* **Dependency churn and supply chain** (stage 3). Mitigation: one pinned
  release by hash, in the index job only, no network at run time, the image
  scan as for every other tool, an upgrade only with a re-measure.
* **Slower merges.** The index job image is built in CI. Stage 0 measures the
  install size; stage 3 states the added build and scan seconds before it is
  proposed for merge.
* **A saving that is not one.** Mitigation: stage 5's bars and provider usage.

## 6. For the owner

1. The depth of integration: the hybrid above, stock graphify inside agent
   containers, or the ideas only with no dependency.
2. Whether a strict hook arm (the first read or search of a session refused)
   may run in the experiment.
3. Whether documents may ever be sent to a model for semantic extraction. The
   plan assumes never.
