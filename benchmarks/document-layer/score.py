#!/usr/bin/env python3
"""Offline scorer for the document-layer question set (docs/design/document-layer.md).

The design's section "How it will be measured before it is turned on" fixes the
questions and the bars BEFORE the extractor's first run. This file is the
offline half of that measurement: it reads the committed question set and a
file of answers and prints the measures the design names. It runs nothing else:
no extractor, no lookup, no model, no network. Standard library only.

    score.py check  [--questions Q]
        Validate the question set's shape and print the count per kind.
    score.py verify [--questions Q] [--repo DIR] [--commit SHA]
        Check every gold and tempting pointer against the documents as they
        were at the commit (read with `git show`): the path exists, the
        heading path is a real heading chain, the line range lies inside that
        heading's subtree, and the quoted evidence is in those lines.
    score.py score  [--questions Q] --answers A [--baseline B] [--json]
        Score an answers file and print the measures and the bars.

An answers file is JSON Lines, one object per question answered:

    {"id": "explains-01",
     "pointers": [{"path": "docs/x.md", "lines": [10, 24],
                   "heading": ["X", "Y"]}],
     "output_bytes": 812,
     "output": "the text the agent read (optional)",
     "unknown": false}

`pointers` are ranked, best first (the lines docs-for, doc-search or the
section subcommand printed). `output_bytes` is what the agent read to get the
answer; when absent, the UTF-8 length of `output` is used. Tokens are counted
the way the context pack counts them, ceil(bytes / 4). A question with no line
in the file is scored as unanswered (wrong, zero bytes).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
DEFAULT_QUESTIONS = HERE / "questions.jsonl"

KINDS = ("explains", "says", "names", "undocumented")
# The design's counts: 20 per measured kind. "undocumented" is not a design
# kind; it is the brief's addition, scored apart and held to no design bar.
DESIGN_COUNTS = {"explains": 20, "says": 20, "names": 20}
TRAITS = ("where", "rule", "how-to", "nested", "odd-title", "tempting", "symbol", "file")

# The bars, as docs/design/document-layer.md states them (copied verbatim into
# README.md). Only those this offline scorer can compute are applied here.
BAR_EXPLAINS_TOP3 = 16  # of 20: a gold section in the first three lines
BAR_SAYS_EXACT = 19  # of 20: the gold lines printed with the right numbers
BAR_NAMES_RECALL = 0.8  # recall against the hand-built sets
BAR_TOKEN_RATIO = 0.6  # tokens per correct answer, layer / grep baseline
TOP_N = 3

_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_CLOSING = re.compile(r"[ \t]+#+[ \t]*$")
_SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


class QuestionError(ValueError):
    """The question set or an answers file is malformed."""


@dataclass(frozen=True)
class Pointer:
    path: str
    lines: tuple[int, int]
    heading: tuple[str, ...] = ()
    heading_line: int = 0
    evidence: str = ""

    def overlaps(self, other: Pointer) -> bool:
        return (
            self.path == other.path
            and self.lines[0] <= other.lines[1]
            and other.lines[0] <= self.lines[1]
        )

    def covers(self, other: Pointer) -> bool:
        return (
            self.path == other.path
            and self.lines[0] <= other.lines[0]
            and other.lines[1] <= self.lines[1]
        )


@dataclass(frozen=True)
class Question:
    id: str
    kind: str
    question: str
    gold: tuple[Pointer, ...]
    tempting: tuple[Pointer, ...]
    traits: tuple[str, ...] = ()


@dataclass
class Answer:
    id: str
    pointers: list[Pointer] = field(default_factory=lambda: [])
    output_bytes: int = 0
    output: str = ""
    unknown: bool = False


# --------------------------------------------------------------------- parsing


def _pointer(raw: Any, where: str, *, full: bool) -> Pointer:
    if not isinstance(raw, dict):
        raise QuestionError(f"{where}: a pointer must be an object")
    obj: dict[str, Any] = raw
    path = obj.get("path")
    lines = obj.get("lines")
    if not isinstance(path, str) or not path:
        raise QuestionError(f"{where}: pointer has no path")
    if (
        not isinstance(lines, list)
        or len(lines) != 2
        or not all(isinstance(n, int) and n > 0 for n in lines)
    ):
        raise QuestionError(f"{where}: pointer lines must be [first, last], both positive")
    first, last = int(lines[0]), int(lines[1])
    if first > last:
        raise QuestionError(f"{where}: pointer lines run backwards")
    heading_raw = obj.get("heading", [])
    if not isinstance(heading_raw, list) or not all(isinstance(h, str) for h in heading_raw):
        raise QuestionError(f"{where}: heading must be a list of strings")
    heading = tuple(str(h) for h in heading_raw)
    heading_line = obj.get("heading_line", 0)
    evidence = obj.get("evidence", "")
    if not isinstance(heading_line, int) or not isinstance(evidence, str):
        raise QuestionError(f"{where}: heading_line must be an int and evidence a string")
    if full:
        if not heading or heading_line <= 0 or not evidence:
            raise QuestionError(f"{where}: a gold pointer needs heading, heading_line and evidence")
    return Pointer(path, (first, last), heading, heading_line, evidence)


def load_questions(path: Path) -> list[Question]:
    out: list[Question] = []
    seen: set[str] = set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        where = f"{path.name}:{n}"
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise QuestionError(f"{where}: not JSON ({exc.msg})") from None
        if not isinstance(raw, dict):
            raise QuestionError(f"{where}: a question must be an object")
        obj: dict[str, Any] = raw
        qid, kind, text = obj.get("id"), obj.get("kind"), obj.get("question")
        if not isinstance(qid, str) or not qid:
            raise QuestionError(f"{where}: no id")
        if qid in seen:
            raise QuestionError(f"{where}: duplicate id {qid}")
        seen.add(qid)
        if kind not in KINDS:
            raise QuestionError(f"{where}: kind must be one of {', '.join(KINDS)}")
        if not isinstance(text, str) or not text.strip():
            raise QuestionError(f"{where}: no question text")
        gold_raw = obj.get("gold", [])
        tempting_raw = obj.get("tempting", [])
        traits_raw = obj.get("traits", [])
        if not isinstance(gold_raw, list) or not isinstance(tempting_raw, list) or not isinstance(traits_raw, list):
            raise QuestionError(f"{where}: gold, tempting and traits must be lists")
        gold = tuple(_pointer(g, f"{where} gold", full=True) for g in gold_raw)
        tempting = tuple(_pointer(t, f"{where} tempting", full=True) for t in tempting_raw)
        traits = tuple(str(t) for t in traits_raw)
        bad = [t for t in traits if t not in TRAITS]
        if bad:
            raise QuestionError(f"{where}: unknown trait {bad[0]}")
        if kind == "undocumented" and gold:
            raise QuestionError(f"{where}: an undocumented question has no gold pointer")
        if kind != "undocumented" and not gold:
            raise QuestionError(f"{where}: no gold pointer")
        if kind == "explains" and len(gold) > 3:
            raise QuestionError(f"{where}: the design allows one to three gold sections")
        if kind == "says":
            if len(gold) != 1:
                raise QuestionError(f"{where}: a says question has exactly one gold range")
            if not isinstance(obj.get("requirement"), str) or not obj["requirement"].strip():
                raise QuestionError(f"{where}: a says question states its one requirement")
        if kind == "names" and not isinstance(obj.get("subject"), str):
            raise QuestionError(f"{where}: a names question states its subject")
        out.append(Question(qid, str(kind), text, gold, tempting, traits))
    return out


def load_answers(path: Path) -> dict[str, Answer]:
    out: dict[str, Answer] = {}
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        where = f"{path.name}:{n}"
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise QuestionError(f"{where}: not JSON ({exc.msg})") from None
        if not isinstance(raw, dict):
            raise QuestionError(f"{where}: an answer must be an object")
        obj: dict[str, Any] = raw
        qid = obj.get("id")
        if not isinstance(qid, str) or not qid:
            raise QuestionError(f"{where}: no id")
        if qid in out:
            raise QuestionError(f"{where}: duplicate answer for {qid}")
        pointers_raw = obj.get("pointers", [])
        if not isinstance(pointers_raw, list):
            raise QuestionError(f"{where}: pointers must be a list")
        pointers = [_pointer(p, f"{where} pointer", full=False) for p in pointers_raw]
        output = obj.get("output", "")
        if not isinstance(output, str):
            raise QuestionError(f"{where}: output must be a string")
        size = obj.get("output_bytes")
        if size is None:
            size = len(output.encode("utf-8"))
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            raise QuestionError(f"{where}: output_bytes must be a non-negative int")
        out[qid] = Answer(qid, pointers, size, output, obj.get("unknown") is True)
    return out


# ---------------------------------------------------------------- verification


@dataclass(frozen=True)
class Heading:
    line: int
    level: int
    text: str
    path: tuple[str, ...]
    own_end: int  # last line of its own body
    subtree_end: int  # last line of its subtree


def headings(text: str) -> list[Heading]:
    """ATX and setext headings outside fences and front matter, with their ranges."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    found: list[tuple[int, int, str]] = []
    fence = ""
    start = 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() in ("---", "..."):
                start = i + 1
                break
    prev_para = False
    for i in range(start, len(lines)):
        line = lines[i]
        m = _FENCE.match(line)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line.strip()[len(m.group(1)):].strip():
                fence = ""
            prev_para = False
            continue
        if m:
            fence = m.group(1)
            prev_para = False
            continue
        atx = _ATX.match(line)
        if atx:
            title = _CLOSING.sub("", atx.group(2) or "").strip()
            found.append((i + 1, len(atx.group(1)), title))
            prev_para = False
            continue
        setext = _SETEXT.match(line)
        if setext and prev_para:
            found.append((i, 1 if setext.group(1)[0] == "=" else 2, lines[i - 1].strip()))
            prev_para = False
            continue
        stripped = line.strip()
        prev_para = bool(stripped) and not stripped.startswith(("|", "-", "*", ">", "<")) and not re.match(r"^\d+[.)] ", stripped)
    total = len(lines)
    out: list[Heading] = []
    stack: list[tuple[int, str]] = []
    for idx, (line_no, level, title) in enumerate(found):
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
        own_end = found[idx + 1][0] - 1 if idx + 1 < len(found) else total
        subtree_end = total
        for later_line, later_level, _ in found[idx + 1 :]:
            if later_level <= level:
                subtree_end = later_line - 1
                break
        out.append(Heading(line_no, level, title, tuple(t for _, t in stack), own_end, subtree_end))
    return out


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def verify_pointer(pointer: Pointer, text: str) -> list[str]:
    """Problems with one gold or tempting pointer against the file's text; empty when it holds."""
    problems: list[str] = []
    by_line = {h.line: h for h in headings(text)}
    head = by_line.get(pointer.heading_line)
    if head is None:
        return [f"{pointer.path}:{pointer.heading_line} is not a heading"]
    if head.path != pointer.heading:
        problems.append(f"{pointer.path}:{pointer.heading_line} heading path is {list(head.path)}, not {list(pointer.heading)}")
    first, last = pointer.lines
    if first < head.line or last > head.subtree_end:
        problems.append(
            f"{pointer.path} lines {first}-{last} fall outside the section's subtree {head.line}-{head.subtree_end}"
        )
    body = "\n".join(text.split("\n")[first - 1 : last])
    if _norm(pointer.evidence) not in _norm(body):
        problems.append(f"{pointer.path} lines {first}-{last} do not hold the evidence {pointer.evidence!r}")
    return problems


def _git_show(repo: Path, commit: str, path: str) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(repo), "show", f"{commit}:{path}"],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", errors="replace")


def verify(questions: list[Question], repo: Path, commit: str) -> tuple[int, list[str]]:
    cache: dict[str, str | None] = {}
    problems: list[str] = []
    checked = 0
    for q in questions:
        for role, pointers in (("gold", q.gold), ("tempting", q.tempting)):
            for p in pointers:
                checked += 1
                if p.path not in cache:
                    cache[p.path] = _git_show(repo, commit, p.path)
                text = cache[p.path]
                if text is None:
                    problems.append(f"{q.id} {role}: {p.path} does not exist at {commit}")
                    continue
                problems.extend(f"{q.id} {role}: {msg}" for msg in verify_pointer(p, text))
    return checked, problems


# --------------------------------------------------------------------- scoring


def tokens(size: int) -> int:
    return math.ceil(size / 4)


def _matches(pointer: Pointer, targets: tuple[Pointer, ...]) -> bool:
    return any(pointer.overlaps(t) for t in targets)


@dataclass
class QuestionScore:
    id: str
    kind: str
    correct: bool
    answered: bool
    bytes: int
    tokens: int
    false_pointers: int
    tempting_hits: int
    gold_found: int = 0
    gold_total: int = 0


def score_one(q: Question, a: Answer | None) -> QuestionScore:
    if a is None:
        return QuestionScore(q.id, q.kind, False, False, 0, 0, 0, 0, 0, len(q.gold))
    tempting_hits = sum(1 for p in a.pointers if _matches(p, q.tempting))
    false_pointers = sum(1 for p in a.pointers if not _matches(p, q.gold))
    gold_found = 0
    if q.kind == "explains":
        top = a.pointers[:TOP_N]
        correct = any(_matches(p, q.gold) for p in top)
        gold_found = sum(1 for g in q.gold if any(p.overlaps(g) for p in top))
        # Only the lines shown count against it: a row past the third is not read.
        false_pointers = sum(1 for p in top if not _matches(p, q.gold))
    elif q.kind == "says":
        gold = q.gold[0]
        covered = any(p.covers(gold) for p in a.pointers)
        printed = not a.output or _norm(gold.evidence) in _norm(a.output)
        correct = covered and printed
        gold_found = 1 if correct else 0
    elif q.kind == "names":
        gold_found = sum(1 for g in q.gold if any(p.overlaps(g) for p in a.pointers))
        correct = gold_found == len(q.gold) and false_pointers == 0
    else:  # undocumented: the right answer is no pointer at all
        correct = not a.pointers
    return QuestionScore(
        q.id, q.kind, correct, True, a.output_bytes, tokens(a.output_bytes), false_pointers, tempting_hits, gold_found, len(q.gold)
    )


def _ratio(num: int, den: int) -> float | None:
    return None if den == 0 else num / den


def summarise(scores: list[QuestionScore]) -> dict[str, Any]:
    kinds: dict[str, Any] = {}
    for kind in KINDS:
        rows = [s for s in scores if s.kind == kind]
        if not rows:
            continue
        correct = sum(1 for s in rows if s.correct)
        total_tokens = sum(s.tokens for s in rows)
        predicted = sum(s.gold_found + s.false_pointers for s in rows) if kind == "names" else None
        entry: dict[str, Any] = {
            "questions": len(rows),
            "answered": sum(1 for s in rows if s.answered),
            "correct": correct,
            "bytes": sum(s.bytes for s in rows),
            "tokens": total_tokens,
            "tokens_per_correct": None if correct == 0 else round(total_tokens / correct, 1),
            "false_pointers": sum(s.false_pointers for s in rows),
            "tempting_hits": sum(s.tempting_hits for s in rows),
        }
        if kind == "names":
            found = sum(s.gold_found for s in rows)
            entry["recall"] = _ratio(found, sum(s.gold_total for s in rows))
            entry["precision"] = _ratio(found, predicted or 0)
            entry["macro_recall"] = sum(s.gold_found / s.gold_total for s in rows if s.gold_total) / len(rows)
        kinds[kind] = entry
    correct_all = sum(1 for s in scores if s.correct and s.kind in DESIGN_COUNTS)
    tokens_all = sum(s.tokens for s in scores if s.kind in DESIGN_COUNTS)
    return {
        "kinds": kinds,
        "design_correct": correct_all,
        "design_tokens": tokens_all,
        "tokens_per_correct": None if correct_all == 0 else tokens_all / correct_all,
    }


def bars(summary: dict[str, Any], baseline: dict[str, Any] | None) -> list[tuple[str, str, bool | None]]:
    """(bar, measured, met); met is None where this scorer cannot measure it."""
    kinds: dict[str, Any] = summary["kinds"]
    out: list[tuple[str, str, bool | None]] = []
    ex = kinds.get("explains")
    if ex:
        out.append((f"explains: gold section in the first {TOP_N} lines for >= {BAR_EXPLAINS_TOP3} of 20", f"{ex['correct']} of {ex['questions']}", ex["correct"] >= BAR_EXPLAINS_TOP3))
    sa = kinds.get("says")
    if sa:
        out.append((f"says: gold lines printed with the right numbers for >= {BAR_SAYS_EXACT} of 20", f"{sa['correct']} of {sa['questions']}", sa["correct"] >= BAR_SAYS_EXACT))
    na = kinds.get("names")
    if na:
        recall = na["recall"]
        out.append((f"names: recall >= {BAR_NAMES_RECALL}", "n/a" if recall is None else f"{recall:.3f} (precision {na['precision'] if na['precision'] is None else round(na['precision'], 3)})", None if recall is None else recall >= BAR_NAMES_RECALL))
    mine = summary["tokens_per_correct"]
    if baseline is None:
        out.append((f"tokens per correct answer <= {BAR_TOKEN_RATIO} x the grep baseline", "no baseline given (--baseline)", None))
    else:
        theirs = baseline["tokens_per_correct"]
        if mine is None or theirs is None or theirs == 0:
            out.append((f"tokens per correct answer <= {BAR_TOKEN_RATIO} x the grep baseline", "n/a (no correct answer in one arm)", None))
        else:
            ratio = mine / theirs
            out.append((f"tokens per correct answer <= {BAR_TOKEN_RATIO} x the grep baseline", f"{mine:.1f} / {theirs:.1f} = {ratio:.3f}", ratio <= BAR_TOKEN_RATIO))
    out.append(("edges: precision bars per evidence kind (300 edges judged by a person)", "not measured by this scorer", None))
    out.append(("overview: map within 1,500 tokens, every community name an existing path", "not measured by this scorer", None))
    return out


def score(questions: list[Question], answers: dict[str, Answer]) -> tuple[list[QuestionScore], dict[str, Any]]:
    scores = [score_one(q, answers.get(q.id)) for q in questions]
    return scores, summarise(scores)


# ------------------------------------------------------------------------- CLI


def _cmd_check(args: argparse.Namespace) -> int:
    questions = load_questions(Path(args.questions))
    counts = {k: sum(1 for q in questions if q.kind == k) for k in KINDS}
    for k in KINDS:
        print(f"{k}: {counts[k]}")
    print(f"total: {len(questions)}")
    short = [f"{k} has {counts[k]}, the design asks {n}" for k, n in DESIGN_COUNTS.items() if counts[k] != n]
    for msg in short:
        print(f"MISMATCH: {msg}")
    return 1 if short else 0


def _cmd_verify(args: argparse.Namespace) -> int:
    questions = load_questions(Path(args.questions))
    checked, problems = verify(questions, Path(args.repo), args.commit)
    for p in problems:
        print(p)
    print(f"verified {checked} pointers in {len(questions)} questions at {args.commit}: {len(problems)} problem(s)")
    return 1 if problems or checked == 0 else 0


def _cmd_score(args: argparse.Namespace) -> int:
    questions = load_questions(Path(args.questions))
    scores, summary = score(questions, load_answers(Path(args.answers)))
    baseline = None
    if args.baseline:
        _, baseline = score(questions, load_answers(Path(args.baseline)))
    result = bars(summary, baseline)
    if args.json:
        print(json.dumps({
            "summary": summary,
            "baseline": baseline,
            "bars": [{"bar": b, "measured": m, "met": ok} for b, m, ok in result],
            "questions": [s.__dict__ for s in scores],
        }, indent=2, sort_keys=True))
        return 0
    print("id\tkind\tcorrect\tbytes\ttokens\tfalse\ttempting\tgold_found")
    for s in scores:
        print(f"{s.id}\t{s.kind}\t{'yes' if s.correct else ('no' if s.answered else 'unanswered')}\t{s.bytes}\t{s.tokens}\t{s.false_pointers}\t{s.tempting_hits}\t{s.gold_found}/{s.gold_total}")
    print()
    for kind, entry in summary["kinds"].items():
        print(f"{kind}: " + ", ".join(f"{k}={v}" for k, v in entry.items()))
    print()
    for bar, measured, ok in result:
        verdict = "not measured" if ok is None else ("MET" if ok else "MISSED")
        print(f"[{verdict}] {bar}: {measured}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "verify", "score"):
        p = sub.add_parser(name)
        p.add_argument("--questions", default=str(DEFAULT_QUESTIONS))
        if name == "verify":
            p.add_argument("--repo", default=str(HERE.parents[1]))
            p.add_argument("--commit", default=_commit_from_readme())
        if name == "score":
            p.add_argument("--answers", required=True)
            p.add_argument("--baseline")
            p.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            return _cmd_check(args)
        if args.command == "verify":
            return _cmd_verify(args)
        return _cmd_score(args)
    except (QuestionError, OSError) as exc:
        print(f"score.py: {exc}", file=sys.stderr)
        return 2


def _commit_from_readme() -> str:
    """The commit README.md names on its `Gold commit:` line, else HEAD."""
    readme = HERE / "README.md"
    if readme.is_file():
        m = re.search(r"^Gold commit: `([0-9a-f]{7,40})`", readme.read_text(encoding="utf-8"), re.M)
        if m:
            return m.group(1)
    return "HEAD"


if __name__ == "__main__":
    sys.exit(main())
