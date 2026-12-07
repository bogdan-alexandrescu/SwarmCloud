"""The document layer's offline scorer and question set (benchmarks/document-layer/).

docs/design/document-layer.md ("How it will be measured before it is turned
on") asks for a fixed question set with gold answers, committed before the
extractor's first run, and bars set before any run. What is pinned here:

  * the committed set has the design's counts (20 per measured kind) and every
    question carries what its kind's measure needs;
  * the heading parser the verifier uses finds ATX and setext headings, skips
    fences and front matter, and gives each section its own and subtree range;
  * a gold pointer that names a wrong heading, runs outside its section or
    does not hold its evidence is refused;
  * the scorer applies the design's measures: a gold section within the first
    three lines, the gold lines covered, recall and precision against the
    hand-built set, "not documented" answered with no pointer, tokens as
    ceil(bytes / 4), and the bars at the design's numbers.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
BENCH = ROOT / "benchmarks" / "document-layer"
SCORER = BENCH / "score.py"
QUESTIONS = BENCH / "questions.jsonl"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("document_layer_score", SCORER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


score = _load()

DOC = "\n".join(
    [
        "---",  # 1 front matter
        "title: x",  # 2
        "---",  # 3
        "# Top",  # 4
        "intro line",  # 5
        "## Alpha",  # 6
        "alpha must hold",  # 7
        "```",  # 8
        "# not a heading",  # 9
        "```",  # 10
        "### Deep",  # 11
        "",  # 12
        "Setext two",  # 13
        "----------",  # 14
        "setext body",  # 15
        "## Beta",  # 16
        "beta body",  # 17
    ]
) + "\n"


def _q(**kw: Any) -> str:
    base: dict[str, Any] = {"id": "q1", "kind": "explains", "question": "where?", "gold": [], "tempting": []}
    base.update(kw)
    return json.dumps(base)


def _gold(path: str = "d.md", lines: tuple[int, int] = (6, 10), heading_line: int = 6) -> dict[str, Any]:
    return {"path": path, "heading": ["Top", "Alpha"], "heading_line": heading_line, "lines": list(lines), "evidence": "alpha must hold"}


def _write(tmp_path: Path, name: str, rows: list[str]) -> Path:
    p = tmp_path / name
    p.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return p


# ------------------------------------------------------------ committed set


def test_committed_set_has_the_design_counts() -> None:
    questions = score.load_questions(QUESTIONS)
    counts = {k: sum(1 for q in questions if q.kind == k) for k in score.KINDS}
    assert {k: counts[k] for k in score.DESIGN_COUNTS} == {"explains": 20, "says": 20, "names": 20}
    assert counts["undocumented"] >= 1
    assert score.main(["check", "--questions", str(QUESTIONS)]) == 0


def test_committed_set_carries_each_kinds_fields() -> None:
    rows = [json.loads(line) for line in QUESTIONS.read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:
        assert row["question"].strip(), row["id"]
        assert row["id"].startswith(row["kind"] + "-"), row["id"]
        for p in row["tempting"]:
            assert p.get("why"), f"{row['id']}: a tempting pointer says why it is wrong"
        if row["kind"] == "says":
            assert row["requirement"].strip()
        if row["kind"] == "names":
            assert row["subject"].strip()
        if row["kind"] == "undocumented":
            assert row["gold"] == [] and row["answer"] == "not documented"
    # The brief's mix: every trait the design and brief name occurs.
    traits = {t for row in rows for t in row["traits"]}
    assert {"where", "rule", "how-to", "nested", "odd-title", "tempting", "file", "symbol"} <= traits


def test_readme_names_the_gold_commit_and_the_bars() -> None:
    readme = (BENCH / "README.md").read_text(encoding="utf-8")
    assert score._commit_from_readme() != "HEAD"
    for bar in ("at least 16 of 20", "at least 19 of 20", "Recall of at least 0.8", "at most 0.6 times"):
        assert bar in readme


# ------------------------------------------------------------ heading parser


def test_headings_skip_fences_and_front_matter_and_read_setext() -> None:
    hs = score.headings(DOC)
    assert [(h.line, h.level, h.text) for h in hs] == [
        (4, 1, "Top"),
        (6, 2, "Alpha"),
        (11, 3, "Deep"),
        (13, 2, "Setext two"),
        (16, 2, "Beta"),
    ]
    alpha = hs[1]
    assert alpha.path == ("Top", "Alpha")
    assert (alpha.own_end, alpha.subtree_end) == (10, 12)
    assert hs[2].path == ("Top", "Alpha", "Deep")
    assert (hs[0].own_end, hs[0].subtree_end) == (5, 17)


def test_verify_pointer_accepts_a_true_pointer_and_names_each_defect() -> None:
    good = score._pointer(_gold(), "t", full=True)
    assert score.verify_pointer(good, DOC) == []
    wrong_line = score._pointer(_gold(heading_line=7), "t", full=True)
    assert "is not a heading" in score.verify_pointer(wrong_line, DOC)[0]
    outside = score._pointer(_gold(lines=(6, 16)), "t", full=True)
    assert any("outside the section" in p for p in score.verify_pointer(outside, DOC))
    no_evidence = score._pointer({**_gold(), "lines": [11, 12]}, "t", full=True)
    assert any("do not hold the evidence" in p for p in score.verify_pointer(no_evidence, DOC))
    wrong_path = score._pointer({**_gold(), "heading": ["Top", "Beta"]}, "t", full=True)
    assert any("heading path" in p for p in score.verify_pointer(wrong_path, DOC))


def test_verify_reads_the_named_commit_not_the_working_tree(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "d.md").write_text(DOC, encoding="utf-8")
    subprocess.run([*git, "add", "d.md"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "doc"], check=True)
    sha = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    (repo / "d.md").write_text("# Gone\n", encoding="utf-8")  # the tree moves on; the commit does not
    qs = _write(tmp_path, "q.jsonl", [_q(gold=[_gold()]), _q(id="q2", gold=[_gold(path="missing.md")])])
    checked, problems = score.verify(score.load_questions(qs), repo, sha)
    assert checked == 2
    assert problems == [f"q2 gold: missing.md does not exist at {sha}"]


# ------------------------------------------------------------ question file


@pytest.mark.parametrize(
    ("row", "message"),
    [
        (_q(kind="nope", gold=[_gold()]), "kind must be one of"),
        (_q(gold=[]), "no gold pointer"),
        (_q(kind="undocumented", gold=[_gold()]), "has no gold pointer"),
        (_q(kind="says", gold=[_gold()]), "states its one requirement"),
        (_q(kind="names", gold=[_gold()]), "states its subject"),
        (_q(gold=[_gold()] * 4), "one to three gold sections"),
        (_q(gold=[{**_gold(), "evidence": ""}]), "needs heading, heading_line and evidence"),
        (_q(gold=[{**_gold(), "lines": [9, 3]}]), "run backwards"),
        (_q(gold=[_gold()], traits=["vibes"]), "unknown trait"),
    ],
)
def test_malformed_questions_are_refused(tmp_path: Path, row: str, message: str) -> None:
    path = _write(tmp_path, "q.jsonl", [row])
    with pytest.raises(score.QuestionError, match=message):
        score.load_questions(path)


def test_duplicate_ids_are_refused(tmp_path: Path) -> None:
    path = _write(tmp_path, "q.jsonl", [_q(gold=[_gold()]), _q(gold=[_gold()])])
    with pytest.raises(score.QuestionError, match="duplicate id"):
        score.load_questions(path)


# ------------------------------------------------------------ scoring


def _questions(tmp_path: Path) -> list[Any]:
    rows = [
        _q(id="e1", gold=[_gold()], tempting=[{**_gold(lines=(16, 17), heading_line=16), "heading": ["Top", "Beta"], "evidence": "beta body"}]),
        _q(id="s1", kind="says", requirement="alpha holds", gold=[{**_gold(), "lines": [7, 7]}]),
        _q(id="n1", kind="names", subject="x.py", gold=[_gold(), {**_gold(path="e.md")}]),
        _q(id="u1", kind="undocumented"),
    ]
    return score.load_questions(_write(tmp_path, "q.jsonl", rows))


def _ans(qid: str, *ptrs: tuple[str, int, int], **kw: Any) -> str:
    return json.dumps({"id": qid, "pointers": [{"path": p, "lines": [a, b]} for p, a, b in ptrs], **kw})


def test_explains_counts_only_the_first_three_lines(tmp_path: Path) -> None:
    qs = _questions(tmp_path)
    hit = score.load_answers(_write(tmp_path, "a.jsonl", [_ans("e1", ("x.md", 1, 2), ("d.md", 16, 17), ("d.md", 8, 9))]))
    s = score.score_one(qs[0], hit["e1"])
    assert s.correct and s.false_pointers == 2 and s.tempting_hits == 1
    late = score.load_answers(_write(tmp_path, "b.jsonl", [_ans("e1", ("x.md", 1, 2), ("x.md", 3, 4), ("x.md", 5, 6), ("d.md", 6, 10))]))
    assert not score.score_one(qs[0], late["e1"]).correct


def test_says_needs_the_gold_lines_covered_and_printed(tmp_path: Path) -> None:
    qs = _questions(tmp_path)
    answers = score.load_answers(
        _write(
            tmp_path,
            "a.jsonl",
            [
                _ans("s1", ("d.md", 6, 10), output="7: alpha must hold"),
            ],
        )
    )
    assert score.score_one(qs[1], answers["s1"]).correct
    partial = score.load_answers(_write(tmp_path, "b.jsonl", [_ans("s1", ("d.md", 8, 10))]))
    assert not score.score_one(qs[1], partial["s1"]).correct
    wrong_text = score.load_answers(_write(tmp_path, "c.jsonl", [_ans("s1", ("d.md", 6, 10), output="something else")]))
    assert not score.score_one(qs[1], wrong_text["s1"]).correct


def test_names_recall_precision_and_undocumented(tmp_path: Path) -> None:
    qs = _questions(tmp_path)
    answers = score.load_answers(
        _write(
            tmp_path,
            "a.jsonl",
            [
                _ans("n1", ("d.md", 7, 7), ("z.md", 1, 1), output_bytes=10),
                _ans("u1", ("d.md", 1, 2), output_bytes=5),
            ],
        )
    )
    scores, summary = score.score(qs, answers)
    names = summary["kinds"]["names"]
    assert (names["recall"], names["precision"]) == (0.5, 0.5)
    assert names["tokens"] == 3  # ceil(10 / 4)
    assert summary["kinds"]["undocumented"]["false_pointers"] == 1
    assert not [s for s in scores if s.id == "u1"][0].correct
    unknown = score.load_answers(_write(tmp_path, "b.jsonl", [_ans("u1", unknown=True)]))
    assert score.score_one(qs[3], unknown["u1"]).correct
    # An unanswered question is wrong and costs nothing.
    assert [s for s in scores if s.id == "e1"][0].answered is False


def test_bars_use_the_design_numbers() -> None:
    def summary(ex: int, sa: int, recall: float, tpc: float | None) -> dict[str, Any]:
        return {
            "kinds": {
                "explains": {"correct": ex, "questions": 20},
                "says": {"correct": sa, "questions": 20},
                "names": {"recall": recall, "precision": 1.0},
            },
            "tokens_per_correct": tpc,
        }

    met = score.bars(summary(16, 19, 0.8, 60.0), {"tokens_per_correct": 100.0})
    assert [ok for _, _, ok in met] == [True, True, True, True, None, None]
    missed = score.bars(summary(15, 18, 0.79, 61.0), {"tokens_per_correct": 100.0})
    assert [ok for _, _, ok in missed][:4] == [False, False, False, False]
    assert score.bars(summary(16, 19, 0.8, 60.0), None)[3][2] is None


def test_cli_score_prints_measures_and_bars(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    qs = _write(tmp_path, "q.jsonl", [_q(id="e1", gold=[_gold()])])
    answers = _write(tmp_path, "a.jsonl", [_ans("e1", ("d.md", 6, 10), output_bytes=40)])
    baseline = _write(tmp_path, "b.jsonl", [_ans("e1", ("d.md", 6, 10), output_bytes=400)])
    assert score.main(["score", "--questions", str(qs), "--answers", str(answers), "--baseline", str(baseline)]) == 0
    out = capsys.readouterr().out
    assert "e1\texplains\tyes\t40\t10\t0\t0\t1/1" in out
    assert "[MISSED] explains" in out  # 1 of 1 is under the bar of 16
    assert "[MET] tokens per correct answer" in out  # 10 / 100
    assert "[not measured] edges" in out
    assert score.main(["score", "--questions", str(qs), "--answers", str(answers), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["design_correct"] == 1
    bad = _write(tmp_path, "bad.jsonl", ["not json"])
    assert score.main(["score", "--questions", str(qs), "--answers", str(bad)]) == 2
