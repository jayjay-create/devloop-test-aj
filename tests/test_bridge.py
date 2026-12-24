import pytest
from helper_contract import check_refusals

from haushalt.bridge import FakeBridge


def test_the_stand_in_refuses_what_the_helper_refuses():
    bridge = FakeBridge()
    check_refusals(bridge, bridge.add_list("eins"), bridge.add_list("zwei"))


@pytest.mark.parametrize("typed", ["ok", "2"])
def test_a_word_typed_after_the_notes_marker_leaves_the_item_writable(typed):
    bridge = FakeBridge()
    tool = bridge.add_list("eins")
    marker = "haushalt-tool://r/r_1"
    item = bridge.add_item(tool, url=marker, notes=f"{marker}{typed}")
    target = {"list": tool, "item": item, "marker": marker}
    assert bridge.call({"op": "save", "completed": True, **target})["ok"]
    assert bridge.call({"op": "remove", **target})["ok"]


@pytest.mark.parametrize(
    ("url", "notes"),
    [
        ("https://example.org", "{}ok"),
        (None, "{} ok"),
        ("https://example.org", "{}\nmorgen"),
        ("{}ok", ""),
        ("{}2", ""),
    ],
)
def test_the_marker_anywhere_in_the_item_lets_it_be_written(url, notes):
    bridge = FakeBridge()
    tool = bridge.add_list("eins")
    marker = "haushalt-tool://r/r_1"
    item = bridge.add_item(
        tool, url=url and url.format(marker), notes=notes.format(marker)
    )
    target = {"list": tool, "item": item, "marker": marker}
    assert bridge.call({"op": "save", "completed": True, **target})["ok"]
    assert bridge.call({"op": "remove", **target})["ok"]
