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
    Record,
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
NEW = Record(None, None, None)  # in the ledger, the save not yet recorded


def outcomes(results):
    return [result.outcome for result in results]


def record(item_id, title="Alt", note=""):
    return Record(item_id, title, note)


@pytest.fixture
def bridge():
    return FakeBridge()


@pytest.fixture
def own(bridge):
    return OwnList(bridge)


@pytest.fixture
def tool(own):
    return own.ensure(None, TITLE)


def create(own, tool, title="Alt", note=""):
    """Create r_1 and return what the ledger records of it."""
    op = Create("r_1", Content(title, note, "2027-01-05T09:00"))
    [result] = own.apply(tool, {"r_1": NEW}, [op])
    assert result.outcome == "done"
    return Record(result.item_id, title, note)


def test_a_created_reminder_carries_the_marker_twice_and_is_read_back(
    bridge, own, tool
):
    kept = create(own, tool, "Filter wechseln", "Keller")
    [(item_id, item)] = bridge.lists[tool]["items"].items()
    assert kept.item_id == item_id
    assert item["url"] == MARKER
    assert item["notes"] == f"Keller\n{MARKER}"
    listing = own.fetch(tool, {"r_1": kept})
    assert listing.seen == [
        Seen(
            "r_1",
            "Filter wechseln",
            "2027-01-05T09:00",
            False,
            None,
            item_id,
            f"Keller\n{MARKER}",
        )
    ]
    assert listing.duplicates == frozenset()


CONTENT = Content("Neu", "", "2027-02-01T09:00")


def changes(rid):
    return [Update(rid, CONTENT), Complete(rid), Delete(rid)]


def everything(bridge):
    return copy.deepcopy(bridge.lists)


def test_an_own_reminder_is_moved_completed_and_removed(bridge, own, tool):
    ledger = {"r_1": create(own, tool)}
    [item_id] = bridge.lists[tool]["items"]
    assert outcomes(own.apply(tool, ledger, [Update("r_1", CONTENT)])) == ["done"]
    item = bridge.lists[tool]["items"][item_id]
    assert (item["title"], item["due"]) == ("Neu", "2027-02-01T09:00")
    own.apply(tool, ledger, [Complete("r_1")])
    assert bridge.lists[tool]["items"][item_id]["completed"]
    [seen] = own.fetch(tool, ledger).seen
    assert seen.completed_on == bridge.today
    assert outcomes(own.apply(tool, ledger, [Delete("r_1")])) == ["done"]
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
    item_id = bridge.add_item(theirs, title="fremd", url=MARKER, notes=MARKER)
    before = everything(bridge)
    ledger = {"r_1": record(item_id)}
    assert own.fetch(tool, ledger).seen == []
    assert outcomes(own.apply(tool, ledger, changes("r_1"))) == ["missing"] * 3
    assert everything(bridge) == before


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"notes": "haushalt-tool://r/r_1\nEnde"},
        {"url": f"{MARKER} ok", "notes": f"{MARKER} ok"},
    ],
    ids=["no marker", "marker not last", "text after the id"],
)
def test_an_item_without_the_marker_is_left_alone(bridge, own, tool, fields):
    bridge.add_item(tool, title="Alt", **fields)
    before = everything(bridge)
    ledger = {"r_1": NEW}
    assert own.fetch(tool, ledger).seen == []
    # chosen here, not left to the refusal of the bridge
    assert set(outcomes(own.apply(tool, ledger, changes("r_1")))) <= {
        "missing",
        "foreign",
    }
    assert everything(bridge) == before


ONE_PLACE = pytest.mark.parametrize(
    "fields",
    [
        {"url": MARKER},
        {"notes": f"Keller\n{MARKER}\n"},
        {"url": MARKER, "notes": f"{MARKER}ok"},
    ],
    ids=["url only", "notes only", "typed after the notes marker"],
)


@ONE_PLACE
def test_one_place_of_the_marker_is_enough_for_the_recorded_item(
    bridge, own, tool, fields
):
    item_id = bridge.add_item(tool, **fields)
    ledger = {"r_1": record(item_id)}
    assert outcomes(own.apply(tool, ledger, [Delete("r_1")])) == ["done"]
    assert bridge.lists[tool]["items"] == {}


@ONE_PLACE
def test_one_place_of_the_marker_does_not_make_an_unrecorded_item_own(
    bridge, own, tool, fields
):
    bridge.add_item(tool, **fields)
    before = everything(bridge)
    assert [s.item_id for s in own.fetch(tool, {"r_1": NEW}).seen] == [None]
    ops = [Create("r_1", CONTENT), *changes("r_1")]
    assert outcomes(own.apply(tool, {"r_1": NEW}, ops)) == ["foreign"] * 4
    assert everything(bridge) == before


def test_a_copy_stays_foreign_after_the_original_left_the_list(bridge, own, tool):
    kept = create(own, tool)
    original = bridge.lists[tool]["items"].pop(kept.item_id)
    bridge.add_item(tool, url=original["url"], notes=original["notes"])
    before = everything(bridge)
    assert [s.item_id for s in own.fetch(tool, {"r_1": kept}).seen] == [None]
    ops = [Create("r_1", CONTENT), *changes("r_1")]
    assert outcomes(own.apply(tool, {"r_1": kept}, ops)) == ["foreign"] * 4
    assert everything(bridge) == before


def test_a_tick_is_read_where_the_id_changed_but_nothing_is_recorded(bridge, own, tool):
    bridge.add_item(tool, url=MARKER, completed=True, completed_on="2027-01-03")
    [seen] = own.fetch(tool, {"r_1": record("gone")}).seen
    assert (seen.completed_on, seen.item_id) == ("2027-01-03", None)


def test_a_recorded_reminder_that_is_gone_is_created_again(bridge, own, tool):
    kept = create(own, tool)
    del bridge.lists[tool]["items"][kept.item_id]
    [result] = own.apply(tool, {"r_1": kept}, [Create("r_1", CONTENT)])
    assert result.outcome == "done"
    assert list(bridge.lists[tool]["items"]) == [result.item_id]


def test_a_marker_the_ledger_does_not_know_is_left_alone(bridge, own, tool):
    bridge.add_item(tool, url=MARKER, notes=MARKER)
    before = everything(bridge)
    assert own.fetch(tool, {}).seen == []
    ops = [Create("r_1", CONTENT), *changes("r_1")]
    assert outcomes(own.apply(tool, {"r_9": NEW}, ops)) == ["unknown"] * 4
    assert everything(bridge) == before


def test_creating_again_after_a_crash_makes_no_second_reminder(bridge, own, tool):
    first = create(own, tool)
    [result] = own.apply(tool, {"r_1": NEW}, [Create("r_1", CONTENT)])
    assert (result.outcome, result.item_id) == ("done", first.item_id)
    [item] = bridge.lists[tool]["items"].values()
    # which title the tool wrote is not known, so this one may be the user's
    assert item["title"] == "Alt"


def written(bridge, tool):
    [item] = bridge.lists[tool]["items"].values()
    return item


@pytest.mark.parametrize(
    ("typed", "new_note", "expected"),
    [
        (f"Keller\n{MARKER}\nmorgen", "Keller", f"Keller\nmorgen\n{MARKER}"),
        (f"Keller\n{MARKER} ok", "Keller", f"Keller\n{MARKER} ok\n{MARKER}"),
        (f"Leiter!\nKeller\n{MARKER}", "Dach", f"Leiter!\nDach\n{MARKER}"),
        (f"Keller\n{MARKER}\nmorgen", "", f"morgen\n{MARKER}"),
        (f"Keller links\n{MARKER}", "Dach", f"Dach\nKeller links\n{MARKER}"),
    ],
    ids=["below", "after the id", "above", "note emptied", "note edited"],
)
def test_what_was_typed_into_the_note_survives_an_update(
    bridge, own, tool, typed, new_note, expected
):
    kept = create(own, tool, "Alt", "Keller")
    written(bridge, tool)["notes"] = typed
    op = Update("r_1", Content("Alt", new_note, "2027-02-01T09:00"))
    assert outcomes(own.apply(tool, {"r_1": kept}, [op])) == ["done"]
    assert written(bridge, tool)["notes"] == expected


def test_an_unrecorded_note_keeps_all_of_the_text(bridge, own, tool):
    create(own, tool, "Alt", "Keller")
    written(bridge, tool)["notes"] = f"Leiter!\n{MARKER}"
    op = Create("r_1", Content("Alt", "Keller", "2027-02-01T09:00"))
    assert outcomes(own.apply(tool, {"r_1": NEW}, [op])) == ["done"]
    assert written(bridge, tool)["notes"] == f"Keller\nLeiter!\n{MARKER}"


@pytest.mark.parametrize(
    ("new_title", "expected"), [("Alt", "Mein Titel"), ("Neu", "Neu")]
)
def test_an_edited_title_stays_while_the_tools_title_does(
    bridge, own, tool, new_title, expected
):
    kept = create(own, tool)
    written(bridge, tool)["title"] = "Mein Titel"
    op = Update("r_1", Content(new_title, "", "2027-02-01T09:00"))
    own.apply(tool, {"r_1": kept}, [op])
    assert written(bridge, tool)["title"] == expected


def test_an_address_the_user_put_there_stays(bridge, own, tool):
    kept = create(own, tool)
    written(bridge, tool)["url"] = "https://example.org/filter"
    own.apply(tool, {"r_1": kept}, [Update("r_1", CONTENT), Complete("r_1")])
    assert written(bridge, tool)["url"] == "https://example.org/filter"


@pytest.mark.parametrize(
    "copy_of_it",
    [{"url": MARKER, "notes": MARKER}, {"notes": MARKER}],
    ids=["exact copy", "notes only"],
)
def test_of_two_items_with_one_marker_neither_is_touched(bridge, own, tool, copy_of_it):
    item_id = bridge.add_item(tool, url=MARKER, notes=MARKER)
    bridge.add_item(tool, **copy_of_it)
    before = everything(bridge)
    ledger = {"r_1": record(item_id)}
    listing = own.fetch(tool, ledger)
    assert listing.duplicates == {"r_1"}
    assert [seen.item_id for seen in listing.seen] == [item_id, None]
    ops = [Create("r_1", CONTENT), *changes("r_1")]
    assert outcomes(own.apply(tool, ledger, ops)) == ["duplicate"] * 4
    assert everything(bridge) == before


def test_a_completed_copy_is_still_seen_so_that_the_tick_counts(bridge, own, tool):
    bridge.add_item(tool, url=MARKER)
    bridge.add_item(tool, url=MARKER, completed=True, completed_on="2027-01-03")
    seen = own.fetch(tool, {"r_1": NEW}).seen
    assert [(s.completed, s.completed_on) for s in seen] == [
        (False, None),
        (True, "2027-01-03"),
    ]


def test_without_access_nothing_is_read_and_every_change_says_so(bridge, own, tool):
    bridge.access = False
    with pytest.raises(BridgeError, match="no_access"):
        own.fetch(tool, {"r_1": NEW})
    results = own.apply(tool, {"r_1": NEW}, changes("r_1"))
    assert outcomes(results) == ["no_access"] * 3


class Answering:
    """A bridge that gives every request the same answer."""

    def __init__(self, answer):
        self.answer = answer

    def call(self, request):
        return self.answer


def test_the_helpers_message_reaches_the_result():
    own = OwnList(Answering({"ok": False, "error": "failed", "message": "voll"}))
    [result] = own.apply("list", {"r_1": NEW}, [Delete("r_1")])
    assert (result.outcome, result.message) == ("failed", "voll")


def test_an_answer_without_its_field_is_a_failure():
    own = OwnList(Answering({"ok": True}))
    for ask in (
        lambda: own.ensure(None, TITLE),
        own.request_access,
        lambda: own.fetch("list", {}),
    ):
        with pytest.raises(BridgeError, match="failed"):
            ask()
    [result] = own.apply("list", {"r_1": NEW}, [Delete("r_1")])
    assert result.outcome == "failed"


class SaveWithoutId(FakeBridge):
    def call(self, request):
        answer = super().call(request)
        return {"ok": True} if request["op"] == "save" else answer


def test_a_save_that_names_no_item_is_a_failure():
    bridge = SaveWithoutId()
    own = OwnList(bridge)
    tool = own.ensure(None, TITLE)
    [result] = own.apply(tool, {"r_1": NEW}, [Create("r_1", CONTENT)])
    assert result.outcome == "failed"


def test_access_is_asked_for_only_by_its_own_call(bridge, own):
    bridge.access = False
    assert own.request_access() is False
    bridge.access = True
    assert own.request_access() is True


@pytest.mark.parametrize("typed", ["ok", "erledigt", "2"])
def test_a_word_typed_straight_after_the_id_changes_nothing(bridge, own, tool, typed):
    ledger = {"r_1": create(own, tool, "Alt", "Keller")}
    item = written(bridge, tool)
    item.update(notes=f"Keller\n{MARKER}{typed}", completed=True)
    item["completed_on"] = "2027-01-03"
    [seen] = own.fetch(tool, ledger).seen
    assert (seen.completed_on, seen.item_id) == ("2027-01-03", item["id"])
    move = Update("r_1", Content("Alt", "Keller", "2027-02-01T09:00"))
    assert outcomes(own.apply(tool, ledger, [move])) == ["done"]
    assert item["notes"] == f"Keller\n{MARKER}{typed}\n{MARKER}"
    item["notes"] = f"Keller\n{MARKER}{typed}"
    assert outcomes(own.apply(tool, ledger, [Delete("r_1")])) == ["done"]
    assert bridge.lists[tool]["items"] == {}


def test_a_marker_in_the_url_says_which_reminder_an_unrecorded_item_is(
    bridge, own, tool
):
    bridge.add_item(tool, url=MARKER, notes="haushalt-tool://r/r_2")
    ledger = {"r_1": NEW, "r_2": NEW}
    assert [s.rid for s in own.fetch(tool, ledger).seen] == ["r_1"]


def test_the_recorded_id_says_which_reminder_an_item_is(bridge, own, tool):
    item_id = bridge.add_item(tool, url=MARKER, notes="haushalt-tool://r/r_2")
    ledger = {"r_1": NEW, "r_2": record(item_id)}
    assert [(s.rid, s.item_id) for s in own.fetch(tool, ledger).seen] == [
        ("r_2", item_id)
    ]
    ops = [Delete("r_1"), Delete("r_2")]
    assert outcomes(own.apply(tool, ledger, ops)) == ["missing", "done"]


THEIRS = "https://example.org/filter"
TYPED = {
    "own address, no space": (THEIRS, f"Keller\n{MARKER}ok"),
    "no address, after a space": (None, f"Keller\n{MARKER} ok"),
    "own address, line below": (THEIRS, f"Keller\n{MARKER}\nmorgen"),
    "edited address, letters": (f"{MARKER}ok", f"Keller\n{MARKER}ok"),
    "edited address, digits": (f"{MARKER}2", f"Keller\n{MARKER}2"),
}


@pytest.mark.parametrize(("url", "notes"), TYPED.values(), ids=TYPED)
@pytest.mark.parametrize(
    "op",
    [Update("r_1", CONTENT), Complete("r_1"), Delete("r_1"), Create("r_1", CONTENT)],
    ids=["update", "complete", "delete", "create"],
)
def test_typed_text_does_not_decide_which_item_is_recorded(
    bridge, own, tool, url, notes, op
):
    kept = create(own, tool, "Alt", "Keller")
    item = written(bridge, tool)
    item.update(url=url, notes=notes, completed=True, completed_on="2027-01-03")
    [seen] = own.fetch(tool, {"r_1": kept}).seen
    assert (seen.completed_on, seen.item_id) == ("2027-01-03", kept.item_id)
    assert outcomes(own.apply(tool, {"r_1": kept}, [op])) == ["done"]
    left = [] if isinstance(op, Delete) else [kept.item_id]
    assert list(bridge.lists[tool]["items"]) == left


@pytest.mark.parametrize("url", [None, THEIRS], ids=["no address", "own address"])
def test_a_recorded_item_without_the_marker_is_read_and_not_written(
    bridge, own, tool, url
):
    kept = create(own, tool, "Alt", "Keller")
    item = written(bridge, tool)
    item.update(url=url, notes="Keller", completed=True, completed_on="2027-01-03")
    before = everything(bridge)
    [seen] = own.fetch(tool, {"r_1": kept}).seen
    assert (seen.completed_on, seen.item_id) == ("2027-01-03", kept.item_id)
    ops = [Create("r_1", CONTENT), *changes("r_1")]
    assert outcomes(own.apply(tool, {"r_1": kept}, ops)) == ["foreign"] * 4
    assert everything(bridge) == before


def test_a_copy_takes_neither_tick_nor_identity_from_the_recorded_item(
    bridge, own, tool
):
    kept = create(own, tool)
    written(bridge, tool).update(
        url=None, notes=f"{MARKER}ok", completed=True, completed_on="2027-01-03"
    )
    bridge.add_item(tool, url=MARKER, notes=MARKER)
    before = everything(bridge)
    listing = own.fetch(tool, {"r_1": kept})
    assert [(s.item_id, s.completed_on) for s in listing.seen] == [
        (kept.item_id, "2027-01-03"),
        (None, None),
    ]
    assert listing.duplicates == {"r_1"}
    ops = [Create("r_1", CONTENT), *changes("r_1")]
    assert outcomes(own.apply(tool, {"r_1": kept}, ops)) == ["duplicate"] * 4
    assert everything(bridge) == before
