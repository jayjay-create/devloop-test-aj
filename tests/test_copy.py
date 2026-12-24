"""The copy of the data file in iCloud Drive; a directory stands for the drive."""

import json
import os
import pwd
import threading
from pathlib import Path

import pytest
from drafts import ELECTRICITY, SMOKE_DETECTOR, items_of

from haushalt import store
from haushalt.bridge import FakeBridge
from haushalt.household import Household
from haushalt.ownlist import OwnList


@pytest.fixture
def icloud(tmp_path):
    root = tmp_path / "iCloud Drive"
    root.mkdir()
    return root


def copy_of(icloud):
    return icloud / "Haushalt" / "data.json"


def codes(wall) -> list:
    return [problem["code"] for problem in wall["problems"]]


def test_after_every_change_the_copy_holds_what_the_data_file_holds(
    data_file, clock, icloud
):
    home = Household(data_file, clock, OwnList(FakeBridge()), icloud=icloud)

    def same() -> dict:
        copied = json.loads(copy_of(icloud).read_text(encoding="utf-8"))
        assert copied == json.loads(data_file.read_text(encoding="utf-8"))
        return copied

    home.add(SMOKE_DETECTOR)
    wall = home.add(ELECTRICITY)
    assert len(same()["entries"]) == 2

    # a run writes the ledger of the reminders
    home.run()
    assert same()["list"]["id"]

    by_title = {item["title"]: item["ref"] for item in items_of(wall)}
    job = by_title[SMOKE_DETECTOR["title"]]
    contract = by_title[ELECTRICITY["title"]]
    home.change(job["entry"], SMOKE_DETECTOR | {"note": "Keller"})
    assert same()["entries"][job["entry"]]["note"] == "Keller"
    home.tick(job)
    assert same()["entries"][job["entry"]]["last_done"] == "2026-12-24"
    home.cancel(contract["entry"])
    assert same()["entries"][contract["entry"]]["ended"] == "2026-12-24"
    home.delete(job["entry"])
    assert job["entry"] not in same()["entries"]
    assert codes(home.wall()) == []


def test_a_missing_icloud_drive_is_not_created_and_the_change_is_kept(
    data_file, clock, tmp_path
):
    root = tmp_path / "iCloud Drive"

    wall = Household(data_file, clock, icloud=root).add(SMOKE_DETECTOR)

    assert not root.exists()
    assert codes(wall) == ["copy_failed"]
    [problem] = wall["problems"]
    for said in ("iCloud Drive", "Systemeinstellungen", "Mac gespeichert"):
        assert said in problem["text"]
    [item] = items_of(Household(data_file, clock).wall())
    assert item["title"] == SMOKE_DETECTOR["title"]


def test_a_failed_copy_is_made_up_by_the_next_run(data_file, clock, tmp_path):
    root = tmp_path / "iCloud Drive"
    home = Household(data_file, clock, icloud=root)
    home.add(SMOKE_DETECTOR)

    root.mkdir()
    home.run()

    assert copy_of(root).read_bytes() == data_file.read_bytes()
    assert codes(home.wall()) == []


def test_at_start_the_data_that_is_there_is_copied(data_file, clock, icloud):
    Household(data_file, clock).add(SMOKE_DETECTOR)

    Household(data_file, clock, icloud=icloud).copy()

    assert copy_of(icloud).read_bytes() == data_file.read_bytes()


@pytest.mark.parametrize("held", ["{ half", None], ids=["unreadable", "no data file"])
def test_a_good_copy_is_not_replaced_by_what_cannot_be_read(
    data_file, clock, icloud, held
):
    Household(data_file, clock, icloud=icloud).add(SMOKE_DETECTOR)
    good = copy_of(icloud).read_bytes()
    if held is None:
        data_file.unlink()
    else:
        data_file.write_text(held)

    home = with_reminders(data_file, clock, icloud)
    home.copy()
    home.run()

    assert copy_of(icloud).read_bytes() == good


def test_data_of_the_copys_own_origin_that_cannot_be_read_is_not_copied(
    data_file, clock, icloud, good
):
    # edited by hand: the copy would take it for its own document
    held = json.loads(good)
    [entry] = held["entries"].values()
    entry["due"] = "24.12.2027"
    data_file.write_text(json.dumps(held), encoding="utf-8")

    home = with_reminders(data_file, clock, icloud)
    home.copy()
    home.run()

    assert copy_of(icloud).read_bytes() == good


def test_a_copy_that_cannot_be_written_leaves_nothing_behind(data_file, clock, icloud):
    copy_of(icloud).mkdir(parents=True)  # a folder where the file belongs

    wall = Household(data_file, clock, icloud=icloud).add(SMOKE_DETECTOR)

    assert codes(wall) == ["copy_failed"]
    assert [path.name for path in (icloud / "Haushalt").iterdir()] == ["data.json"]


def test_without_an_icloud_drive_named_nothing_is_copied_or_said(
    data_file, clock, tmp_path
):
    home = Household(data_file, clock)

    wall = home.add(SMOKE_DETECTOR)
    home.copy()

    assert codes(wall) == []
    assert sorted(path.name for path in tmp_path.iterdir()) == ["Haushalt"]
    assert [path.name for path in data_file.parent.iterdir()] == ["data.json"]


def with_reminders(data_file, clock, icloud) -> Household:
    """As the server started at login is built."""
    return Household(data_file, clock, OwnList(FakeBridge()), icloud=icloud)


@pytest.fixture
def good(data_file, clock, icloud) -> bytes:
    """A copy that holds an entry, and the data file it was made from."""
    Household(data_file, clock, icloud=icloud).add(SMOKE_DETECTOR)
    return copy_of(icloud).read_bytes()


@pytest.mark.parametrize("held", ["no data file", "unreadable, then removed"])
def test_a_copy_with_entries_outlives_data_that_began_anew(
    data_file, clock, icloud, good, held
):
    if held != "no data file":
        data_file.write_text("{ half")
        with_reminders(data_file, clock, icloud).run()
    data_file.unlink()

    home = with_reminders(data_file, clock, icloud)
    home.copy()
    assert codes(home.wall()) == ["copy_held"]  # said before anything is typed
    home.run()
    assert copy_of(icloud).read_bytes() == good
    wall = home.add(ELECTRICITY)
    assert copy_of(icloud).read_bytes() == good
    assert "copy_held" in codes(wall)

    # a restart finds a data file, and it still is not the copy's
    again = with_reminders(data_file, clock, icloud)
    again.copy()
    again.run()
    again.add(SMOKE_DETECTOR)
    assert copy_of(icloud).read_bytes() == good
    assert codes(again.wall()) == ["copy_held"]


@pytest.mark.parametrize(
    "held", [b"{ half", b"[]", b'{"entries": 1}'], ids=["half", "a list", "a number"]
)
def test_a_copy_that_cannot_be_read_is_not_replaced(data_file, clock, icloud, held):
    copy_of(icloud).parent.mkdir()
    copy_of(icloud).write_bytes(held)

    wall = Household(data_file, clock, icloud=icloud).add(SMOKE_DETECTOR)

    assert copy_of(icloud).read_bytes() == held
    assert codes(wall) == ["copy_held"]


def test_once_the_copy_is_renamed_the_new_data_is_copied(
    data_file, clock, icloud, good
):
    data_file.unlink()
    home = with_reminders(data_file, clock, icloud)
    home.add(ELECTRICITY)
    # settled: the run after the rename has nothing of its own to save
    home.run()

    copy_of(icloud).rename(copy_of(icloud).with_name("data old.json"))
    home.run()

    assert copy_of(icloud).read_bytes() == data_file.read_bytes()
    assert codes(home.wall()) == []


def test_a_copy_put_back_is_carried_on(data_file, clock, icloud, good):
    data_file.unlink()
    with_reminders(data_file, clock, icloud).add(ELECTRICITY)

    data_file.write_bytes(good)
    home = with_reminders(data_file, clock, icloud)
    home.copy()
    wall = home.add(ELECTRICITY)

    assert copy_of(icloud).read_bytes() == data_file.read_bytes()
    assert codes(wall) == []


def test_a_copy_without_entries_is_replaced(data_file, clock, icloud):
    first = Household(data_file, clock, icloud=icloud)
    [item] = items_of(first.add(SMOKE_DETECTOR))
    first.delete(item["ref"]["entry"])
    data_file.unlink()

    wall = Household(data_file, clock, icloud=icloud).add(ELECTRICITY)

    assert copy_of(icloud).read_bytes() == data_file.read_bytes()
    assert codes(wall) == []


def test_a_first_start_with_nothing_anywhere_reports_no_problem(
    data_file, clock, icloud
):
    home = with_reminders(data_file, clock, icloud)

    home.copy()
    assert codes(home.wall()) == []
    home.run()

    assert codes(home.wall()) == []


def test_a_change_made_while_copying_at_start_is_in_the_copy(
    data_file, clock, icloud, monkeypatch
):
    Household(data_file, clock).add(SMOKE_DETECTOR)
    home = Household(data_file, clock, icloud=icloud)
    replace = store.replace_file
    other = threading.Thread(target=home.add, args=(ELECTRICITY,))

    def replace_late(target, content):
        # the page writes after the copy read the data file, before it lands
        if target == copy_of(icloud) and other.ident is None:
            other.start()
            other.join(timeout=0.5)
        replace(target, content)

    monkeypatch.setattr(store, "replace_file", replace_late)
    home.copy()
    other.join(timeout=5)

    assert copy_of(icloud).read_bytes() == data_file.read_bytes()


def test_no_test_runs_with_the_persons_own_home():
    """iCloud Drive and the data file lie under it."""
    assert Path.home() != Path(pwd.getpwuid(os.getuid()).pw_dir)
