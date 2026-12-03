"""The installer's broad handlers that swallow a failure (issue 54, step 6).

One handler read a failure as an answer: `Upgrade.plan` took a previous
release whose `images.json` could not be fetched or verified as a release with
no images, so the plan the person approves said every image of the target was
`(new)`. It now records that the previous release was not read, and `show`
says so. The other tests pin the outcomes a kept handler promises: a value
the caller already reads as "could not tell", never as an answer.
"""

from __future__ import annotations

from swarm_install import remains
from swarm_install.steps import edge, open_page

from .test_upgrade import NEW, OLD, FakeWorld, make


class _PreviousUnreadable(FakeWorld):
    """A world whose previous release's `images.json` cannot be fetched."""

    def fetch(self, version: str, name: str) -> bytes:
        if version == OLD:
            raise OSError("the previous release's SHA256SUMS did not verify")
        return super().fetch(version, name)


def test_an_unreadable_previous_release_is_not_shown_as_every_image_new(tmp_path):
    flow, _store, lines = make(tmp_path, _PreviousUnreadable())
    plan = flow.plan(NEW, OLD)
    flow.show(plan)
    shown = "\n".join(lines)
    # The old handler set the previous images to {} and the plan said each
    # image of the target was "(new)": a failed read shown as a fact.
    assert "(new)" not in shown
    assert plan.previous_images_read is False
    assert f"{OLD}'s images.json could not be read" in shown


def test_a_readable_previous_release_still_lists_only_the_changed_digests(tmp_path):
    flow, _store, lines = make(tmp_path, FakeWorld())
    plan = flow.plan(NEW, OLD)
    flow.show(plan)
    assert plan.previous_images_read is True
    assert list(plan.images) == ["swarm-api"]
    assert not any("could not be read" in line for line in lines)


def test_an_unaskable_url_is_none_not_a_status():
    def refused(*_a, **_k):
        raise ConnectionError("refused")

    assert edge.EdgeApi(lambda: None, http_get=refused).http_status("https://swarm.example.test") is None
    assert edge.EdgeApi(lambda: None, http_get=refused).resolve("swarm.example.test") is None


def test_an_unaskable_github_account_is_unknown_not_a_kind():
    def offline(_url):
        raise OSError("no network")

    assert remains.github_account_type("example-org", get=offline) == ""


def test_a_page_that_cannot_be_printed_or_opened_never_stops_the_install():
    def broken_say(_text):
        raise OSError("stdout closed")

    def broken_browser(_url):
        raise RuntimeError("no browser")

    open_page("https://console.example.test", why="open it", say=broken_say,
              env={"DISPLAY": ":0"}, platform="linux", browser=broken_browser)


def test_a_page_is_still_opened_when_printing_it_fails():
    opened: list[str] = []

    def broken_say(_text):
        raise OSError("stdout closed")

    open_page("https://console.example.test", why="open it", say=broken_say,
              env={"DISPLAY": ":0"}, platform="linux", browser=opened.append)
    assert opened == ["https://console.example.test"]
