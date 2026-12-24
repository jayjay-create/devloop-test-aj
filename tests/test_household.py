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
