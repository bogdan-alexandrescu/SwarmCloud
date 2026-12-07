#!/usr/bin/env python3
"""Offline scorer for the document-layer question set.

WHAT THIS IS
------------
docs/design/document-layer.md, "How it will be measured before it is turned
on", asks for a fixed question set with gold answers, committed before the
layer is built, and bars set before any run. This file is the offline half of
that measurement: it reads the question set (questions.jsonl beside it) and a
file of answers, and prints the measures the design names against the bars the
design sets. It runs no extractor, no lookup and no model, needs no network and
no credentials, and imports only the standard library.

    score.py score   --questions Q --answers A [--baseline B]
                     [--edges J] [--overview MAP] [--community-names N --root R]
    score.py check-gold --questions Q [--root R]

`score` prints one line per measure and a verdict per bar; it exits 1 when a
bar that was measured is missed, 0 when every measured bar is met, and 2 on a
usage or input error. A bar with nothing to measure is printed as NOT MEASURED,
never as met.

`check-gold` re-verifies every gold and wrong pointer against the repository
at the commit the questions name (`git show <commit>:<path>`): the file exists,
the heading path exists, the stored line ranges are that section's, and the
evidence text sits on the stated lines. It is the check the README says was
run; it sections Markdown with the plain rules below, not with the extractor
under test.

THE ANSWERS FILE
----------------
JSON Lines, one object per answered question:

    {"id": "explains-01",
     "pointers": [{"path": "CONTRACT.md", "lines": [10, 20],
                   "heading": ["Contract", "Invariants"], "id": "..."}],
     "not_documented": false,
     "output": "the exact text the tool printed for this question",
     "bytes": 1234}

`pointers` are in the order printed (rank 1 first). `heading` and `id` are
optional; `lines` is required. `output` is the printed answer; its UTF-8 size
is the answer size. `bytes` is used only when `output` is absent. Tokens are
counted as the context pack counts them, ceil(bytes / 4). A question with no
line in the answers file is scored as unanswered (wrong, zero bytes).

HOW A POINTER MATCHES A GOLD SECTION
------------------------------------
Same path, and one of: the same section id; the same heading path (compared
case-insensitively, whitespace collapsed); or a line range that starts at or
after the gold section's heading line and ends at or before the end of its
subtree. So a pointer to the gold section or to one of its subsections is a
hit; a pointer to the whole file or to a parent section is not.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
QUESTIONS = HERE / "questions.jsonl"

EXPLAINS = "which-doc-explains"
SAYS = "what-section-says"
NAMES = "which-sections-name"
KINDS = (EXPLAINS, SAYS, NAMES)
TRAITS = (
    "where-documented",
    "rule",
    "how-to",
    "nested",
    "tempting-wrong",
    "not-documented",
)
QUESTIONS_PER_KIND = 20

# The bars, as docs/design/document-layer.md states them. The README copies the
# design's text verbatim; these are the numbers in it.
BAR_EXPLAINS_HITS = 16  # "for at least 16 of 20"
BAR_SAYS_CORRECT = 19  # "for at least 19 of 20"
BAR_NAMES_RECALL = 0.8  # "Recall of at least 0.8"
BAR_TOKEN_RATIO = 0.6  # "at most 0.6 times those of the same questions ... grep"
BAR_OVERVIEW_TOKENS = 1500  # "The map within 1,500 tokens"
STRICT_EDGE_KINDS = ("link", "link-anchor", "code-path", "code-symbol-id")
BAR_STRICT_EDGE_PRECISION = 0.98
BAR_OTHER_EDGE_PRECISION = 0.85
TOP_N = 3  # "first three lines"

_ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_ATX_CLOSE = re.compile(r"[ \t]+#+[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_NUMBERED = re.compile(r"^\s*(\d+)\s*(?:[:|\t]|\s)\s?(.*)$")


class InputError(Exception):
    """A question set or answers file that cannot be scored as given."""


# --------------------------------------------------------------------------
# Sectioning: the plain rules check-gold uses to verify pointers.
# --------------------------------------------------------------------------


@dataclass
class Section:
    """One Markdown section: heading line to the line before the next heading."""

    heading: list[str]
    level: int
    start: int
    end: int
    subtree_end: int
    slug_path: list[str] = field(default_factory=list)


def slug(text: str) -> str:
    """The anchor a renderer gives a heading, GitHub style."""
    text = re.sub(r"`|\*\*|__", "", text).strip().lower()
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def sections(text: str) -> list[Section]:
    """Split Markdown into sections. Fenced code and front matter hold no headings.

    The text before the first heading is a section with an empty heading path
    and level 0 when it holds anything but blank lines.
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    heads: list[tuple[int, int, str]] = []  # (line, level, text)
    fence: str | None = None
    front = bool(lines) and lines[0].strip() == "---"
    prev_text = ""
    for number, line in enumerate(lines, start=1):
        if front:
            if number > 1 and line.strip() in ("---", "..."):
                front = False
            prev_text = ""
            continue
        opened = _FENCE.match(line)
        if fence is not None:
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence):
                fence = None
            prev_text = ""
            continue
        if opened:
            fence = opened.group(1)
            prev_text = ""
            continue
        atx = _ATX.match(line)
        if atx:
            title = _ATX_CLOSE.sub("", atx.group(2) or "").strip()
            heads.append((number, len(atx.group(1)), title))
            prev_text = ""
            continue
        setext = _SETEXT.match(line)
        if setext and prev_text.strip() and not prev_text.startswith((" " * 4, "\t", ">", "-", "*", "|")):
            level = 1 if setext.group(1)[0] == "=" else 2
            heads.append((number - 1, level, prev_text.strip()))
            prev_text = ""
            continue
        prev_text = line
    total = len(lines)
    out: list[Section] = []
    first = heads[0][0] if heads else total + 1
    if any(line.strip() for line in lines[: first - 1]):
        out.append(Section([], 0, 1, first - 1, first - 1, []))
    stack: list[tuple[int, str, str]] = []  # (level, text, slug)
    seen: dict[tuple[str, ...], dict[str, int]] = {}
    for index, (start, level, title) in enumerate(heads):
        end = heads[index + 1][0] - 1 if index + 1 < len(heads) else total
        sub_end = total
        for later_start, later_level, _ in heads[index + 1 :]:
            if later_level <= level:
                sub_end = later_start - 1
                break
        while stack and stack[-1][0] >= level:
            stack.pop()
        parent = tuple(s for _, _, s in stack)
        base = slug(title)
        counts = seen.setdefault(parent, {})
        counts[base] = counts.get(base, 0) + 1
        mine = base if counts[base] == 1 else f"{base}-{counts[base]}"
        stack.append((level, title, mine))
        out.append(
            Section(
                [t for _, t, _ in stack],
                level,
                start,
                end,
                sub_end,
                [s for _, _, s in stack],
            )
        )
    return out


def section_id(path: str, section: Section) -> str:
    return f"{path}#{'/'.join(section.slug_path)}"


def _norm_heading(heading: Any) -> tuple[str, ...]:
    if isinstance(heading, str):
        parts: Iterable[str] = heading.split(" > ")
    elif isinstance(heading, list):
        parts = [str(p) for p in heading]
    else:
        return ()
    return tuple(" ".join(p.split()).lower() for p in parts)


# --------------------------------------------------------------------------
# Loading.
# --------------------------------------------------------------------------


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InputError(f"{path}: {exc.strerror}") from exc
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise InputError(f"{path}:{number}: not JSON: {exc.msg}") from exc
        if not isinstance(row, dict):
            raise InputError(f"{path}:{number}: a line must be a JSON object")
        rows.append(row)
    return rows


def _check_pointer(where: str, pointer: Any, gold: bool) -> None:
    if not isinstance(pointer, dict):
        raise InputError(f"{where}: a pointer must be an object")
    if not isinstance(pointer.get("path"), str) or not pointer["path"]:
        raise InputError(f"{where}: a pointer needs a path")
    lines = pointer.get("lines")
    if (
        not isinstance(lines, list)
        or len(lines) != 2
        or not all(isinstance(n, int) for n in lines)
        or not 1 <= lines[0] <= lines[1]
    ):
        raise InputError(f"{where}: lines must be [first, last] with 1 <= first <= last")
    if gold:
        for key in ("heading", "id", "subtree_end", "evidence"):
            if key not in pointer:
                raise InputError(f"{where}: a gold pointer needs {key}")
        if not isinstance(pointer["subtree_end"], int) or pointer["subtree_end"] < lines[1]:
            raise InputError(f"{where}: subtree_end must be at or after the section's last line")


def load_questions(path: Path) -> tuple[str, list[dict[str, Any]]]:
    """Read and validate the question set. Returns (commit, questions)."""
    rows = _read_jsonl(path)
    if not rows:
        raise InputError(f"{path}: no questions")
    commits = {row.get("commit") for row in rows}
    if len(commits) != 1 or not isinstance(next(iter(commits)), str):
        raise InputError(f"{path}: every question must name the same commit")
    seen: set[str] = set()
    for row in rows:
        qid = row.get("id")
        if not isinstance(qid, str) or not qid:
            raise InputError(f"{path}: a question needs an id")
        if qid in seen:
            raise InputError(f"{path}: duplicate id {qid}")
        seen.add(qid)
        if row.get("kind") not in KINDS:
            raise InputError(f"{qid}: kind must be one of {', '.join(KINDS)}")
        if not isinstance(row.get("question"), str) or not row["question"].strip():
            raise InputError(f"{qid}: needs the question text")
        traits = row.get("traits", [])
        if not isinstance(traits, list) or any(t not in TRAITS for t in traits):
            raise InputError(f"{qid}: traits must be drawn from {', '.join(TRAITS)}")
        gold = row.get("gold")
        if not isinstance(gold, list):
            raise InputError(f"{qid}: gold must be a list (empty means not documented)")
        if ("not-documented" in traits) != (not gold):
            raise InputError(f"{qid}: an empty gold list and the not-documented trait go together")
        for pointer in gold:
            _check_pointer(f"{qid} gold", pointer, gold=True)
        for pointer in row.get("wrong", []):
            _check_pointer(f"{qid} wrong", pointer, gold=False)
        if row["kind"] == EXPLAINS and len(gold) > 3:
            raise InputError(f"{qid}: a which-doc-explains gold answer is one to three sections")
        if row["kind"] == SAYS:
            if len(gold) != 1:
                raise InputError(f"{qid}: a what-section-says question names one section")
            req = row.get("requirement_lines")
            g = gold[0]
            if (
                not isinstance(req, list)
                or len(req) != 2
                or not all(isinstance(n, int) for n in req)
                or not g["lines"][0] <= req[0] <= req[1] <= g["lines"][1]
            ):
                raise InputError(f"{qid}: requirement_lines must lie inside the gold section")
            if not isinstance(row.get("requirement"), str) or not row["requirement"]:
                raise InputError(f"{qid}: needs the requirement in words")
        if row["kind"] == NAMES and not isinstance(row.get("subject"), dict):
            raise InputError(f"{qid}: a which-sections-name question needs its subject")
    return str(next(iter(commits))), rows


def load_answers(path: Path) -> dict[str, dict[str, Any]]:
    answers: dict[str, dict[str, Any]] = {}
    for row in _read_jsonl(path):
        qid = row.get("id")
        if not isinstance(qid, str):
            raise InputError(f"{path}: an answer needs the question's id")
        if qid in answers:
            raise InputError(f"{path}: two answers for {qid}")
        pointers = row.get("pointers", [])
        if not isinstance(pointers, list):
            raise InputError(f"{qid}: pointers must be a list")
        for pointer in pointers:
            _check_pointer(f"{qid} answer", pointer, gold=False)
        answers[qid] = row
    return answers


# --------------------------------------------------------------------------
# Scoring.
# --------------------------------------------------------------------------


def matches(pointer: dict[str, Any], gold: dict[str, Any]) -> bool:
    """Whether an answer pointer names a gold section (module docstring rule)."""
    if pointer.get("path") != gold["path"]:
        return False
    if pointer.get("id") and pointer["id"] == gold["id"]:
        return True
    heading = _norm_heading(pointer.get("heading"))
    if heading and heading == _norm_heading(gold["heading"]):
        return True
    first, last = pointer["lines"]
    return gold["lines"][0] <= first and last <= gold["subtree_end"]


def answer_bytes(answer: dict[str, Any] | None) -> int:
    if answer is None:
        return 0
    output = answer.get("output")
    if isinstance(output, str):
        return len(output.encode("utf-8"))
    size = answer.get("bytes")
    return size if isinstance(size, int) and size >= 0 else 0


def tokens(size: int) -> int:
    """Tokens as the context pack counts them: ceil(bytes / 4)."""
    return math.ceil(size / 4)


def printed_lines(output: str) -> dict[int, str]:
    """Line number -> text, from output printed as `N: text`, `N | text` or `N<TAB>text`."""
    found: dict[int, str] = {}
    for line in output.splitlines():
        hit = _NUMBERED.match(line)
        if hit:
            found.setdefault(int(hit.group(1)), hit.group(2))
    return found


@dataclass
class Verdict:
    qid: str
    kind: str
    correct: bool
    size: int
    false_pointers: int = 0
    tempting_taken: int = 0
    gold_found: int = 0
    gold_total: int = 0
    pointers_counted: int = 0
    note: str = ""


def _is_wrong_pick(pointer: dict[str, Any], question: dict[str, Any]) -> bool:
    return any(
        pointer.get("path") == w["path"]
        and pointer["lines"][0] <= w["lines"][1]
        and w["lines"][0] <= pointer["lines"][1]
        for w in question.get("wrong", [])
    )


def score_question(question: dict[str, Any], answer: dict[str, Any] | None) -> Verdict:
    kind = question["kind"]
    gold: list[dict[str, Any]] = question["gold"]
    size = answer_bytes(answer)
    pointers: list[dict[str, Any]] = list(answer.get("pointers", [])) if answer else []
    said_none = bool(answer and answer.get("not_documented")) or (answer is not None and not pointers)
    verdict = Verdict(question["id"], kind, False, size, gold_total=len(gold))
    if answer is None:
        verdict.note = "unanswered"
        return verdict
    counted = pointers[:TOP_N] if kind == EXPLAINS else pointers
    verdict.pointers_counted = len(counted)
    for pointer in counted:
        if not any(matches(pointer, g) for g in gold):
            verdict.false_pointers += 1
            if _is_wrong_pick(pointer, question):
                verdict.tempting_taken += 1
    if not gold:
        verdict.correct = said_none and not pointers
        verdict.note = "not documented: right answer is no pointer"
        return verdict
    verdict.gold_found = sum(1 for g in gold if any(matches(p, g) for p in counted))
    if kind == EXPLAINS:
        verdict.correct = verdict.gold_found > 0
    elif kind == SAYS:
        verdict.correct = _says_correct(question, answer, pointers)
    else:
        verdict.correct = verdict.gold_found == len(gold) and verdict.false_pointers == 0
    return verdict


def _says_correct(question: dict[str, Any], answer: dict[str, Any], pointers: list[dict[str, Any]]) -> bool:
    """The gold lines printed with the right numbers, the requirement on them."""
    first, last = question["requirement_lines"]
    output = answer.get("output")
    if isinstance(output, str):
        shown = printed_lines(output)
        if any(n not in shown for n in range(first, last + 1)):
            return False
        text = " ".join(" ".join(shown[n].split()) for n in range(first, last + 1))
        evidence = " ".join(str(question["gold"][0]["evidence"]).split())
        return evidence in text
    # No printed text: only the range can be judged.
    return any(
        p["path"] == question["gold"][0]["path"] and p["lines"][0] <= first and last <= p["lines"][1]
        for p in pointers
    )


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)

    def say(self, text: str) -> None:
        self.lines.append(text)

    def bar(self, name: str, value: str, met: bool | None, rule: str) -> None:
        state = "NOT MEASURED" if met is None else ("met" if met else "MISSED")
        self.lines.append(f"BAR {name}: {value} ({rule}): {state}")
        if met is False:
            self.missed.append(name)


def _verdicts(questions: Sequence[dict[str, Any]], answers: dict[str, dict[str, Any]]) -> list[Verdict]:
    return [score_question(q, answers.get(q["id"])) for q in questions]


def score(
    questions: Sequence[dict[str, Any]],
    answers: dict[str, dict[str, Any]],
    baseline: dict[str, dict[str, Any]] | None = None,
    edges: list[dict[str, Any]] | None = None,
    overview: str | None = None,
    community_names: list[str] | None = None,
    root: Path | None = None,
) -> Report:
    report = Report()
    known = {q["id"] for q in questions}
    extra = sorted(set(answers) - known)
    if extra:
        raise InputError(f"answers for unknown questions: {', '.join(extra)}")
    verdicts = _verdicts(questions, answers)
    for v in verdicts:
        report.say(
            f"{v.qid} {v.kind} {'right' if v.correct else 'WRONG'} bytes={v.size} "
            f"tokens={tokens(v.size)} false_pointers={v.false_pointers} "
            f"tempting_wrong={v.tempting_taken} gold={v.gold_found}/{v.gold_total}"
            + (f" ({v.note})" if v.note else "")
        )
    for kind in KINDS:
        mine = [v for v in verdicts if v.kind == kind]
        if not mine:
            continue
        size = sum(v.size for v in mine)
        report.say(
            f"{kind}: {sum(v.correct for v in mine)}/{len(mine)} right, "
            f"{sum(v.false_pointers for v in mine)} false pointers "
            f"({sum(v.tempting_taken for v in mine)} on a tempting wrong document), "
            f"{size} bytes, ~{tokens(size)} tokens, "
            f"{sum(1 for v in mine if v.note == 'unanswered')} unanswered"
        )
    explains = [v for v in verdicts if v.kind == EXPLAINS]
    report.bar(
        "which-doc-explains",
        f"{sum(v.correct for v in explains)}/{len(explains)}",
        sum(v.correct for v in explains) >= BAR_EXPLAINS_HITS if explains else None,
        f"gold section in the first {TOP_N} lines for at least {BAR_EXPLAINS_HITS} of 20",
    )
    says = [v for v in verdicts if v.kind == SAYS]
    report.bar(
        "what-section-says",
        f"{sum(v.correct for v in says)}/{len(says)}",
        sum(v.correct for v in says) >= BAR_SAYS_CORRECT if says else None,
        f"gold lines printed with the right numbers for at least {BAR_SAYS_CORRECT} of 20",
    )
    names = [v for v in verdicts if v.kind == NAMES]
    found = sum(v.gold_found for v in names)
    total = sum(v.gold_total for v in names)
    counted = sum(v.pointers_counted for v in names)
    precision = (counted - sum(v.false_pointers for v in names)) / counted if counted else None
    report.say(
        "which-sections-name: precision "
        + (f"{precision:.3f}" if precision is not None else "n/a (no pointers)")
        + f" over {counted} pointers"
    )
    recall = found / total if total else None
    report.bar(
        "which-sections-name recall",
        f"{found}/{total}" + (f" = {recall:.3f}" if recall is not None else ""),
        (recall >= BAR_NAMES_RECALL) if (names and recall is not None) else None,
        f"recall at least {BAR_NAMES_RECALL} against the hand-built sets",
    )
    _token_bar(report, questions, verdicts, baseline)
    _edge_bars(report, edges)
    _overview_bars(report, overview, community_names, root)
    return report


def _token_bar(
    report: Report,
    questions: Sequence[dict[str, Any]],
    verdicts: list[Verdict],
    baseline: dict[str, dict[str, Any]] | None,
) -> None:
    right = sum(v.correct for v in verdicts)
    spent = sum(tokens(v.size) for v in verdicts)
    per = spent / right if right else None
    report.say(
        f"tokens per correct answer: "
        + (f"{per:.1f} ({spent} tokens, {right} right)" if per is not None else f"n/a ({spent} tokens, 0 right)")
    )
    if baseline is None:
        report.bar("tokens", "no baseline given", None, f"at most {BAR_TOKEN_RATIO} x the grep baseline")
        return
    base = _verdicts(questions, baseline)
    base_right = sum(v.correct for v in base)
    base_spent = sum(tokens(v.size) for v in base)
    base_per = base_spent / base_right if base_right else None
    report.say(
        "baseline tokens per correct answer: "
        + (f"{base_per:.1f} ({base_spent} tokens, {base_right} right)" if base_per else "n/a (0 right)")
    )
    if per is None or not base_per:
        report.bar("tokens", "ratio undefined (no right answer on one side)", None if base_per is None else False,
                   f"at most {BAR_TOKEN_RATIO} x the grep baseline")
        return
    ratio = per / base_per
    report.bar("tokens", f"{ratio:.3f} x baseline", ratio <= BAR_TOKEN_RATIO, f"at most {BAR_TOKEN_RATIO} x the grep baseline")


def _edge_bars(report: Report, edges: list[dict[str, Any]] | None) -> None:
    if edges is None:
        report.bar("edges", "no judged sample given", None, "precision per evidence kind")
        return
    by_kind: dict[str, list[bool]] = {}
    for number, row in enumerate(edges, start=1):
        kind = row.get("evidence")
        right = row.get("correct")
        if not isinstance(kind, str) or not isinstance(right, bool):
            raise InputError(f"edge judgement {number}: needs evidence (text) and correct (true or false)")
        by_kind.setdefault(kind, []).append(right)
    for kind in sorted(by_kind):
        judged = by_kind[kind]
        value = sum(judged) / len(judged)
        need = BAR_STRICT_EDGE_PRECISION if kind in STRICT_EDGE_KINDS else BAR_OTHER_EDGE_PRECISION
        report.bar(
            f"edges {kind}",
            f"{sum(judged)}/{len(judged)} = {value:.3f}",
            value >= need,
            f"precision at least {need}",
        )


def _overview_bars(report: Report, overview: str | None, names: list[str] | None, root: Path | None) -> None:
    if overview is None:
        report.bar("overview tokens", "no map given", None, f"within {BAR_OVERVIEW_TOKENS} tokens")
    else:
        count = tokens(len(overview.encode("utf-8")))
        report.bar("overview tokens", str(count), count <= BAR_OVERVIEW_TOKENS, f"within {BAR_OVERVIEW_TOKENS} tokens")
    if names is None or root is None:
        report.bar("overview names", "no names or root given", None, "every community name a path that exists")
        return
    missing = [n for n in names if not (root / n).exists()]
    report.bar(
        "overview names",
        f"{len(names) - len(missing)}/{len(names)} exist" + (f"; missing: {', '.join(missing)}" if missing else ""),
        not missing,
        "every community name a path that exists",
    )


# --------------------------------------------------------------------------
# check-gold: re-verify the pointers against the named commit.
# --------------------------------------------------------------------------

Reader = Callable[[str], "str | None"]


def git_reader(root: Path, commit: str) -> Reader:
    def read(path: str) -> str | None:
        done = subprocess.run(
            ["git", "-C", str(root), "show", f"{commit}:{path}"],
            capture_output=True,
            check=False,
        )
        return done.stdout.decode("utf-8") if done.returncode == 0 else None

    return read


def check_pointer(pointer: dict[str, Any], read: Reader, gold: bool) -> list[str]:
    """Problems with one pointer, or an empty list when it holds."""
    path = pointer["path"]
    text = read(path)
    if text is None:
        return [f"{path}: not in the tree at the commit"]
    if not gold:
        total = len(text.split("\n"))
        last = pointer["lines"][1]
        return [] if last <= total else [f"{path}: line {last} is past the end ({total})"]
    wanted = _norm_heading(pointer["heading"])
    found = [s for s in sections(text) if _norm_heading(s.heading) == wanted]
    if len(found) != 1:
        return [f"{path}: heading {' > '.join(pointer['heading'])!r} found {len(found)} times"]
    section = found[0]
    problems: list[str] = []
    if [section.start, section.end] != pointer["lines"]:
        problems.append(f"{path}: section lines are {section.start}-{section.end}, pointer says {pointer['lines']}")
    if section.subtree_end != pointer["subtree_end"]:
        problems.append(f"{path}: subtree ends at {section.subtree_end}, pointer says {pointer['subtree_end']}")
    if section_id(path, section) != pointer["id"]:
        problems.append(f"{path}: id is {section_id(path, section)}, pointer says {pointer['id']}")
    body = text.split("\n")[section.start - 1 : section.end]
    if " ".join(pointer["evidence"].split()) not in " ".join(" ".join(body).split()):
        problems.append(f"{path}: evidence {pointer['evidence']!r} not in the section")
    return problems


def check_gold(questions: Sequence[dict[str, Any]], read: Reader) -> list[str]:
    problems: list[str] = []
    for q in questions:
        for pointer in q["gold"]:
            problems += [f"{q['id']} gold: {p}" for p in check_pointer(pointer, read, gold=True)]
        for pointer in q.get("wrong", []):
            problems += [f"{q['id']} wrong: {p}" for p in check_pointer(pointer, read, gold=False)]
        if q["kind"] == SAYS and q["gold"]:
            text = read(q["gold"][0]["path"]) or ""
            first, last = q["requirement_lines"]
            span = " ".join(" ".join(text.split("\n")[first - 1 : last]).split())
            if " ".join(str(q["gold"][0]["evidence"]).split()) not in span:
                problems.append(f"{q['id']}: evidence is not on requirement_lines {first}-{last}")
    return problems


# --------------------------------------------------------------------------
# Command line.
# --------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score answers to the document-layer question set.")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("score", help="score a file of answers")
    run.add_argument("--questions", type=Path, default=QUESTIONS)
    run.add_argument("--answers", type=Path, required=True)
    run.add_argument("--baseline", type=Path, help="answers from grep and file reads, for the token bar")
    run.add_argument("--edges", type=Path, help="JSON Lines of judged edges: {evidence, correct}")
    run.add_argument("--overview", type=Path, help="the rendered map")
    run.add_argument("--community-names", type=Path, help="one community name per line")
    run.add_argument("--root", type=Path, help="checkout the community names are checked in")
    check = sub.add_parser("check-gold", help="verify gold pointers at the named commit")
    check.add_argument("--questions", type=Path, default=QUESTIONS)
    check.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    try:
        commit, questions = load_questions(args.questions)
        if args.command == "check-gold":
            problems = check_gold(questions, git_reader(args.root, commit))
            for problem in problems:
                print(problem)
            pointers = sum(len(q["gold"]) + len(q.get("wrong", [])) for q in questions)
            print(f"checked {len(questions)} questions, {pointers} pointers at {commit}: {len(problems)} problems",
                  file=sys.stderr)
            return 1 if problems else 0
        report = score(
            questions,
            load_answers(args.answers),
            baseline=load_answers(args.baseline) if args.baseline else None,
            edges=_read_jsonl(args.edges) if args.edges else None,
            overview=args.overview.read_text(encoding="utf-8") if args.overview else None,
            community_names=(
                [n.strip() for n in args.community_names.read_text(encoding="utf-8").splitlines() if n.strip()]
                if args.community_names
                else None
            ),
            root=args.root,
        )
    except (InputError, OSError) as exc:
        print(f"score.py: {exc}", file=sys.stderr)
        return 2
    print("\n".join(report.lines))
    return 1 if report.missed else 0


if __name__ == "__main__":
    sys.exit(main())
