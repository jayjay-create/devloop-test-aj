import copy

import pytest

from haushalt.bridge import FakeBridge
from haushalt.ownlist import (
    BridgeError,
    Complete,
    Content,
    Create,
    Delete,
    OwnList,
    Result,
    Seen,
    Update,
)

TITLE = "Haushalt (Tool)"


def test_a_list_of_the_same_name_is_never_adopted():
    bridge = FakeBridge()
    theirs = bridge.add_list(TITLE)
    assert OwnList(bridge).ensure(None, TITLE) != theirs


def test_the_stored_list_is_kept_and_a_gone_one_is_replaced():
    bridge = FakeBridge()
    own = OwnList(bridge)
    first = own.ensure(None, TITLE)
    assert own.ensure(first, TITLE) == first
    del bridge.lists[first]
    theirs = bridge.add_list(TITLE)
    marker = "haushalt-tool://r/r_1"
    bridge.add_item(theirs, url=marker, notes=marker)
    assert own.ensure(first, TITLE) not in (first, theirs)


MARKER = "haushalt-tool://r/r_1"


@pytest.fixture
def bridge():
    return FakeBridge()


@pytest.fixture
def own(bridge):
    return OwnList(bridge)


@pytest.fixture
def tool(own):
    return own.ensure(None, TITLE)


def test_a_created_reminder_carries_the_marker_twice_and_is_read_back(
    bridge, own, tool
):
    op = Create("r_1", Content("Filter wechseln", "Keller", "2027-01-05T09:00"))
    assert own.apply(tool, {"r_1"}, [op]) == [Result("r_1", "done")]
    [item] = bridge.lists[tool]["items"].values()
    assert item["url"] == MARKER
    assert item["notes"] == f"Keller\n{MARKER}"
    listing = own.fetch(tool, {"r_1"})
    assert listing.seen == [
        Seen("r_1", "Filter wechseln", "2027-01-05T09:00", False, None)
    ]


CONTENT = Content("Neu", "", "2027-02-01T09:00")


def changes(rid):
    return [Update(rid, CONTENT), Complete(rid), Delete(rid)]


def everything(bridge):
    return copy.deepcopy(bridge.lists)


def test_an_own_reminder_is_moved_completed_and_removed(bridge, own, tool):
    own.apply(tool, {"r_1"}, [Create("r_1", Content("Alt", "", "2027-01-05T09:00"))])
    [item_id] = bridge.lists[tool]["items"]
    assert own.apply(tool, {"r_1"}, [Update("r_1", CONTENT)]) == [Result("r_1", "done")]
    item = bridge.lists[tool]["items"][item_id]
    assert (item["title"], item["due"]) == ("Neu", "2027-02-01T09:00")
    own.apply(tool, {"r_1"}, [Complete("r_1")])
    assert bridge.lists[tool]["items"][item_id]["completed"]
    assert own.apply(tool, {"r_1"}, [Delete("r_1")]) == [Result("r_1", "done")]
    assert bridge.lists[tool]["items"] == {}


class LeakingBridge(FakeBridge):
    """Answers a fetch with the items of every list."""

    def call(self, request):
        if request["op"] != "fetch":
            return super().call(request)
        items = [i for found in self.lists.values() for i in found["items"].values()]
        return {"ok": True, "items": copy.deepcopy(items)}


def test_a_marked_item_of_another_list_is_neither_seen_nor_touched():
    bridge = LeakingBridge()
    own = OwnList(bridge)
    tool = own.ensure(None, TITLE)
    theirs = bridge.add_list("Einkauf")
    bridge.add_item(theirs, title="fremd", url=MARKER, notes=MARKER)
    before = everything(bridge)
    assert own.fetch(tool, {"r_1"}).seen == []
    assert own.apply(tool, {"r_1"}, changes("r_1")) == [Result("r_1", "missing")] * 3
    assert everything(bridge) == before


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"notes": "haushalt-tool://r/r_1 steht nicht am Ende\nEnde"},
        {"url": MARKER, "notes": "haushalt-tool://r/r_2"},
    ],
    ids=["no marker", "marker not last", "two markers"],
)
def test_an_item_without_the_marker_is_left_alone(bridge, own, tool, fields):
    bridge.add_item(tool, title="Alt", **fields)
    before = everything(bridge)
    assert own.fetch(tool, {"r_1", "r_2"}).seen == []
    outcomes = own.apply(tool, {"r_1"}, changes("r_1"))
    # chosen here, not left to the refusal of the bridge
    assert {result.outcome for result in outcomes} <= {"missing", "foreign"}
    assert everything(bridge) == before


@pytest.mark.parametrize(
    "fields",
    [{"url": MARKER}, {"notes": f"Keller\n{MARKER}\n"}],
    ids=["url only", "notes only"],
)
def test_either_place_of_the_marker_is_enough(bridge, own, tool, fields):
    bridge.add_item(tool, **fields)
    assert own.apply(tool, {"r_1"}, [Delete("r_1")]) == [Result("r_1", "done")]
    assert bridge.lists[tool]["items"] == {}


def test_a_marker_the_ledger_does_not_know_is_left_alone(bridge, own, tool):
    bridge.add_item(tool, url=MARKER, notes=MARKER)
    before = everything(bridge)
    assert own.fetch(tool, set()).seen == []
    ops = [Create("r_1", CONTENT), *changes("r_1")]
    assert own.apply(tool, {"r_9"}, ops) == [Result("r_1", "unknown")] * 4
    assert everything(bridge) == before


def test_creating_again_after_a_crash_makes_no_second_reminder(bridge, own, tool):
    own.apply(tool, {"r_1"}, [Create("r_1", Content("Alt", "", "2027-01-05T09:00"))])
    assert own.apply(tool, {"r_1"}, [Create("r_1", CONTENT)]) == [Result("r_1", "done")]
    [item] = bridge.lists[tool]["items"].values()
    assert item["title"] == "Neu"


@pytest.mark.parametrize(
    "copy_of_it",
    [{"url": MARKER, "notes": MARKER}, {"notes": MARKER}],
    ids=["exact copy", "notes only"],
)
def test_of_two_items_with_one_marker_neither_is_touched(bridge, own, tool, copy_of_it):
    bridge.add_item(tool, url=MARKER, notes=MARKER)
    bridge.add_item(tool, **copy_of_it)
    before = everything(bridge)
    listing = own.fetch(tool, {"r_1"})
    assert listing.duplicates == {"r_1"}
    ops = [Create("r_1", CONTENT), *changes("r_1")]
    assert own.apply(tool, {"r_1"}, ops) == [Result("r_1", "duplicate")] * 4
    assert everything(bridge) == before


def test_a_completed_copy_is_still_seen_so_that_the_tick_counts(bridge, own, tool):
    bridge.add_item(tool, url=MARKER)
    bridge.add_item(tool, url=MARKER, completed=True, completed_on="2027-01-03")
    seen = own.fetch(tool, {"r_1"}).seen
    assert [(s.completed, s.completed_on) for s in seen] == [
        (False, None),
        (True, "2027-01-03"),
    ]


def test_without_access_nothing_is_read_and_every_change_says_so(bridge, own, tool):
    bridge.access = False
    with pytest.raises(BridgeError, match="no_access"):
        own.fetch(tool, {"r_1"})
    assert own.apply(tool, {"r_1"}, changes("r_1")) == [Result("r_1", "no_access")] * 3


def test_access_is_asked_for_only_by_its_own_call(bridge, own):
    bridge.access = False
    assert own.request_access() is False
    bridge.access = True
    assert own.request_access() is True
