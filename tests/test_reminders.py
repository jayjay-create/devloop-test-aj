"""`Household.run()` against the stand-in for Apple Reminders."""

import copy
import json
import random
import threading
from datetime import date, time, timedelta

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


def own_items(bridge) -> list:
    lists = [f for f in bridge.lists.values() if f["title"] == "Haushalt (Tool)"]
    return [item for found in lists for item in found["items"].values()]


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

    [record] = stored(data_file)["reminders"].values()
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
    [record] = stored(data_file)["reminders"].values()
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
    [record] = stored(data_file)["reminders"].values()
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


def test_an_item_whose_id_changed_is_left_alone_and_the_page_says_so(
    home, bridge, clock
):
    home.add(job())
    home.run()
    items = next(iter(bridge.lists.values()))["items"]
    [(old_id, item)] = items.items()
    del items[old_id]
    items["new-id"] = {**item, "id": "new-id"}
    before = copy.deepcopy(items)

    on(clock, home, "2026-12-27")
    on(clock, home, "2026-12-27")
    home.tick(ref_of(home, "Filter"))
    home.run()

    changed = {key: value for key, value in items.items() if key == "new-id"}
    assert changed == before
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
    assert stored(data_file)["reminders"] == {}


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

    [record] = stored(data_file)["reminders"].values()
    assert record["item_id"] == the_item(bridge)["id"]
