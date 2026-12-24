import json
from datetime import date

import pytest
from drafts import CAR_INSPECTION, SMOKE_DETECTOR

from haushalt.household import Household, Invalid
from haushalt.store import Unreadable


def items(wall):
    return [item for month in wall["months"] for item in month["items"]] + wall[
        "beyond"
    ]


def test_a_maintenance_job_is_on_the_wall_after_a_restart(data_file, clock):
    Household(data_file, clock).add(SMOKE_DETECTOR)

    wall = Household(data_file, clock).wall()

    [item] = items(wall)
    assert item["kind"] == "maintenance"
    assert item["title"] == "Rauchmelder prüfen"
    assert item["note"] == "Flur und Schlafzimmer"
    assert item["due"] == "2027-01-12"
    stored = Household(data_file, clock).entry(item["ref"]["entry"])
    assert stored is not None
    assert stored["every"] == [6, "months"]
    assert stored["mode"] == "after_completion"
    assert stored["lead_days"] == 7


def test_an_inspection_date_carries_its_own_kind(data_file, clock):
    Household(data_file, clock).add(CAR_INSPECTION)

    [item] = items(Household(data_file, clock).wall())

    assert item["kind"] == "inspection"
    assert item["kind_text"] == "Prüftermin"
    assert item["title"] == "TÜV"
    assert item["due"] == "2027-03-31"
    assert item["due_text"] == "31.03.2027"
    stored = Household(data_file, clock).entry(item["ref"]["entry"])
    assert stored is not None
    assert stored["lead_days"] == 28


def test_the_wall_has_twelve_months_and_keeps_what_lies_outside(data_file, clock):
    home = Household(data_file, clock)
    for title, first_due in [
        ("alt", "2026-10-01"),
        ("bald", "2027-01-07"),
        ("später", "2027-01-08"),
        ("fern", "2027-12-01"),
    ]:
        home.add(SMOKE_DETECTOR | {"title": title, "first_due": first_due})

    wall = home.wall()

    assert wall["empty"] is False
    assert [month["label"] for month in wall["months"]][:2] == [
        "Dezember 2026",
        "Januar 2027",
    ]
    assert len(wall["months"]) == 12
    tones = {
        month["label"]: [(item["title"], item["tone"]) for item in month["items"]]
        for month in wall["months"]
        if month["items"]
    }
    assert tones == {
        "Dezember 2026": [("alt", "overdue")],
        "Januar 2027": [("bald", "soon"), ("später", "later")],
    }
    assert [item["title"] for item in wall["beyond"]] == ["fern"]


def test_preview_names_the_dates_and_saves_nothing(data_file, clock):
    preview = Household(data_file, clock).preview(SMOKE_DETECTOR)

    assert preview == {
        "due": "2027-01-12",
        "due_text": "12.01.2027",
        "next": "2027-07-12",
    }
    assert not data_file.exists()


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"kind": "birthday"}, "kind"),
        ({"title": "  "}, "title"),
        ({"note": None}, "note"),
        ({"first_due": "12.01.2027"}, "first_due"),
        ({"every": [0, "months"]}, "every"),
        ({"every": [1, "fortnights"]}, "every"),
        ({"every": [True, "months"]}, "every"),
        ({"every": 6}, "every"),
        ({"first_due": "9999-12-31"}, "every"),
        ({"mode": "whenever"}, "mode"),
        ({"lead_days": -1}, "lead_days"),
    ],
)
def test_an_invalid_draft_is_refused_and_nothing_is_saved(
    data_file, clock, change, field
):
    home = Household(data_file, clock)

    with pytest.raises(Invalid) as refused:
        home.add(SMOKE_DETECTOR | change)

    assert refused.value.field == field
    assert refused.value.message
    assert not data_file.exists()


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{ half a file",
        b"\xff\xfe",
        b"[]",
        b'{"schema": 2, "entries": {}}',
        b'{"schema": 1}',
        b'{"schema": 1, "entries": {"e_1": {"kind": "maintenance"}}}',
    ],
)
def test_an_unreadable_data_file_is_never_overwritten(data_file, clock, content):
    data_file.parent.mkdir()
    data_file.write_bytes(content)
    home = Household(data_file, clock)

    wall = home.wall()
    with pytest.raises(Unreadable):
        home.add(SMOKE_DETECTOR)

    assert data_file.read_bytes() == content
    assert wall["empty"] is False
    assert [problem["code"] for problem in wall["problems"]] == ["data_unreadable"]
    assert items(wall) == []
    assert home.entry("e_1") is None


def test_a_year_typed_with_two_digits_is_refused(data_file, clock):
    with pytest.raises(Invalid) as refused:
        Household(data_file, clock).add(SMOKE_DETECTOR | {"first_due": "0027-01-03"})

    assert refused.value.field == "first_due"
    assert not data_file.exists()


def test_a_refused_repeat_names_both_limits(data_file, clock):
    with pytest.raises(Invalid) as refused:
        Household(data_file, clock).add(SMOKE_DETECTOR | {"every": [1095, "days"]})

    assert "1 bis 1000" in refused.value.message


def test_a_data_file_that_cannot_be_read_is_not_taken_for_empty(data_file, clock):
    data_file.mkdir(parents=True)

    with pytest.raises(Unreadable):
        Household(data_file, clock).add(SMOKE_DETECTOR)


def add(home, **changes) -> dict:
    """Add one entry and return its item on the wall."""
    [item] = items(home.add(SMOKE_DETECTOR | changes))
    return item


def test_a_tick_counts_a_repeat_from_the_completion_date(data_file, clock):
    home = Household(data_file, clock)
    item = add(home)
    clock.day = date(2027, 1, 20)

    [after] = items(home.tick(item["ref"]))

    assert after["due"] == "2027-07-20"


@pytest.mark.parametrize(
    ("ticked_on", "expected"),
    [
        # early: the date after the current one
        (date(2026, 12, 24), "2027-07-12"),
        # late: the first date after the day of the tick
        (date(2028, 3, 1), "2028-07-12"),
    ],
)
def test_a_tick_keeps_a_fixed_rhythm(data_file, clock, ticked_on, expected):
    home = Household(data_file, clock)
    item = add(home, mode="fixed")
    clock.day = ticked_on

    [after] = items(home.tick(item["ref"]))

    assert after["due"] == expected


def test_a_fixed_rhythm_on_the_31st_stays_at_the_end_of_the_month(data_file, clock):
    home = Household(data_file, clock)
    item = add(home, mode="fixed", first_due="2027-01-31", every=[1, "months"])

    seen = []
    for _ in range(3):
        [item] = items(home.tick(item["ref"]))
        seen.append(item["due"])

    assert seen == ["2027-02-28", "2027-03-31", "2027-04-30"]


def test_ticking_the_same_occurrence_twice_counts_once(data_file, clock):
    home = Household(data_file, clock)
    item = add(home, mode="fixed")

    home.tick(item["ref"])
    [after] = items(home.tick(item["ref"]))

    assert after["due"] == "2027-07-12"


def test_of_completions_only_the_last_date_is_kept(data_file, clock):
    home = Household(data_file, clock)
    item = add(home)
    clock.day = date(2027, 1, 13)
    [item] = items(home.tick(item["ref"]))
    clock.day = date(2027, 7, 15)

    home.tick(item["ref"])

    stored = home.entry(item["ref"]["entry"])
    assert stored is not None
    assert stored["last_done"] == "2027-07-15"
    assert "2027-01-13" not in data_file.read_text()


@pytest.mark.parametrize(
    "ref",
    [None, [], {}, {"entry": ["e"], "key": "2027-01-12"}, {"entry": "e_1"}],
)
def test_a_tick_that_names_no_occurrence_is_refused(data_file, clock, ref):
    home = Household(data_file, clock)
    add(home)
    before = data_file.read_bytes()

    with pytest.raises(Invalid):
        home.tick(ref)

    assert data_file.read_bytes() == before


def test_a_tick_on_an_entry_that_is_gone_changes_nothing(data_file, clock):
    home = Household(data_file, clock)
    add(home)
    before = data_file.read_bytes()

    home.tick({"entry": "e_none", "key": "2027-01-12"})

    assert data_file.read_bytes() == before


def test_a_next_date_beyond_the_calendar_is_refused(data_file, clock):
    home = Household(data_file, clock)
    item = add(home, mode="fixed", first_due="9999-06-01", every=[6, "months"])
    [item] = items(home.tick(item["ref"]))
    before = data_file.read_bytes()

    with pytest.raises(Invalid):
        home.tick(item["ref"])

    assert data_file.read_bytes() == before


@pytest.mark.parametrize(
    "field",
    [
        {"every": 6},
        {"every": [0, "months"]},
        {"mode": "whenever"},
        {"anchor": "soon"},
        {"last_done": 3},
    ],
)
def test_a_schedule_that_cannot_be_read_is_never_overwritten(data_file, clock, field):
    home = Household(data_file, clock)
    item = add(home)
    data = json.loads(data_file.read_text())
    data["entries"][item["ref"]["entry"]] |= field
    data_file.write_text(json.dumps(data))
    before = data_file.read_bytes()

    with pytest.raises(Unreadable):
        home.tick(item["ref"])

    assert data_file.read_bytes() == before
