"""The copy of the data file in iCloud Drive; a directory stands for the drive."""

import json

import pytest
from drafts import ELECTRICITY, SMOKE_DETECTOR, items_of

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

    home = Household(data_file, clock, icloud=icloud)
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
