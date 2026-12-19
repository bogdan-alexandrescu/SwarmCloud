"""The worker's repo-index.json problems name every distinct problem (issue 687).

Measured 2026-12-18: an index run's agent wrote hundreds of `test_map`
entries with `"command": ""` and `"truncated": ["test_map (extractor and
index cut)"]`. `indexspec.problems` kept the first 20 errors in field order,
so the ONE repair turn listed 20 `test_map.N.command` lines and nothing else;
the agent fixed those, and the hidden `truncated.0` error failed the run.

Now repeated errors of one list field are one line with a count and the
first concrete location, and a cut list ends with `and N more`, so every
distinct problem reaches the repair turn and the refusal line.

Every assertion carries a MUTATION comment naming the change that turns it red.
"""

from __future__ import annotations

import json
import re
from typing import Any

import repo_index_fixtures as fx


def _problems(document: Any) -> list[str]:
    from agent_worker import indexspec

    return indexspec.problems(json.dumps(document))


def _empty_commands(count: int) -> dict[str, Any]:
    """A valid document given `count` test_map entries whose command is "",
    and a truncated name with words after it -- the 2026-12-18 run."""
    doc = fx.minimal_index("b" * 40)
    doc["test_map"] = [
        {"source": f"src/m{n}.py", "test": f"tests/test_m{n}.py", "evidence": "naming",
         "command": ""}
        for n in range(count)
    ]
    doc["truncated"] = ["test_map (cut)"]
    return doc


def test_a_hidden_truncated_error_reaches_the_repair_turn():
    from agent_worker import indexspec

    found = _problems(_empty_commands(300))
    # MUTATION: keep `errors[:MAX_PROBLEMS]` before collapsing and the 300
    # test_map lines hide this one, as they did on 2026-12-18.
    assert any(line.startswith("truncated.0: ") for line in found), found
    commands = [line for line in found if line.startswith("test_map")]
    # MUTATION: print one line per error again and there are 300 (or 20).
    assert len(commands) == 1, commands
    line = commands[0]
    # MUTATION: render the location as `test_map.*.command` or drop the
    # wildcard and this is red.
    assert line.startswith("test_map[*].command: "), line
    # MUTATION: drop the count or the first concrete location from the line.
    assert "300 entries" in line, line
    assert "first test_map.0.command" in line, line
    assert line == ("test_map[*].command: String should have at least 1 character "
                    "(300 entries, first test_map.0.command)")
    # MUTATION: append the `and N more` line when nothing was cut.
    assert len(found) <= indexspec.MAX_PROBLEMS + 1
    assert not any(line.startswith("and ") for line in found), found


def test_a_count_carries_a_thousands_separator():
    found = _problems(_empty_commands(1300))
    # MUTATION: format the count with `{n}` instead of `{n:,}`.
    assert any("(1,300 entries, first test_map.0.command)" in line for line in found), found


def test_more_than_the_bound_of_distinct_problems_ends_with_and_n_more():
    from agent_worker import indexspec

    doc = fx.minimal_index("b" * 40)
    for n in range(25):
        doc[f"zz{n:02d}"] = 1
    found = _problems(doc)
    # MUTATION: keep every line, or cut to MAX_PROBLEMS without saying so.
    assert len(found) == indexspec.MAX_PROBLEMS + 1, found
    assert all(line.endswith(": Extra inputs are not permitted")
               for line in found[:indexspec.MAX_PROBLEMS]), found
    # MUTATION: count the shown lines, or the errors, instead of the lines not shown.
    assert found[-1] == "and 5 more", found


def test_distinct_problems_spread_over_many_fields_are_cut_the_same_way():
    from agent_worker import indexspec

    doc = fx.minimal_index("b" * 40)
    doc["modules"] = [{"path": "", "language": "py", "files": True, "lines": 1.0,
                       "purpose": "x" * 301, "colour": "red"}]
    doc["notes"] = [{"text": "n" * 301, "source": "a"}, {"text": "", "source": "b"}]
    doc["routes"] = [{"method": "GET"}, {"kind": "grpc", "file": "f"}]
    doc.update({f"zz{n:02d}": 1 for n in range(15)})
    found = _problems(doc)
    distinct = found[:-1]
    assert len(distinct) == indexspec.MAX_PROBLEMS
    assert len(set(distinct)) == len(distinct)
    match = re.fullmatch(r"and (\d+) more", found[-1])
    # MUTATION: drop the `and N more` line and this is red.
    assert match, found
    assert int(match.group(1)) > 0


def test_the_bound_of_distinct_problems_or_fewer_has_no_and_n_more():
    from agent_worker import indexspec

    doc = fx.minimal_index("b" * 40)
    for n in range(indexspec.MAX_PROBLEMS):
        doc[f"zz{n:02d}"] = 1
    found = _problems(doc)
    # MUTATION: append `and 0 more`, or cut one line too early.
    assert len(found) == indexspec.MAX_PROBLEMS, found
    assert not any(line.startswith("and ") for line in found), found


def test_one_error_alone_is_worded_as_before():
    doc = fx.minimal_index("b" * 40)
    doc["routes"] = [{"method": "GET", "path": "/users", "file": "src/users.py",
                      "handler": "src/users.py#list"}]
    # MUTATION: print the `[*]` form or a count for a group of one and every
    # existing caller's line changes.
    assert _problems(doc) == ["routes.0.kind: Field required"]


def test_the_refusal_names_the_hidden_truncated_error():
    from agent_worker import indexspec

    found = _problems(_empty_commands(300))
    said = indexspec.refusal(found)
    # MUTATION: cut the lines before collapsing them and the refusal never
    # names the error that failed the run.
    assert said is not None and "truncated.0: " in said, said
    assert said.startswith(f"{indexspec.INDEX_FILE} does not match {indexspec.SCHEMA}: ")
