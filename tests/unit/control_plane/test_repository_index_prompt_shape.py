"""The indexer prompt's shape states what the spec allows (issue 687).

Measured 2026-12-18: an index run's agent wrote hundreds of `test_map`
entries with `"command": ""` and `"truncated": ["test_map (extractor and
index cut)"]`. The prompt listed "command" without saying it may be left out
(`TestEdge.command` and `AlwaysTest.command` are optional, at least one
character), and its "truncated" placeholder never named the allowed values.
Both are read here from the spec, so the prompt cannot drift from it.
"""

from __future__ import annotations

import typing

from swarm_api import repoindex

from .repo_index_fakes import REPOSITORY, sha


def _prompt() -> str:
    return repoindex.indexer_prompt(REPOSITORY, sha("one"), "main", tenant_id="eng",
                                    repo_id="repo_" + "0" * 16)


def _entry(prompt: str, key: str) -> str:
    """The shape's text for the list `key`: from `"key": [` to the next top-level key."""
    start = prompt.index(f'"{key}": [')
    end = prompt.index("\n   \"", start)
    return prompt[start:end]


def test_the_prompt_names_every_truncated_value():
    names = typing.get_args(repoindex._TRUNCATABLE)
    assert names, "the Literal has values"
    prompt = _prompt()
    start = prompt.index('"truncated": [')
    shape = prompt[start:prompt.index("\n", start)]
    # MUTATION: write the old "<a list you cut to fit, e.g. modules>" back into
    # _INDEX_SHAPE, or drop a value from it, and the agent writes names the
    # spec refuses.
    for name in names:
        assert f'"{name}"' in shape, (name, shape)


def test_the_prompt_says_command_is_optional_and_never_empty():
    prompt = _prompt()
    for key in ("test_map", "always_tests"):
        entry = _entry(prompt, key)
        assert '"command": <optional' in entry, (key, entry)
        # MUTATION: list a bare "command" in the entry again and the agent
        # writes "command": "" for an edge with none.
        assert "leave the key out" in entry, (key, entry)
        assert 'never ""' in entry, (key, entry)
