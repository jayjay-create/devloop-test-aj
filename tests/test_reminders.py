"""`Household.run()` against the stand-in for Apple Reminders."""

import contextlib
import copy
import json
import os
import random
import shlex
import sys
import threading
from contextlib import contextmanager, nullcontext
from datetime import date, time, timedelta
from pathlib import Path

import pytest
from drafts import CAR_INSPECTION, ELECTRICITY, SMOKE_DETECTOR, items_of

from haushalt import daemon
from haushalt.bridge import FakeBridge
from haushalt.household import Household
from haushalt.ownlist import OwnList

TODAY = date(2026, 12, 24)  # the day of the `clock` fixture


def job(title="Filter", due="2026-12-30", lead=None, note="Keller", kind="maintenance"):
    """A job that is due soon."""
    return {
        "kind": kind,
        "title": title,
        "note": note,
        "lead_days": lead,
        "first_due": due,
        "every": [6, "months"],
        "mode": "after_completion",
    }


@pytest.fixture
def bridge():
    bridge = FakeBridge()
    bridge.today = TODAY.isoformat()
    return bridge


@pytest.fixture
def home(data_file, clock, bridge):
    return Household(data_file, clock, OwnList(bridge))


def stored(data_file) -> dict:
    return json.loads(data_file.read_text(encoding="utf-8"))


def date_records(data_file) -> dict:
    """The ledger without the reminders that say the tool runs."""
    records = stored(data_file)["reminders"]
    return {rid: r for rid, r in records.items() if r["entry"] is not None}


def all_items(bridge) -> list:
    lists = [f for f in bridge.lists.values() if f["title"] == "Haushalt (Tool)"]
    return [item for found in lists for item in found["items"].values()]


def is_beat(item: dict) -> bool:
    return item["title"].startswith("Haushalt läuft")


def beats(bridge) -> list:
    """The reminders that say the tool runs."""
    return [item for item in all_items(bridge) if is_beat(item)]


def without_beats(items: dict) -> dict:
    return {key: item for key, item in items.items() if not is_beat(item)}


def own_items(bridge) -> list:
    """The reminders of dates."""
    return [item for item in all_items(bridge) if not is_beat(item)]


def titles(bridge) -> list:
    return sorted(item["title"] for item in own_items(bridge))


def the_item(bridge) -> dict:
    [item] = own_items(bridge)
    return item


def ref_of(home, title) -> dict:
    [item] = [i for i in items_of(home.wall()) if i["title"] == title]
    return item["ref"]


def codes(home) -> list:
    return [problem["code"] for problem in home.wall()["problems"]]


def on(clock, home, day: str, at: time = time(8, 0)) -> None:
    clock.day, clock.time = date.fromisoformat(day), at
    home.run()


def test_an_entry_due_soon_gets_one_reminder_in_the_tools_own_list(home, bridge):
    home.add(job())

    home.run()
    home.run()

    [only] = bridge.lists.values()
    assert only["title"] == "Haushalt (Tool)"
    item = the_item(bridge)
    assert item["title"] == "Filter (fällig 30.12.2026)"
    assert item["notes"].startswith("Keller\nhaushalt-tool://r/")
    assert item["due"] == "2026-12-24T09:00"


def test_a_contract_reminder_names_the_deadline_and_says_when_it_is_missed(
    home, bridge, clock
):
    home.add(ELECTRICITY)
    on(clock, home, "2027-08-19")
    assert titles(bridge) == ["Strom kündigen bis 30.09.2027"]

    on(clock, home, "2027-10-02")

    assert "Strom: Frist verpasst am 30.09.2027" in titles(bridge)


@pytest.mark.parametrize(
    ("draft", "lead"),
    [
        (job(due="2027-06-30"), 7),
        (job(due="2027-06-30", kind="inspection"), 28),
        ({**ELECTRICITY, "contract_end": "2027-09-30"}, 42),
        (job(due="2027-06-30", lead=20), 20),
    ],
    ids=["maintenance", "inspection", "cancellation", "set per entry"],
)
def test_a_reminder_is_created_14_days_before_the_first_day_of_its_lead(
    home, bridge, clock, draft, lead
):
    home.add(draft)
    due = date(2027, 6, 30)
    first = due - timedelta(days=lead)

    on(clock, home, (first - timedelta(days=15)).isoformat())
    assert own_items(bridge) == []

    on(clock, home, (first - timedelta(days=14)).isoformat())
    assert the_item(bridge)["due"] == f"{first.isoformat()}T09:00"


def test_the_due_date_moves_to_each_next_reminder_day(home, bridge, clock):
    home.add(job(due="2027-03-31", lead=16))
    seen = []

    for day in ("2027-03-01", "2027-03-16", "2027-03-23", "2027-03-25", "2027-04-09"):
        on(clock, home, day)
        seen.append(the_item(bridge)["due"])

    assert seen == [
        "2027-03-15T09:00",
        "2027-03-22T09:00",
        "2027-03-24T09:00",
        "2027-03-25T09:00",
        "2027-04-09T09:00",
    ]


@pytest.mark.parametrize(
    ("at", "due"),
    [
        (time(8, 59), "2026-12-24T09:00"),
        (time(9, 0), "2026-12-24T09:02"),
        (time(17, 30), "2026-12-24T17:32"),
        (time(23, 59), "2026-12-24T23:59"),
    ],
)
def test_where_nine_has_passed_the_alarm_is_two_minutes_ahead(
    home, bridge, clock, at, due
):
    home.add(job())

    on(clock, home, "2026-12-24", at)

    assert the_item(bridge)["due"] == due


def test_a_later_run_of_the_same_day_leaves_the_alarm_and_the_file_alone(
    home, bridge, clock, data_file
):
    home.add(job())
    on(clock, home, "2026-12-24", time(10, 0))
    before = (data_file.stat().st_mtime_ns, data_file.read_bytes())

    on(clock, home, "2026-12-24", time(11, 0))

    assert the_item(bridge)["due"] == "2026-12-24T10:02"
    assert (data_file.stat().st_mtime_ns, data_file.read_bytes()) == before


def test_the_ledger_keeps_the_item_id_and_the_text_last_written(
    home, bridge, data_file
):
    home.add(job())

    home.run()

    [record] = date_records(data_file).values()
    assert record["item_id"] == the_item(bridge)["id"]
    assert record["title"] == "Filter (fällig 30.12.2026)"
    assert record["note"] == "Keller"
    assert stored(data_file)["list"]["id"] == the_item(bridge)["list"]


def test_what_the_user_typed_stays_when_the_entry_changes(home, bridge):
    home.add(job())
    home.run()
    item = the_item(bridge)
    item["title"] = "mein Titel"
    item["notes"] = f"von Hand\n{item['notes']}"
    entry_id = ref_of(home, "Filter")["entry"]

    home.change(entry_id, job(note="Dachboden"))
    home.run()

    changed = the_item(bridge)
    assert changed["title"] == "mein Titel"
    assert "von Hand" in changed["notes"] and "Dachboden" in changed["notes"]
    assert "Keller" not in changed["notes"]


def test_a_new_date_moves_the_reminder_and_keeps_what_was_typed_into_it(home, bridge):
    home.add(job())
    home.run()
    item = the_item(bridge)
    item["notes"] = f"von Hand\n{item['notes']}"

    home.change(ref_of(home, "Filter")["entry"], job(due="2027-01-03"))
    home.run()

    moved = the_item(bridge)
    assert moved["id"] == item["id"]
    assert moved["title"] == "Filter (fällig 03.01.2027)"
    assert "von Hand" in moved["notes"]


def test_a_tick_on_the_page_completes_the_open_reminder(home, bridge, data_file):
    home.add(job())
    home.run()

    home.tick(ref_of(home, "Filter"))
    home.run()

    assert the_item(bridge)["completed"] is True
    [record] = date_records(data_file).values()
    assert (record["state"], record["key"], record["title"]) == ("settled", None, None)


def test_gekuendigt_completes_every_open_reminder_of_the_contract(home, bridge, clock):
    home.add(ELECTRICITY)
    on(clock, home, "2027-10-02")
    home.add({**ELECTRICITY, "title": "Gas", "contract_end": "2028-01-31"})
    on(clock, home, "2027-10-02")
    entry = ref_of(home, "Gas")["entry"]

    home.cancel(entry)
    home.run()

    done = {item["title"]: item["completed"] for item in own_items(bridge)}
    assert done == {
        "Strom: Frist verpasst am 30.09.2027": False,
        "Gas kündigen bis 31.10.2027": True,
    }


def test_deleting_an_entry_removes_its_own_reminders_open_and_completed(home, bridge):
    home.add(job())
    home.add(job(title="Andere"))
    home.run()
    home.tick(ref_of(home, "Filter"))
    home.run()
    home.add(job(title="Nachbar"))
    home.run()
    assert len(own_items(bridge)) == 3
    others = [i for i in own_items(bridge) if not i["title"].startswith("Filter")]
    others = copy.deepcopy(others)

    home.delete(next(i["ref"]["entry"] for i in items_of(home.wall())
                     if i["title"] == "Filter"))  # fmt: skip
    home.run()

    assert own_items(bridge) == others


def test_a_reminder_deleted_without_a_tick_is_created_again(home, bridge, data_file):
    home.add(job())
    home.run()
    items = next(iter(bridge.lists.values()))["items"]
    items.clear()

    home.run()
    assert own_items(bridge) == []  # once missing can be the sync
    home.run()

    assert titles(bridge) == ["Filter (fällig 30.12.2026)"]
    assert [i["title"] for i in items_of(home.wall())] == ["Filter"]
    [record] = date_records(data_file).values()
    assert record["item_id"] == the_item(bridge)["id"]


def test_a_reminder_completed_in_reminders_is_neither_reopened_nor_doubled(
    home, bridge, clock
):
    home.add(job())
    home.run()
    the_item(bridge)["completed"] = True

    on(clock, home, "2026-12-27")
    on(clock, home, "2026-12-27")

    assert the_item(bridge)["completed"] is True
    assert the_item(bridge)["due"] == "2026-12-24T09:00"


def test_without_access_nothing_is_lost_and_the_page_says_so(home, bridge, data_file):
    home.add(job())
    home.run()
    bridge.access = False
    home.add(job(title="Neu"))
    home.tick(ref_of(home, "Filter"))

    home.run()

    wall = home.wall()
    assert codes(home) == ["reminders_denied"]
    assert "Kein Zugriff auf Erinnerungen" in wall["problems"][0]["text"]
    assert wall["empty"] is False
    assert [i["title"] for i in items_of(wall)] == ["Neu", "Filter"]
    assert the_item(bridge)["completed"] is False

    bridge.access = True
    home.run()

    assert codes(home) == []
    done = {item["title"]: item["completed"] for item in own_items(bridge)}
    assert done == {
        "Filter (fällig 30.12.2026)": True,
        "Neu (fällig 30.12.2026)": False,
    }


def test_an_empty_household_without_access_still_invites_the_first_entry(home, bridge):
    bridge.access = False

    home.run()

    assert home.wall()["empty"] is True
    assert codes(home) == ["reminders_denied"]


class Broken:
    def call(self, request: dict) -> dict:
        raise RuntimeError("broken")


@pytest.mark.parametrize(
    "broken",
    [Broken(), type("Refusing", (), {"call": lambda self, r: {"ok": False}})()],
    ids=["raises", "refuses"],
)
def test_run_never_raises(data_file, clock, broken):
    home = Household(data_file, clock, OwnList(broken))
    home.add(job())

    home.run()

    assert codes(home) == ["reminders_failed"]


def test_an_unreadable_file_is_left_alone_by_a_run(home, bridge, data_file):
    data_file.parent.mkdir(parents=True)
    data_file.write_text("{", encoding="utf-8")

    home.run()

    assert data_file.read_text(encoding="utf-8") == "{"
    assert codes(home) == ["data_unreadable"]
    assert bridge.lists == {}


def test_a_damaged_ledger_makes_the_file_unreadable(home, bridge, data_file):
    home.add(job())
    home.run()
    data = stored(data_file)
    next(iter(data["reminders"].values()))["state"] = "?"
    data_file.write_text(json.dumps(data), encoding="utf-8")

    home.run()

    assert codes(home) == ["data_unreadable"]


@pytest.mark.parametrize("months", ["2026-12", [202612], None, {}])
def test_damaged_monthly_marks_make_the_file_unreadable(
    home, bridge, data_file, months
):
    home.add(job())
    home.run()
    data = stored(data_file)
    data["heartbeats"] = months
    data_file.write_text(json.dumps(data), encoding="utf-8")

    home.run()

    assert codes(home) == ["data_unreadable"]


def test_an_item_whose_id_changed_is_left_alone_and_the_page_says_so(
    home, bridge, clock
):
    home.add(job())
    home.run()
    items = next(iter(bridge.lists.values()))["items"]
    [(old_id, item)] = [(k, v) for k, v in items.items() if not is_beat(v)]
    del items[old_id]
    items["new-id"] = {**item, "id": "new-id"}
    before = copy.deepcopy(items)

    on(clock, home, "2026-12-27")
    on(clock, home, "2026-12-27")
    home.tick(ref_of(home, "Filter"))
    home.run()

    assert without_beats(items) == without_beats(before)
    assert "reminder_unknown" in codes(home)


def test_of_two_items_with_one_marker_neither_is_touched(home, bridge, clock):
    home.add(job())
    home.run()
    [list_id] = bridge.lists
    item = the_item(bridge)
    bridge.add_item(
        list_id, **{k: v for k, v in item.items() if k not in ("id", "list")}
    )
    before = copy.deepcopy(bridge.lists)

    on(clock, home, "2026-12-27")
    home.delete(ref_of(home, "Filter")["entry"])
    home.run()

    assert bridge.lists == before
    assert codes(home) == ["reminder_duplicate"]


def test_a_delete_while_a_reminder_is_being_written_is_not_lost(
    data_file, clock, bridge
):
    class Interrupted:
        then = None

        def call(self, request):
            if request["op"] == "save" and self.then:
                then, self.then = self.then, None
                then()
            return bridge.call(request)

    slow = Interrupted()
    home = Household(data_file, clock, OwnList(slow))
    home.add(job())
    entry = ref_of(home, "Filter")["entry"]
    slow.then = lambda: home.delete(entry)

    home.run()
    home.run()

    assert own_items(bridge) == []
    assert date_records(data_file) == {}


def test_every_write_of_the_page_wakes_the_run(home, clock):
    woken = []

    def write(action, *arguments):
        home.wake.clear()
        action(*arguments)
        woken.append(home.wake.is_set())

    write(home.add, job())
    entry = ref_of(home, "Filter")["entry"]
    write(home.change, entry, job(title="Neu"))
    write(home.tick, ref_of(home, "Neu"))
    write(home.add, ELECTRICITY)
    write(home.cancel, ref_of(home, "Strom")["entry"])
    write(home.delete, entry)

    assert woken == [True] * 6


def test_the_run_loop_runs_again_as_soon_as_the_page_writes(home, bridge):
    ran = threading.Semaphore(0)
    run = home.run

    def counted():
        run()
        ran.release()

    home.run = counted
    stop = threading.Event()
    loop = threading.Thread(target=daemon.keep_running, args=(home, stop), daemon=True)
    loop.start()
    try:
        assert ran.acquire(timeout=5)

        home.add(job())

        assert ran.acquire(timeout=5), "the write did not wake the loop"
        assert titles(bridge) == ["Filter (fällig 30.12.2026)"]
    finally:
        stop.set()
        home.wake.set()
        loop.join(timeout=5)


# What the tool must never touch, whatever happens.


def seed_foreign(bridge, list_id) -> list:
    """Items in the tool's list and others that look like its own.

    Two reminders of the tool are there already: the marker of the first is
    copied within its list, that of the second into other lists.
    """
    copied, carried = [item["url"] for item in own_items(bridge)]
    other = bridge.add_list("Haushalt (Tool)")
    private = bridge.add_list("Einkauf")
    marker = "haushalt-tool://r/r_0000000000000000"
    title = "Filter (fällig 30.12.2026)"
    return [
        (list_id, bridge.add_item(list_id, title=title, url=copied, notes=copied)),
        (other, bridge.add_item(other, title=title, url=carried, notes=carried)),
        (private, bridge.add_item(private, title="Kopie", url=carried, notes=carried)),
        (list_id, bridge.add_item(list_id, title=title, notes="Keller")),
        (list_id, bridge.add_item(list_id, title="Milch", url=marker, notes=marker)),
        (other, bridge.add_item(other, title=title, url=marker, notes=marker)),
        (private, bridge.add_item(private, title=title, due="2026-12-24T09:00")),
    ]


def snapshot(bridge, seeded) -> list:
    return [copy.deepcopy(bridge.lists[f]["items"].get(i)) for f, i in seeded]


class Crash(BaseException):
    """The process dies: nothing may catch it."""


class Flaky:
    """A bridge that can die before or after any call."""

    def __init__(self, bridge) -> None:
        self.bridge = bridge
        self.left: int | None = None
        self.after = False

    def call(self, request: dict) -> dict:
        if self.left is None:
            return self.bridge.call(request)
        self.left -= 1
        if self.left > 0:
            return self.bridge.call(request)
        self.left = None
        if self.after:
            self.bridge.call(request)
        raise Crash


@pytest.mark.parametrize("seed", range(40))
def test_random_use_never_changes_what_is_not_the_tools_own(
    data_file, clock, bridge, seed
):
    chance = random.Random(seed)
    flaky = Flaky(bridge)
    home = Household(data_file, clock, OwnList(flaky))
    home.add(job(title="Erste"))
    home.add(job(title="Zweite"))
    home.run()
    [list_id] = bridge.lists
    seeded = seed_foreign(bridge, list_id)
    before = snapshot(bridge, seeded)

    def some_entry():
        entries = list(stored(data_file)["entries"])
        return chance.choice(entries) if entries else None

    def add():
        due = clock.day + timedelta(days=chance.randint(-5, 30))
        home.add(chance.choice([job(due=due.isoformat()), ELECTRICITY, CAR_INSPECTION,
                                SMOKE_DETECTOR]))  # fmt: skip

    def change():
        entry = some_entry()
        found = entry and home.entry(entry)
        if found and found["kind"] != "cancellation":
            due = clock.day + timedelta(days=chance.randint(-5, 30))
            home.change(entry, job(due=due.isoformat(), note=chance.choice("abc")))

    def tick():
        items = items_of(home.wall())
        if items:
            home.tick(chance.choice(items)["ref"])

    def delete():
        if entry := some_entry():
            home.delete(entry)

    def later():
        clock.day += timedelta(days=chance.randint(1, 20))
        clock.time = time(chance.randint(0, 23), 0)

    def access():
        bridge.access = not bridge.access

    def crash():
        nonlocal home
        flaky.left, flaky.after = chance.randint(1, 8), chance.random() < 0.5
        try:
            home.run()
        except Crash:
            home = Household(data_file, clock, OwnList(flaky))
        flaky.left = None

    def phone():
        ours = [
            item
            for item in bridge.lists[list_id]["items"].values()
            if (list_id, item["id"]) not in seeded
        ]
        if not ours:
            return
        item = chance.choice(ours)
        items = bridge.lists[list_id]["items"]
        match chance.choice(["delete", "complete", "type", "copy"]):
            case "delete":
                del items[item["id"]]
            case "complete":
                item["completed"] = True
            case "type":
                item["notes"] = f"von Hand\n{item['notes']}"
            case "copy":
                rest = {k: v for k, v in item.items() if k not in ("id", "list")}
                bridge.add_item(list_id, **rest)

    steps = [add, change, tick, delete, later, access, crash, phone, home.run]
    weights = [4, 2, 2, 2, 3, 1, 3, 2, 6]
    for _ in range(80):
        step = chance.choices(steps, weights)[0]
        if getattr(step, "__name__", "") == "run":
            home.run()
        else:
            step()
        assert snapshot(bridge, seeded) == before
        assert "reminders_failed" not in codes(home)

    assert {f["title"] for f in bridge.lists.values()} == {"Haushalt (Tool)", "Einkauf"}


def test_an_item_whose_marker_was_removed_is_left_alone_and_named(home, bridge, clock):
    home.add(job())
    home.run()
    item = the_item(bridge)
    item["url"], item["notes"] = None, "nur meins"
    before = copy.deepcopy(item)

    on(clock, home, "2026-12-27")

    assert the_item(bridge) == before
    [problem] = home.wall()["problems"]
    assert problem["code"] == "reminder_unknown"
    assert "„Filter (fällig 30.12.2026)“" in problem["text"]


def test_a_reminder_gone_between_reading_and_writing_is_no_failure(
    data_file, clock, bridge
):
    class Vanishing:
        armed = False
        fetched = 0

        def call(self, request):
            if self.armed and request["op"] == "fetch":
                self.fetched += 1
                if self.fetched == 2:  # the look right before writing
                    next(iter(bridge.lists.values()))["items"].clear()
            return bridge.call(request)

    vanishing = Vanishing()
    home = Household(data_file, clock, OwnList(vanishing))
    home.add(job())
    home.run()
    vanishing.armed = True

    on(clock, home, "2026-12-27")

    assert codes(home) == []


def test_a_crash_right_after_a_reminder_is_written_leaves_no_second_one(
    data_file, clock, bridge
):
    flaky = Flaky(bridge)
    home = Household(data_file, clock, OwnList(flaky))
    home.add(job())
    # ensure_list, fetch, the look before writing, then the save
    flaky.left, flaky.after = 4, True
    with pytest.raises(Crash):
        home.run()
    assert len(own_items(bridge)) == 1

    Household(data_file, clock, OwnList(bridge)).run()

    [record] = date_records(data_file).values()
    assert record["item_id"] == the_item(bridge)["id"]


class Failing:
    """A bridge after whose next write of a reminder something fails."""

    def __init__(self, bridge, monkeypatch) -> None:
        self.bridge = bridge
        self.monkeypatch = monkeypatch
        self.failure: str | None = None

    def call(self, request: dict) -> dict:
        answer = self.bridge.call(request)
        if request["op"] != "save":
            return answer
        match self.failure:
            case "crash":
                self.failure = None
                raise Crash
            case "lost answer":
                return {"ok": False, "error": "failed"}
            case "failed save":

                def refuse(*paths):
                    raise OSError("disk full")

                self.monkeypatch.setattr("haushalt.store.os.replace", refuse)
        return answer


@pytest.mark.parametrize("gone", ["one reminder", "the list"])
@pytest.mark.parametrize("failure", ["crash", "lost answer", "failed save"])
def test_a_reminder_made_again_stays_the_tools_own_whatever_fails(
    data_file, clock, bridge, monkeypatch, gone, failure
):
    failing = Failing(bridge, monkeypatch)
    home = Household(data_file, clock, OwnList(failing))
    home.add(job(title="Erste"))
    home.add(job(title="Zweite"))
    home.run()
    if gone == "the list":
        bridge.lists.clear()
    else:
        items = next(iter(bridge.lists.values()))["items"]
        del items[next(iter(items))]
    home.run()  # missing once
    failing.failure = failure

    with pytest.raises(Crash) if failure == "crash" else nullcontext():
        home.run()
    failing.failure = None
    monkeypatch.undo()
    home = Household(data_file, clock, OwnList(bridge))
    home.run()

    assert codes(home) == []
    records = date_records(data_file).values()
    ids = sorted(item["id"] for item in own_items(bridge))
    assert sorted(record["item_id"] for record in records) == ids
    assert len(ids) == 2
    for entry in list(stored(data_file)["entries"]):
        home.delete(entry)
    home.run()
    assert own_items(bridge) == []


@pytest.mark.parametrize("crashed", [False, True])
def test_an_old_item_that_comes_back_leads_to_no_change(
    data_file, clock, bridge, crashed
):
    flaky = Flaky(bridge)
    home = Household(data_file, clock, OwnList(flaky))
    home.add(job())
    home.run()
    items = next(iter(bridge.lists.values()))["items"]
    [(old_id, old)] = [(k, v) for k, v in items.items() if not is_beat(v)]
    del items[old_id]  # not fetched for a while
    home.run()
    if crashed:
        flaky.left, flaky.after = 4, True
        with pytest.raises(Crash):
            home.run()
    else:
        home.run()
    items[old_id] = old
    before = copy.deepcopy(items)

    home = Household(data_file, clock, OwnList(bridge))
    home.change(ref_of(home, "Filter")["entry"], job(due="2027-01-03"))
    home.run()

    assert items == before
    assert codes(home) == ["reminder_duplicate"]
    if not crashed:
        # the one made instead goes: the old one is still not taken for it
        del items[next(key for key in without_beats(items) if key != old_id)]
        home.run()
        assert without_beats(items) == {old_id: before[old_id]}
        assert codes(home) == ["reminder_unknown"]


def test_a_title_typed_after_a_crash_stays(data_file, clock, bridge):
    flaky = Flaky(bridge)
    home = Household(data_file, clock, OwnList(flaky))
    home.add(job())
    flaky.left, flaky.after = 4, True
    with pytest.raises(Crash):
        home.run()
    the_item(bridge)["title"] = "mein Titel"

    home = Household(data_file, clock, OwnList(bridge))
    home.run()

    assert the_item(bridge)["title"] == "mein Titel"
    # from here on the tool's own title counts as written, as without a crash
    home.change(ref_of(home, "Filter")["entry"], job(note="Dachboden"))
    home.run()
    assert the_item(bridge)["title"] == "mein Titel"
    home.change(ref_of(home, "Filter")["entry"], job(due="2027-01-03"))
    home.run()
    assert the_item(bridge)["title"] == "Filter (fällig 03.01.2027)"


MISSED_TITLE = "Strom: Frist verpasst am 30.09.2027"
NEXT_TITLE = "Strom kündigen bis 30.09.2028"


def missed_and_next(clock, home) -> None:
    """A contract with two open reminders: the missed deadline and the next."""
    home.add(ELECTRICITY)
    on(clock, home, "2027-10-02")
    on(clock, home, "2028-08-20")


def completed_by_title(bridge) -> dict:
    return {item["title"]: item["completed"] for item in own_items(bridge)}


def test_the_missed_and_the_next_deadline_have_a_reminder_each(home, bridge, clock):
    missed_and_next(clock, home)

    assert completed_by_title(bridge) == {MISSED_TITLE: False, NEXT_TITLE: False}


@pytest.mark.parametrize("missed", [True, False])
def test_a_tick_on_one_deadline_completes_that_reminder_only(
    home, bridge, clock, missed
):
    missed_and_next(clock, home)
    [ticked] = [i for i in items_of(home.wall()) if (i["label"] is not None) == missed]

    home.tick(ticked["ref"])
    home.run()

    # every item, so that one made anew in place of a completed one shows
    assert sorted((i["title"], i["completed"]) for i in own_items(bridge)) == [
        (NEXT_TITLE, not missed),
        (MISSED_TITLE, missed),
    ]


def test_a_reminder_no_longer_needed_is_completed_and_keeps_what_was_typed(
    home, bridge, clock, data_file
):
    missed_and_next(clock, home)
    for item in own_items(bridge):
        item["notes"] = f"von Hand\n{item['notes']}"
    [entry] = stored(data_file)["entries"]

    home.change(entry, {**ELECTRICITY, "renewal": None})
    home.run()

    assert completed_by_title(bridge) == {MISSED_TITLE: False, NEXT_TITLE: True}
    assert all("von Hand" in item["notes"] for item in own_items(bridge))
    home.delete(entry)
    home.run()
    assert own_items(bridge) == []


def test_after_a_tick_in_reminders_a_new_date_gets_a_new_reminder(home, bridge):
    home.add(job())
    home.run()
    the_item(bridge)["completed"] = True
    ticked = copy.deepcopy(the_item(bridge))

    home.change(ref_of(home, "Filter")["entry"], job(due="2027-01-03"))
    home.run()

    assert ticked in own_items(bridge)
    assert completed_by_title(bridge) == {
        "Filter (fällig 30.12.2026)": True,
        "Filter (fällig 03.01.2027)": False,
    }


def test_a_delete_while_a_reminder_is_being_completed_leaves_nothing(
    data_file, clock, bridge
):
    class Interrupted:
        then = None

        def call(self, request):
            if request["op"] == "save" and self.then:
                then, self.then = self.then, None
                then()
            return bridge.call(request)

    slow = Interrupted()
    home = Household(data_file, clock, OwnList(slow))
    home.add(job())
    home.run()
    entry = ref_of(home, "Filter")["entry"]
    home.tick(ref_of(home, "Filter"))
    slow.then = lambda: home.delete(entry)

    home.run()
    home.run()

    assert slow.then is None
    assert own_items(bridge) == []
    assert date_records(data_file) == {}


@contextmanager
def looping(home):
    """The loop of the server, and a count of the runs it has made."""
    ran = threading.Semaphore(0)
    run = home.run

    def counted():
        run()
        ran.release()

    home.run = counted
    stop = threading.Event()
    loop = threading.Thread(target=daemon.keep_running, args=(home, stop), daemon=True)
    loop.start()
    try:
        yield ran
    finally:
        stop.set()
        home.wake.set()
        loop.join(timeout=5)


def test_the_run_loop_runs_every_five_minutes_without_a_write(home, monkeypatch):
    assert daemon.INTERVAL == 5 * 60
    monkeypatch.setattr(daemon, "INTERVAL", 0.01)

    with looping(home) as ran:
        for _ in range(3):
            assert ran.acquire(timeout=5), "no run without a write"


def test_a_write_made_during_a_run_gets_a_run_of_its_own(home, bridge):
    run = home.run
    written: list[dict] = []

    def written_during_the_first_run():
        run()
        if not written:
            written.append(home.add(job()))

    home.run = written_during_the_first_run

    with looping(home) as ran:
        assert ran.acquire(timeout=5)
        assert ran.acquire(timeout=5), "the write made during the run was lost"
        assert titles(bridge) == ["Filter (fällig 30.12.2026)"]


def test_the_warning_of_two_alike_says_what_to_do_and_that_helps(home, bridge):
    home.add(job())
    home.run()
    [list_id] = bridge.lists
    item = the_item(bridge)
    copied = bridge.add_item(
        list_id, **{k: v for k, v in item.items() if k not in ("id", "list")}
    )
    home.run()
    [problem] = home.wall()["problems"]
    assert "Lösche die Kopie in Erinnerungen." in problem["text"]

    del bridge.lists[list_id]["items"][copied]
    home.run()

    assert codes(home) == []


def test_the_warning_of_an_unknown_one_says_what_to_do_and_that_helps(
    home, bridge, clock
):
    home.add(job())
    home.run()
    item = the_item(bridge)
    item["url"], item["notes"] = None, "nur meins"
    on(clock, home, "2026-12-27")
    [problem] = home.wall()["problems"]
    assert "Lösche sie in Erinnerungen" in problem["text"]
    assert "neu angelegt" in problem["text"]

    next(iter(bridge.lists.values()))["items"].clear()
    home.run()
    home.run()

    assert codes(home) == []
    assert titles(bridge) == ["Filter (fällig 30.12.2026)"]


@pytest.mark.parametrize("refused", ["ensure_list", "save"])
def test_a_refusal_of_reminders_is_logged_with_code_and_message(
    data_file, clock, bridge, caplog, refused
):
    class Refusing:
        def call(self, request):
            if request["op"] == refused:
                return {"ok": False, "error": "failed", "message": "kaputt 42"}
            return bridge.call(request)

    home = Household(data_file, clock, OwnList(Refusing()))
    home.add(job())

    home.run()

    assert "failed: kaputt 42" in caplog.text


@pytest.mark.parametrize("lead", ["7", 7.0, True, -1, 3651, None])
def test_an_impossible_lead_makes_the_file_unreadable(home, data_file, lead):
    home.add(job())
    data = stored(data_file)
    next(iter(data["entries"].values()))["lead_days"] = lead
    data_file.write_text(json.dumps(data), encoding="utf-8")

    home.run()

    assert codes(home) == ["data_unreadable"]


def title_for(due: str) -> str:
    return f"Filter (fällig {date.fromisoformat(due):%d.%m.%Y})"


@pytest.mark.parametrize("later_change", [False, True], ids=["same", "new date"])
@pytest.mark.parametrize("typed", [False, True], ids=["untouched", "typed"])
@pytest.mark.parametrize("landed", [False, True], ids=["not written", "written"])
@pytest.mark.parametrize("lost", ["create", "update"])
def test_after_a_lost_write_title_and_note_follow_the_entry(
    data_file, clock, bridge, lost, landed, typed, later_change
):
    flaky = Flaky(bridge)
    home = Household(data_file, clock, OwnList(flaky))
    home.add(job())
    [entry] = stored(data_file)["entries"]
    due, note = "2026-12-30", "Keller"
    if lost == "update":
        home.run()
        due, note = "2027-01-03", "Dach"
        home.change(entry, job(due=due, note=note))
    # ensure_list, fetch, the look before writing, then the save
    flaky.left, flaky.after = 4, landed
    with pytest.raises(Crash):
        home.run()
    # what was never created cannot be typed into
    typed = typed and bool(own_items(bridge))
    if typed:
        item = the_item(bridge)
        item["title"] = "mein Titel"
        item["notes"] = f"von Hand\n{item['notes']}"
    home = Household(data_file, clock, OwnList(bridge))
    if later_change:
        due, note = "2027-01-10", "Speicher"
        home.change(entry, job(due=due, note=note))

    home.run()
    home.run()

    item = the_item(bridge)
    # a title typed after a write that arrived stays until the tool's own changes;
    # one over a new date that never arrived is written over
    stays = typed and not later_change and (landed or lost == "create")
    assert item["title"] == ("mein Titel" if stays else title_for(due))
    by_hand = ["von Hand"] if typed else []
    lines = item["notes"].splitlines()[:-1]  # the last one is the marker
    assert sorted(lines) == sorted([note, *by_hand])


@pytest.mark.parametrize("landed", [False, True], ids=["not written", "written"])
def test_a_note_taken_back_after_a_lost_write_is_taken_back(
    data_file, clock, bridge, landed
):
    flaky = Flaky(bridge)
    home = Household(data_file, clock, OwnList(flaky))
    home.add(job())
    [entry] = stored(data_file)["entries"]
    home.run()
    home.change(entry, job(note="Dach"))
    flaky.left, flaky.after = 4, landed
    with pytest.raises(Crash):
        home.run()

    home = Household(data_file, clock, OwnList(bridge))
    home.change(entry, job(note="Keller"))
    home.run()

    assert the_item(bridge)["notes"].splitlines()[:-1] == ["Keller"]


@pytest.mark.parametrize("landed", [False, True], ids=["not written", "written"])
def test_a_deadline_passed_after_a_lost_create_is_called_missed(
    data_file, clock, bridge, landed
):
    flaky = Flaky(bridge)
    home = Household(data_file, clock, OwnList(flaky))
    home.add(ELECTRICITY)
    clock.day = date(2027, 8, 19)
    flaky.left, flaky.after = 4, landed
    with pytest.raises(Crash):
        home.run()

    on(clock, Household(data_file, clock, OwnList(bridge)), "2027-10-02")

    assert MISSED_TITLE in titles(bridge)


def lists_of_the_tool(bridge) -> int:
    return sum(f["title"] == "Haushalt (Tool)" for f in bridge.lists.values())


@pytest.mark.parametrize("gone", [False, True], ids=["first list", "list deleted"])
def test_no_list_is_made_while_the_data_folder_cannot_be_written(
    home, bridge, data_file, gone
):
    home.add(job())
    if gone:
        home.run()
        bridge.lists.clear()
    data_file.parent.chmod(0o500)
    try:
        for _ in range(3):
            home.run()
        assert lists_of_the_tool(bridge) == 0
        [problem] = home.wall()["problems"]
        assert problem["code"] == "data_not_saved"
        assert str(data_file) in problem["text"]
        assert "Schreibrechte" in problem["text"]
    finally:
        data_file.parent.chmod(0o700)

    home.run()

    assert lists_of_the_tool(bridge) == 1
    assert codes(home) == []


def test_a_list_whose_id_could_not_be_saved_is_used_again(
    home, bridge, data_file, monkeypatch
):
    home.add(job())
    replace = os.replace

    def refuse_the_data_file(source, target):
        if target == data_file:
            raise OSError("locked")
        replace(source, target)

    monkeypatch.setattr("haushalt.store.os.replace", refuse_the_data_file)
    for _ in range(3):
        home.run()
    assert lists_of_the_tool(bridge) == 1
    assert codes(home) == ["data_not_saved"]
    monkeypatch.undo()

    home.run()

    assert lists_of_the_tool(bridge) == 1
    assert stored(data_file)["list"]["id"] in bridge.lists


# the install script by its full path, so that it runs from any folder
SCRIPT = Path(__file__).parent.parent / "haushalt" / "install.py"
INSTALL_COMMAND = f"{shlex.quote(sys.executable)} {shlex.quote(str(SCRIPT))}"


class Answering:
    """A bridge that refuses everything with one code."""

    def __init__(self, code: str) -> None:
        self.code = code

    def call(self, request: dict) -> dict:
        return {"ok": False, "error": self.code, "message": "x"}


@pytest.mark.parametrize(
    ("code", "said", "command"),
    [
        ("no_account", ["iCloud", "Systemeinstellungen"], None),
        ("no_helper", ["/opt/my tools/reminders", "Befehl"], INSTALL_COMMAND),
        ("failed", ["Ausgabe des Servers", "starte den Server neu"], None),
        (
            "no_access",
            ["Systemeinstellungen → Datenschutz & Sicherheit → Erinnerungen", "Befehl"],
            INSTALL_COMMAND,
        ),
    ],
)
def test_each_failure_says_what_to_do(data_file, clock, code, said, command):
    home = Household(
        data_file,
        clock,
        OwnList(Answering(code)),
        helper=Path("/opt/my tools/reminders"),
    )

    home.run()

    [problem] = home.wall()["problems"]
    for part in said:
        assert part in problem["text"]
    # set apart, never inside the sentence
    assert problem.get("command") == command
    assert "install.py" not in problem["text"]


@pytest.mark.parametrize("landed", [False, True], ids=["not written", "written"])
@pytest.mark.parametrize(
    ("old", "new"),
    [("Keller", ""), ("Dach\nKeller", "Keller"), ("Keller", "Keller\nDach")],
    ids=["emptied", "shortened", "lengthened"],
)
def test_a_lost_write_of_a_note_leaves_exactly_the_new_one(
    data_file, clock, bridge, old, new, landed
):
    flaky = Flaky(bridge)
    home = Household(data_file, clock, OwnList(flaky))
    home.add(job(note=old))
    [entry] = stored(data_file)["entries"]
    home.run()
    home.change(entry, job(note=new))
    flaky.left, flaky.after = 4, landed
    with pytest.raises(Crash):
        home.run()

    Household(data_file, clock, OwnList(bridge)).run()

    assert the_item(bridge)["notes"].splitlines()[:-1] == new.splitlines()


class SaveFails:
    """A bridge whose next save of a reminder ends as `how` says."""

    def __init__(self, bridge) -> None:
        self.bridge = bridge
        self.how: str | None = None

    def call(self, request: dict) -> dict:
        if request["op"] != "save" or self.how is None:
            return self.bridge.call(request)
        how, self.how = self.how, None
        if how in ("lands", "lost answer", "crash after"):
            answer = self.bridge.call(request)
            if how == "lands":
                return answer
        if how.startswith("crash"):
            raise Crash
        return {"ok": False, "error": "failed", "message": how}


LANDING = ("lands", "lost answer", "crash after")
NOT_LANDING = ("refused", "crash before")


def run_until_it_dies(home) -> None:
    with contextlib.suppress(Crash):
        home.run()


def edit_by_hand(item: dict, theirs: list[str], kind: str, moment: str) -> None:
    """Rename the reminder and type into its notes, keeping count in `theirs`."""
    item["title"] = f"mein Titel {moment}"
    lines = item["notes"].splitlines()
    if kind == "adds a line":
        theirs.append(f"von Hand {moment}")
        lines.insert(0, theirs[-1])
    else:  # rewrites the line the tool wrote
        at = next(i for i, line in enumerate(lines) if not line.startswith("von"))
        if lines[at] in theirs:
            theirs.remove(lines[at])
        lines[at] = f"{lines[at]}, {moment}"
        theirs.append(lines[at])
    item["notes"] = "\n".join(lines)


@pytest.mark.parametrize("kind", ["adds a line", "rewrites the note"])
@pytest.mark.parametrize("fails_again", [False, True], ids=["once", "twice"])
@pytest.mark.parametrize("later", [False, True], ids=["as it was", "changed again"])
@pytest.mark.parametrize("rename", ["never", "before", "after", "both"])
@pytest.mark.parametrize("write", [*LANDING, *NOT_LANDING])
@pytest.mark.parametrize("change", ["date", "name"])
def test_every_way_a_write_and_an_edit_by_hand_meet(
    data_file, clock, bridge, change, write, rename, later, fails_again, kind
):
    """What holds whatever happens: a title typed after the last write that
    landed stays until the tool's own changes again, a title of the tool that
    never landed is written, and no typed line is lost.
    """
    failing = SaveFails(bridge)
    home = Household(data_file, clock, OwnList(failing))
    home.add(job())
    [entry] = stored(data_file)["entries"]
    home.run()
    first_due = the_item(bridge)["due"]
    theirs: list[str] = []
    if rename in ("before", "both"):
        edit_by_hand(the_item(bridge), theirs, kind, "davor")

    # "date" moves title and due date, "name" the title alone
    fields = {"due": "2027-01-03"} if change == "date" else {"title": "Sieb"}
    home.change(entry, job(note="Dach", **fields))
    failing.how = write
    run_until_it_dies(home)
    if rename in ("after", "both"):
        edit_by_hand(the_item(bridge), theirs, kind, "danach")
    note = "Dach"
    if later:
        fields = {**fields, "due": "2027-01-10"}
        note = "Speicher"
        home.change(entry, job(note=note, **fields))
    home = Household(data_file, clock, OwnList(failing))
    if fails_again:
        failing.how = "refused"
        run_until_it_dies(home)
    failing.how = None
    home.run()
    home.run()

    item = the_item(bridge)
    assert (item["due"] != first_due) == (change == "date" or later)
    due = fields.get("due", "2026-12-30")
    name = fields.get("title", "Filter")
    tools = f"{name} (fällig {date.fromisoformat(due):%d.%m.%Y})"
    typed_after = rename in ("after", "both")
    # With the date unmoved, nothing on the item tells a write that landed from
    # one that did not: the title typed since stays, and a note that is not
    # there is written.
    unknowable = change == "name" and write != "lands"  # "lands" is answered
    if typed_after and not later and (write in LANDING or unknowable):
        assert item["title"] == "mein Titel danach"
    else:
        assert item["title"] == tools
    lines = item["notes"].splitlines()[:-1]  # the last one is the marker
    # a note of the tool they rewrote comes back only when the tool's changes, or
    # where it cannot be told that it ever arrived
    rewritten = kind == "rewrites the note" and typed_after
    stays_away = rewritten and not later and write in LANDING and not unknowable
    assert sorted(lines) == sorted(theirs if stays_away else [note, *theirs])


@pytest.mark.parametrize("rename", ["before", "after"])
@pytest.mark.parametrize("write", NOT_LANDING)
def test_a_renamed_contract_reminder_still_says_the_deadline_was_missed(
    data_file, clock, bridge, write, rename
):
    failing = SaveFails(bridge)
    home = Household(data_file, clock, OwnList(failing))
    home.add(ELECTRICITY)
    on(clock, home, "2027-09-30")
    if rename == "before":
        the_item(bridge)["title"] = "Strom!!"
    failing.how = write
    clock.day = date(2027, 10, 2)
    run_until_it_dies(home)
    if rename == "after":
        the_item(bridge)["title"] = "Strom!!"

    Household(data_file, clock, OwnList(bridge)).run()

    assert MISSED_TITLE in titles(bridge)


def test_a_date_moved_by_hand_does_not_count_as_a_lost_write(data_file, clock, bridge):
    failing = SaveFails(bridge)
    home = Household(data_file, clock, OwnList(failing))
    home.add(job())
    [entry] = stored(data_file)["entries"]
    home.run()
    home.change(entry, job(due="2027-01-03"))
    failing.how = "lost answer"
    home.run()
    the_item(bridge).update(title="mein Titel", due="2026-12-28T12:00")

    home.run()

    assert the_item(bridge)["title"] == "mein Titel"


@pytest.mark.parametrize("write", NOT_LANDING)
def test_a_new_title_typed_by_hand_follows_the_tool_back(
    data_file, clock, bridge, write
):
    failing = SaveFails(bridge)
    home = Household(data_file, clock, OwnList(failing))
    home.add(job())
    [entry] = stored(data_file)["entries"]
    home.run()
    home.change(entry, job(title="Sieb"))
    # what the tool is about to write, typed by hand first
    the_item(bridge)["title"] = "Sieb (fällig 30.12.2026)"
    failing.how = write
    run_until_it_dies(home)
    home = Household(data_file, clock, OwnList(bridge))
    home.change(entry, job())

    home.run()

    assert titles(bridge) == ["Filter (fällig 30.12.2026)"]


def test_a_date_removed_by_hand_from_a_lost_create_keeps_the_title_following(
    data_file, clock, bridge
):
    failing = SaveFails(bridge)
    home = Household(data_file, clock, OwnList(failing))
    home.add(job())
    [entry] = stored(data_file)["entries"]
    failing.how = "lost answer"
    home.run()
    the_item(bridge).update(title="mein Titel", due=None)
    home.change(entry, job(due="2027-01-03"))

    home.run()

    assert titles(bridge) == ["Filter (fällig 03.01.2027)"]


# Ticks made in Reminders.


def phone_tick(item: dict, day: str) -> None:
    item["completed"], item["completed_on"] = True, day


def item_titled(bridge, title: str) -> dict:
    [item] = [i for i in own_items(bridge) if i["title"] == title]
    return item


def dues(home) -> dict:
    return {i["title"]: i["due"] for i in items_of(home.wall())}


def test_a_tick_made_while_the_mac_was_off_counts_with_the_day_of_the_tick(
    home, bridge, clock, data_file
):
    home.add(job())
    home.run()
    phone_tick(the_item(bridge), "2026-12-28")

    on(clock, home, "2027-03-15")

    assert dues(home) == {"Filter": "2027-06-28"}
    [entry] = stored(data_file)["entries"].values()
    assert entry["last_done"] == "2026-12-28"


def test_a_tick_without_a_completion_date_counts_on_the_day_it_is_read(
    home, bridge, clock
):
    home.add(job())
    home.run()
    the_item(bridge)["completed"] = True

    on(clock, home, "2027-01-05")

    assert dues(home) == {"Filter": "2027-07-05"}


@pytest.mark.parametrize("first", ["phone, not yet read", "phone, read", "page"])
def test_a_tick_on_the_phone_and_on_the_page_counts_once(home, bridge, clock, first):
    # a fixed rhythm: a second count would move it one step further
    home.add({**job(), "mode": "fixed"})
    home.run()
    ref = ref_of(home, "Filter")
    item = the_item(bridge)
    if first == "page":
        home.tick(ref)
        phone_tick(item, "2026-12-26")
    else:
        phone_tick(item, "2026-12-24")
        if first == "phone, read":
            home.run()
        home.tick(ref)

    on(clock, home, "2026-12-27")
    on(clock, home, "2026-12-27")

    assert dues(home) == {"Filter": "2027-06-30"}


def test_a_tick_on_the_page_between_reading_and_taking_over_counts_once(
    data_file, clock, bridge
):
    class Interrupted:
        then = None

        def call(self, request):
            answer = bridge.call(request)
            if request["op"] == "fetch" and self.then:
                then, self.then = self.then, None
                then()
            return answer

    slow = Interrupted()
    home = Household(data_file, clock, OwnList(slow))
    home.add(job())
    home.run()
    phone_tick(the_item(bridge), "2026-12-26")
    ref = ref_of(home, "Filter")
    slow.then = lambda: home.tick(ref)

    on(clock, home, "2026-12-27")
    on(clock, home, "2026-12-27")

    assert slow.then is None
    # the page's tick, made on the 27th, and not the phone's of the 26th
    assert dues(home) == {"Filter": "2027-06-27"}


@pytest.mark.parametrize("failure", ["crash before the save", "save refused"])
def test_a_tick_whose_takeover_was_not_saved_is_taken_again_and_once(
    home, bridge, clock, data_file, monkeypatch, failure
):
    home.add(job())
    home.run()
    phone_tick(the_item(bridge), "2026-12-26")

    def fail(*paths):
        raise Crash if failure == "crash before the save" else OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr("haushalt.store.os.replace", fail)
        run_until_it_dies(home)

    on(clock, home, "2026-12-27")
    on(clock, home, "2026-12-27")

    assert dues(home) == {"Filter": "2027-06-26"}


def test_a_tick_on_the_missed_term_decides_that_term_only(home, bridge, clock):
    missed_and_next(clock, home)
    phone_tick(item_titled(bridge, MISSED_TITLE), "2028-08-21")

    on(clock, home, "2028-08-22")
    on(clock, home, "2028-08-22")

    assert [(i["due"], i["label"]) for i in items_of(home.wall())] == [
        ("2028-09-30", None)
    ]
    assert completed_by_title(bridge) == {MISSED_TITLE: True, NEXT_TITLE: False}


def test_a_tick_on_the_next_term_leaves_the_missed_one(home, bridge, clock):
    missed_and_next(clock, home)
    phone_tick(item_titled(bridge, NEXT_TITLE), "2028-08-21")

    on(clock, home, "2028-08-22")
    on(clock, home, "2028-08-22")

    assert [(i["due"], i["label"]) for i in items_of(home.wall())] == [
        ("2027-09-30", "Frist verpasst"),
        ("2029-09-30", None),
    ]


def test_a_tick_made_before_the_deadline_and_read_after_it_misses_nothing(
    home, bridge, clock
):
    home.add(ELECTRICITY)
    on(clock, home, "2027-08-19")
    phone_tick(the_item(bridge), "2027-09-01")

    on(clock, home, "2027-10-10")

    assert [(i["due"], i["label"]) for i in items_of(home.wall())] == [
        ("2028-09-30", None)
    ]


def test_a_tick_for_a_term_the_contract_no_longer_has_decides_no_other(
    home, bridge, clock, data_file
):
    home.add(ELECTRICITY)
    on(clock, home, "2027-08-19")
    phone_tick(the_item(bridge), "2027-08-20")
    [entry] = stored(data_file)["entries"]

    home.change(entry, {**ELECTRICITY, "contract_end": "2028-03-31"})
    on(clock, home, "2027-08-21")

    assert [(i["due"], i["label"]) for i in items_of(home.wall())] == [
        ("2027-12-31", None)
    ]
    on(clock, home, "2027-12-01")
    [new] = [i for i in own_items(bridge) if not i["completed"]]
    assert new["title"] == "Strom kündigen bis 31.12.2027"


@pytest.mark.parametrize("which", ["a copy", "an item whose id changed"])
def test_a_tick_on_an_item_that_is_left_alone_still_counts(home, bridge, clock, which):
    home.add(job())
    home.run()
    [list_id] = bridge.lists
    item = the_item(bridge)
    rest = {k: v for k, v in item.items() if k not in ("id", "list")}
    other = bridge.add_item(list_id, **rest)
    if which == "an item whose id changed":
        del bridge.lists[list_id]["items"][item["id"]]
    phone_tick(bridge.lists[list_id]["items"][other], "2026-12-26")
    before = copy.deepcopy(bridge.lists[list_id]["items"])

    on(clock, home, "2026-12-27")
    on(clock, home, "2026-12-27")

    assert dues(home) == {"Filter": "2027-06-26"}
    after = bridge.lists[list_id]["items"]
    assert {key: after[key] for key in before} == before


def test_a_tick_whose_next_date_is_beyond_the_calendar_stops_no_run(
    home, bridge, clock
):
    home.add({**job(), "every": [1000, "years"]})
    home.add(job(title="Andere"))
    home.run()
    phone_tick(item_titled(bridge, "Filter (fällig 30.12.2026)"), "9999-01-01")
    phone_tick(item_titled(bridge, "Andere (fällig 30.12.2026)"), "2026-12-26")

    on(clock, home, "2026-12-27")

    assert codes(home) == []
    assert dues(home) == {"Filter": "2026-12-30", "Andere": "2027-06-26"}


@pytest.mark.parametrize("write", ["refused", "crash before", "ticked meanwhile"])
def test_a_tick_on_a_reminder_not_yet_moved_does_not_tick_the_new_date(
    data_file, clock, bridge, write
):
    class Meanwhile(SaveFails):
        fetched = 0

        def call(self, request):
            if self.how == "ticked meanwhile" and request["op"] == "fetch":
                self.fetched += 1
                if self.fetched == 2:  # the look right before writing
                    phone_tick(the_item(bridge), "2026-12-24")
                    self.how = None
            return super().call(request)

    failing = Meanwhile(bridge)
    home = Household(data_file, clock, OwnList(failing))
    home.add(job())
    home.run()
    home.change(ref_of(home, "Filter")["entry"], job(due="2027-01-03"))
    failing.how, failing.fetched = write, 0
    run_until_it_dies(home)
    if write != "ticked meanwhile":
        phone_tick(the_item(bridge), "2026-12-24")

    home.run()
    home.run()

    assert dues(home) == {"Filter": "2027-01-03"}
    assert completed_by_title(bridge) == {
        "Filter (fällig 30.12.2026)": True,
        "Filter (fällig 03.01.2027)": False,
    }


@pytest.mark.parametrize("write", LANDING)
def test_a_tick_on_a_reminder_already_moved_ticks_the_new_date(
    data_file, clock, bridge, write
):
    failing = SaveFails(bridge)
    home = Household(data_file, clock, OwnList(failing))
    home.add(job())
    home.run()
    home.change(ref_of(home, "Filter")["entry"], job(due="2027-01-03"))
    failing.how = write
    run_until_it_dies(home)
    phone_tick(the_item(bridge), "2026-12-26")

    on(clock, home, "2026-12-27")

    assert dues(home) == {"Filter": "2027-06-26"}


@pytest.mark.parametrize("run_between", [False, True])
@pytest.mark.parametrize(
    ("how", "retitled", "counted"),
    [
        ("refused", True, False),
        ("lost answer", False, True),
    ],
)
def test_a_tick_after_a_date_moved_within_the_same_reminder_day(
    home_with, data_file, how, retitled, counted, run_between
):
    home, failing, bridge = home_with
    home.add(job(due="2026-12-27", lead=14))
    home.run()
    home.change(ref_of(home, "Filter")["entry"], job(due="2026-12-29", lead=14))
    before = the_item(bridge)["due"]
    failing.how = how
    run_until_it_dies(home)
    assert the_item(bridge)["due"] == before
    if retitled:
        the_item(bridge)["title"] = "mein Titel"
    if run_between:
        failing.how = how
        run_until_it_dies(home)
    failing.how = None
    phone_tick(the_item(bridge), "2026-12-24")

    home.run()
    home.run()

    assert dues(home) == {"Filter": "2027-06-24" if counted else "2026-12-29"}


def test_a_tick_counts_where_the_item_showed_the_date_before_a_refused_write(
    home_with,
):
    home, failing, bridge = home_with
    home.add(job())
    home.run()
    entry_id = ref_of(home, "Filter")["entry"]
    home.change(entry_id, job(due="2027-01-03"))
    failing.how = "refused"
    run_until_it_dies(home)
    # back to the date the reminder still shows, with another note to write
    home.change(entry_id, job(note="Dach"))
    failing.how = "refused"
    run_until_it_dies(home)
    assert the_item(bridge)["notes"].splitlines()[0] == "Keller"
    failing.how = None
    the_item(bridge)["title"] = "mein Titel"
    phone_tick(the_item(bridge), "2026-12-24")

    home.run()

    assert dues(home) == {"Filter": "2027-06-24"}


@pytest.fixture
def home_with(data_file, clock, bridge):
    failing = SaveFails(bridge)
    return Household(data_file, clock, OwnList(failing)), failing, bridge


# The reminder of the month, which says that the tool runs.


def draft_of(kind: str, moved: int = 0, title: str | None = None) -> dict:
    """A job or a contract, with the date it was given `moved` times."""
    if kind == "job":
        due = ("2026-12-30", "2027-01-03", "2027-01-05")[moved]
        draft = job(due=due)
    else:
        end = ("2027-12-31", "2027-12-15", "2027-11-30")[moved]
        draft = {**ELECTRICITY, "contract_end": end}
    return {**draft, "title": title} if title else draft


# What happens after the date moved, before and with the tick.
THEN = (
    "refused",
    "crash before",
    "refused twice",
    "ticked",
    "retitled",
    "retitled, then a run",
)
# A reminder that was never created cannot be touched before the next run.
CASES = [
    (kind, old, how, then)
    for kind in ("job", "contract")
    for old in ("create", "title", "date")
    for how in (*LANDING, *NOT_LANDING)
    for then in THEN
    if not (
        old == "create"
        and how in NOT_LANDING
        and then in ("ticked", "retitled", "retitled, then a run")
    )
]


@pytest.mark.parametrize(("kind", "old", "how", "then"), CASES)
def test_what_was_written_for_the_former_date_says_nothing_about_the_new_one(
    data_file, clock, bridge, kind, old, how, then
):
    class Meanwhile(SaveFails):
        fetched: int | None = None

        def call(self, request):
            if self.fetched is not None and request["op"] == "fetch":
                self.fetched += 1
                if self.fetched == 2:  # the look right before writing
                    phone_tick(the_item(bridge), clock.day.isoformat())
            return super().call(request)

    failing = Meanwhile(bridge)
    home = Household(data_file, clock, OwnList(failing))
    if kind == "contract":
        clock.day = date(2027, 8, 19)
    bridge.today = clock.day.isoformat()
    home.add(draft_of(kind))
    if old != "create":
        home.run()
    [entry_id] = stored(data_file)["entries"]
    if old == "title":
        home.change(entry_id, draft_of(kind, title="Sieb"))
    elif old == "date":
        home.change(entry_id, draft_of(kind, 1))
    failing.how = how
    run_until_it_dies(home)
    # the date moves, and no write for the new one gets there
    moved = 2 if old == "date" else 1
    title = "Sieb" if old == "title" else None
    home.change(entry_id, draft_of(kind, moved, title))
    wanted = dues(home)
    if then == "ticked":
        failing.fetched = 0
        run_until_it_dies(home)
        failing.fetched = None
    else:
        for _ in range(2 if then == "refused twice" else 1):
            failing.how = "crash before" if then == "crash before" else "refused"
            run_until_it_dies(home)
        if then.startswith("retitled"):
            for item in own_items(bridge):
                item["title"] = "mein Titel"
        if then == "retitled, then a run":
            failing.how = "refused"
            run_until_it_dies(home)
        failing.how = None
        for item in own_items(bridge):
            phone_tick(item, clock.day.isoformat())

    home.run()
    home.run()

    assert dues(home) == wanted
    [record] = [r for r in date_records(data_file).values() if r["state"] == "open"]
    [shown] = [i for i in own_items(bridge) if not i["completed"]]
    assert shown["title"] == record["title"]


def beat_texts(bridge) -> list:
    return [(b["title"], b["due"], b["completed"]) for b in beats(bridge)]


DECEMBER = "Haushalt läuft. Als Nächstes: Filter (fällig 30.12.2026)"


def test_the_first_run_of_a_month_makes_one_reminder_with_an_alarm(home, bridge, clock):
    home.add(job())

    home.run()
    on(clock, home, "2026-12-31")

    assert beat_texts(bridge) == [(DECEMBER, "2026-12-24T09:00", False)]


def test_the_reminder_of_a_month_is_not_made_ahead(home, bridge, clock):
    home.add(job(due="2027-06-30"))
    home.run()
    on(clock, home, "2026-12-31", at=time(23, 59))
    assert len(beats(bridge)) == 1

    on(clock, home, "2027-01-01", at=time(0, 0))

    assert [(b["due"], b["completed"]) for b in beats(bridge)] == [
        ("2026-12-24T09:00", True),
        ("2027-01-01T09:00", False),
    ]


def test_the_reminder_of_a_month_names_the_next_three_dates(home, bridge):
    for title, due in [
        ("Vier", "2027-04-01"),
        ("Zwei", "2027-02-01"),
        ("Eins", "2026-12-01"),
        ("Drei", "2027-03-01"),
    ]:
        home.add(job(title=title, due=due))

    home.run()

    assert [b["title"] for b in beats(bridge)] == [
        (
            "Haushalt läuft. Als Nächstes: Eins (fällig 01.12.2026); "
            "Zwei (fällig 01.02.2027); Drei (fällig 01.03.2027)"
        )
    ]


def test_with_no_date_the_reminder_of_a_month_says_so(home, bridge):
    home.run()

    assert [b["title"] for b in beats(bridge)] == [
        "Haushalt läuft. Zurzeit steht nichts an."
    ]


@pytest.mark.parametrize("gone", ["deleted", "ticked"])
def test_the_reminder_of_a_month_is_not_made_twice(home, bridge, clock, gone):
    home.run()
    [list_id] = bridge.lists
    [beat] = beats(bridge)
    if gone == "deleted":
        del bridge.lists[list_id]["items"][beat["id"]]
    else:
        phone_tick(beat, "2026-12-24")

    for day in ("2026-12-25", "2026-12-26", "2026-12-27"):
        on(clock, home, day)

    assert len(beats(bridge)) == (0 if gone == "deleted" else 1)
    assert codes(home) == []


def test_a_new_month_leaves_a_ticked_reminder_as_it_is(home, bridge, clock, data_file):
    home.run()
    phone_tick(beats(bridge)[0], "2026-12-26")
    ticked = copy.deepcopy(beats(bridge)[0])
    on(clock, home, "2026-12-27")

    on(clock, home, "2027-01-02")
    on(clock, home, "2027-01-03")

    assert ticked in beats(bridge)
    assert [r["key"] for r in stored(data_file)["reminders"].values()] == [
        "heartbeat/2027-01"
    ]


@pytest.mark.parametrize("failure", ["crash", "lost answer", "failed save"])
def test_the_reminder_of_a_month_is_made_once_whatever_fails(
    data_file, clock, bridge, failure
):
    class Failing:
        on = True

        def call(self, request):
            if request["op"] != "save" or not self.on:
                return bridge.call(request)
            self.on = False
            if failure == "failed save":
                return {"ok": False, "error": "failed", "message": ""}
            bridge.call(request)
            if failure == "crash":
                raise Crash
            return {"ok": False, "error": "failed", "message": ""}

    failing = Failing()
    home = Household(data_file, clock, OwnList(failing))
    run_until_it_dies(home)

    Household(data_file, clock, OwnList(bridge)).run()
    Household(data_file, clock, OwnList(bridge)).run()

    assert not failing.on
    assert len(beats(bridge)) == 1


def test_a_reminder_of_a_month_that_never_reached_reminders_is_dropped(
    data_file, clock, bridge
):
    class Refusing:
        def call(self, request):
            if request["op"] == "save":
                return {"ok": False, "error": "failed", "message": ""}
            return bridge.call(request)

    Household(data_file, clock, OwnList(Refusing())).run()
    on_day = Household(data_file, clock, OwnList(bridge))

    on(clock, on_day, "2027-02-03")

    assert [b["due"] for b in beats(bridge)] == ["2027-02-03T09:00"]
    assert len(stored(data_file)["reminders"]) == 1


def test_a_tick_on_a_moved_reminder_counts_though_a_later_write_failed(
    data_file, clock, bridge
):
    failing = SaveFails(bridge)
    home = Household(data_file, clock, OwnList(failing))
    home.add(job())
    home.run()
    entry = ref_of(home, "Filter")["entry"]
    home.change(entry, job(due="2027-01-03"))
    failing.how = "lost answer"
    run_until_it_dies(home)
    home.change(entry, job(due="2027-01-03", title="Sieb"))
    failing.how = "refused"
    run_until_it_dies(home)
    phone_tick(the_item(bridge), "2026-12-26")

    on(clock, home, "2026-12-27")

    assert dues(home) == {"Sieb": "2027-06-26"}


def test_a_copy_left_open_after_a_tick_is_still_pointed_out(home, bridge, clock):
    home.add(job())
    home.run()
    [list_id] = bridge.lists
    item = the_item(bridge)
    rest = {k: v for k, v in item.items() if k not in ("id", "list")}
    other = bridge.add_item(list_id, **rest)
    phone_tick(item, "2026-12-26")

    on(clock, home, "2026-12-27")
    on(clock, home, "2026-12-27")

    assert codes(home) == ["reminder_duplicate"]
    phone_tick(bridge.lists[list_id]["items"][other], "2026-12-27")
    home.run()
    assert codes(home) == []
    assert dues(home) == {"Filter": "2027-06-26"}


def test_a_tick_on_an_item_whose_id_changed_does_not_let_it_be_removed(home, bridge):
    home.add(job())
    home.run()
    [found] = [f for f in bridge.lists.values() if f["title"] == "Haushalt (Tool)"]
    item = the_item(bridge)
    del found["items"][item["id"]]
    changed = {**item, "id": "changed"}
    found["items"]["changed"] = changed
    entry_id = ref_of(home, "Filter")["entry"]
    phone_tick(changed, "2026-12-24")
    home.run()

    home.delete(entry_id)
    home.run()

    assert the_item(bridge)["id"] == "changed"


def test_a_new_month_ticks_off_a_monthly_reminder_whose_answer_was_lost(
    data_file, clock, bridge
):
    failing = SaveFails(bridge)
    home = Household(data_file, clock, OwnList(failing))
    failing.how = "lost answer"
    home.run()
    [december] = beats(bridge)

    on(clock, home, "2027-01-02")

    assert december["completed"] is True


def test_a_date_moved_back_before_any_write_takes_ticks_again(data_file, clock, bridge):
    failing = SaveFails(bridge)
    home = Household(data_file, clock, OwnList(failing))
    home.add(job())
    home.run()
    entry = ref_of(home, "Filter")["entry"]
    home.change(entry, job(due="2027-01-03"))
    failing.how = "refused"
    home.run()
    home.change(entry, job())
    home.run()  # the reminder shows that date already: nothing to write
    phone_tick(the_item(bridge), "2026-12-26")

    on(clock, home, "2026-12-27")

    assert dues(home) == {"Filter": "2027-06-26"}


def test_a_tick_between_reading_and_moving_is_no_problem(data_file, clock, bridge):
    class Meanwhile:
        fetched: int | None = None

        def call(self, request):
            if self.fetched is not None and request["op"] == "fetch":
                self.fetched += 1
                if self.fetched == 2:  # the look right before writing
                    phone_tick(the_item(bridge), "2026-12-24")
            return bridge.call(request)

    meanwhile = Meanwhile()
    home = Household(data_file, clock, OwnList(meanwhile))
    home.add(job())
    home.run()
    home.change(ref_of(home, "Filter")["entry"], job(due="2027-01-03"))
    meanwhile.fetched = 0

    home.run()

    assert codes(home) == []
    assert the_item(bridge)["title"] == "Filter (fällig 30.12.2026)"
