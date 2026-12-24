import json
from datetime import date

import pytest
from drafts import CAR_INSPECTION, SMOKE_DETECTOR, items_of

from haushalt.household import Gone, Household, Invalid
from haushalt.store import Unreadable


def stored(home, item) -> dict:
    entry = home.entry(item["ref"]["entry"])
    assert entry is not None
    return entry


def test_a_maintenance_job_is_on_the_wall_after_a_restart(data_file, clock):
    Household(data_file, clock).add(SMOKE_DETECTOR)

    wall = Household(data_file, clock).wall()

    [item] = items_of(wall)
    assert item["kind"] == "maintenance"
    assert item["title"] == "Rauchmelder prüfen"
    assert item["note"] == "Flur und Schlafzimmer"
    assert item["due"] == "2027-01-12"
    entry = stored(Household(data_file, clock), item)
    assert entry["every"] == [6, "months"]
    assert entry["mode"] == "after_completion"
    assert entry["lead_days"] == 7


def test_an_inspection_date_carries_its_own_kind(data_file, clock):
    Household(data_file, clock).add(CAR_INSPECTION)

    [item] = items_of(Household(data_file, clock).wall())

    assert item["kind"] == "inspection"
    assert item["kind_text"] == "Prüftermin"
    assert item["title"] == "TÜV"
    assert item["due"] == "2027-03-31"
    assert item["due_text"] == "31.03.2027"
    assert stored(Household(data_file, clock), item)["lead_days"] == 28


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
    assert items_of(wall) == []
    with pytest.raises(Unreadable):  # not None: it is not known to be gone
        home.entry("e_1")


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
    [item] = items_of(home.add(SMOKE_DETECTOR | changes))
    return item


def test_a_tick_counts_a_repeat_from_the_completion_date(data_file, clock):
    home = Household(data_file, clock)
    item = add(home)
    clock.day = date(2027, 1, 20)

    [after] = items_of(home.tick(item["ref"]))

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

    [after] = items_of(home.tick(item["ref"]))

    assert after["due"] == expected


def test_a_fixed_rhythm_on_the_31st_stays_at_the_end_of_the_month(data_file, clock):
    home = Household(data_file, clock)
    item = add(home, mode="fixed", first_due="2027-01-31", every=[1, "months"])

    seen = []
    for _ in range(3):
        [item] = items_of(home.tick(item["ref"]))
        seen.append(item["due"])

    assert seen == ["2027-02-28", "2027-03-31", "2027-04-30"]


def test_ticking_the_same_occurrence_twice_counts_once(data_file, clock):
    home = Household(data_file, clock)
    item = add(home, mode="fixed")

    home.tick(item["ref"])
    [after] = items_of(home.tick(item["ref"]))

    assert after["due"] == "2027-07-12"


def test_of_completions_only_the_last_date_is_kept(data_file, clock):
    home = Household(data_file, clock)
    item = add(home)
    clock.day = date(2027, 1, 13)
    [item] = items_of(home.tick(item["ref"]))
    clock.day = date(2027, 7, 15)

    home.tick(item["ref"])

    assert stored(home, item)["last_done"] == "2027-07-15"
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
    [item] = items_of(home.tick(item["ref"]))
    before = data_file.read_bytes()

    with pytest.raises(Invalid) as refused:
        home.tick(item["ref"])

    assert "31.12.9999" in refused.value.message
    assert data_file.read_bytes() == before


def test_a_repeat_reaching_too_far_names_the_limit(data_file, clock):
    with pytest.raises(Invalid) as refused:
        Household(data_file, clock).add(SMOKE_DETECTOR | {"first_due": "9999-12-31"})

    assert "31.12.9999" in refused.value.message


@pytest.mark.parametrize(
    "field",
    [
        {"every": 6},
        {"every": [0, "months"]},
        {"every": [1, "fortnights"]},
        {"every": ["1", "months"]},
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


def test_a_change_stores_the_new_values(data_file, clock):
    home = Household(data_file, clock)
    item = add(home)

    wall = home.change(
        item["ref"]["entry"], CAR_INSPECTION | {"note": "Werkstatt", "lead_days": 5}
    )

    [after] = items_of(wall)
    assert (after["title"], after["due"]) == ("TÜV", "2027-03-31")
    entry = stored(home, item)
    assert entry["kind"] == "inspection"
    assert entry["note"] == "Werkstatt"
    assert entry["every"] == [2, "years"]
    assert entry["mode"] == "fixed"
    assert entry["lead_days"] == 5
    assert entry["anchor"] == "2027-03-31"


def test_a_change_of_the_name_keeps_the_rhythm_and_the_last_completion(
    data_file, clock
):
    home = Household(data_file, clock)
    first = {"mode": "fixed", "first_due": "2027-01-30", "every": [1, "months"]}
    item = add(home, **first)
    [item] = items_of(home.tick(item["ref"]))  # 28.02., a month end

    [item] = items_of(
        home.change(
            item["ref"]["entry"],
            SMOKE_DETECTOR | first | {"title": "neu", "first_due": item["due"]},
        )
    )

    assert stored(home, item)["last_done"] == "2026-12-24"
    [after] = items_of(home.tick(item["ref"]))
    assert after["due"] == "2027-03-30"


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        ({"first_due": "2027-08-05"}, "2027-09-05"),
        # counted from the date in the form, a month end, not from the old anchor
        ({"first_due": "2027-02-28", "every": [2, "months"]}, "2027-04-30"),
    ],
)
def test_a_changed_schedule_counts_from_the_date_in_the_form(
    data_file, clock, changed, expected
):
    home = Household(data_file, clock)
    first = {"mode": "fixed", "first_due": "2027-01-30", "every": [1, "months"]}
    item = add(home, **first)
    home.tick(item["ref"])  # due 2027-02-28, anchor 2027-01-30

    [item] = items_of(
        home.change(item["ref"]["entry"], SMOKE_DETECTOR | first | changed)
    )
    [after] = items_of(home.tick(item["ref"]))

    assert after["due"] == expected


def test_a_change_to_a_fixed_rhythm_counts_from_the_current_date(data_file, clock):
    home = Household(data_file, clock)
    item = add(home)
    clock.day = date(2027, 1, 20)
    [item] = items_of(home.tick(item["ref"]))  # due 2027-07-20

    [item] = items_of(
        home.change(
            item["ref"]["entry"],
            SMOKE_DETECTOR | {"mode": "fixed", "first_due": item["due"]},
        )
    )
    [after] = items_of(home.tick(item["ref"]))

    assert after["due"] == "2028-01-20"


def test_a_form_opened_before_a_tick_does_not_take_the_tick_back(data_file, clock):
    home = Household(data_file, clock)
    item = add(home)
    home.tick(item["ref"])  # due 2027-06-24

    wall = home.change(
        item["ref"]["entry"],
        SMOKE_DETECTOR | {"title": "neu", "seen_due": "2027-01-12"},
    )

    assert [(after["title"], after["due"]) for after in items_of(wall)] == [
        ("neu", "2027-06-24")
    ]


@pytest.mark.parametrize("change", [{"title": " "}, {"first_due": "0027-01-03"}])
def test_an_invalid_change_is_refused_and_nothing_is_saved(data_file, clock, change):
    home = Household(data_file, clock)
    item = add(home)
    before = data_file.read_bytes()

    with pytest.raises(Invalid):
        home.change(item["ref"]["entry"], SMOKE_DETECTOR | change)

    assert data_file.read_bytes() == before


def test_a_change_of_an_entry_that_is_gone_is_said(data_file, clock):
    home = Household(data_file, clock)

    with pytest.raises(Gone):
        home.change("e_none", SMOKE_DETECTOR)

    assert not data_file.exists()


def test_a_deleted_entry_is_gone_from_the_wall(data_file, clock):
    home = Household(data_file, clock)
    home.add(CAR_INSPECTION)
    [doomed] = [
        item
        for item in items_of(home.add(SMOKE_DETECTOR))
        if item["kind"] != "inspection"
    ]

    wall = home.delete(doomed["ref"]["entry"])

    assert [item["title"] for item in items_of(wall)] == ["TÜV"]
    assert [item["title"] for item in items_of(home.wall())] == ["TÜV"]
    assert home.entry(doomed["ref"]["entry"]) is None


def test_deleting_what_is_gone_changes_nothing(data_file, clock):
    home = Household(data_file, clock)
    add(home)
    before = data_file.read_bytes()

    home.delete("e_none")

    assert data_file.read_bytes() == before


HALF_YEARLY = SMOKE_DETECTOR | {"first_due": "2027-06-24"}


def test_a_next_date_equal_to_the_ticked_one_still_counts_once(data_file, clock):
    home = Household(data_file, clock)
    [item] = items_of(home.add(HALF_YEARLY))
    home.tick(item["ref"])  # six months from today is the same date again
    clock.day = date(2026, 12, 28)

    [after] = items_of(home.tick(item["ref"]))

    assert after["due"] == "2027-06-24"
    assert stored(home, after)["last_done"] == "2026-12-24"


def test_the_occurrence_that_takes_the_same_date_can_be_ticked(data_file, clock):
    home = Household(data_file, clock)
    [item] = items_of(home.add(HALF_YEARLY))
    [again] = items_of(home.tick(item["ref"]))
    clock.day = date(2026, 12, 28)

    [after] = items_of(home.tick(again["ref"]))

    assert after["due"] == "2027-06-28"


def test_an_old_ref_does_not_count_when_its_date_comes_back(data_file, clock):
    home = Household(data_file, clock)
    [item] = items_of(home.add(HALF_YEARLY))
    clock.day = date(2026, 8, 1)
    [early] = items_of(home.tick(item["ref"]))  # due 2027-02-01
    clock.day = date(2026, 12, 24)
    home.tick(early["ref"])  # due 2027-06-24, the first date again
    clock.day = date(2026, 12, 28)

    [after] = items_of(home.tick(item["ref"]))

    assert after["due"] == "2027-06-24"
    assert stored(home, after)["last_done"] == "2026-12-24"


def test_an_old_ref_does_not_count_after_its_date_is_typed_again(data_file, clock):
    home = Household(data_file, clock)
    [item] = items_of(home.add(SMOKE_DETECTOR))
    home.tick(item["ref"])  # due 2027-06-24
    home.change(item["ref"]["entry"], SMOKE_DETECTOR)  # back to 2027-01-12

    [after] = items_of(home.tick(item["ref"]))

    assert after["due"] == "2027-01-12"


def test_an_occurrence_is_named_by_its_date_where_that_date_is_new(data_file, clock):
    home = Household(data_file, clock)
    [item] = items_of(home.add(CAR_INSPECTION))

    [after] = items_of(home.tick(item["ref"]))

    assert after["ref"]["key"] == after["due"]


@pytest.mark.parametrize("field", [{"round": "1"}, {"ticked_to": "morgen"}])
def test_an_unreadable_count_of_occurrences_is_never_overwritten(
    data_file, clock, field
):
    home = Household(data_file, clock)
    [item] = items_of(home.add(SMOKE_DETECTOR))
    data = json.loads(data_file.read_text())
    data["entries"][item["ref"]["entry"]] |= field
    data_file.write_text(json.dumps(data))
    before = data_file.read_bytes()

    with pytest.raises(Unreadable):
        home.tick(item["ref"])

    assert data_file.read_bytes() == before


def test_a_change_that_keeps_the_date_keeps_the_occurrence(data_file, clock):
    home = Household(data_file, clock)
    [item] = items_of(home.add(HALF_YEARLY))
    [again] = items_of(home.tick(item["ref"]))  # the date stays 2027-06-24

    [after] = items_of(home.change(item["ref"]["entry"], HALF_YEARLY | {"note": "neu"}))

    assert after["ref"] == again["ref"]


def test_a_date_typed_over_the_one_the_form_showed_is_stored(data_file, clock):
    home = Household(data_file, clock)
    [item] = items_of(home.add(SMOKE_DETECTOR))

    typed = {"first_due": "2027-03-01", "seen_due": "2027-01-12"}
    [after] = items_of(home.change(item["ref"]["entry"], SMOKE_DETECTOR | typed))

    assert after["due"] == "2027-03-01"


def jobs(home, *dated: tuple[str, str]) -> dict:
    """Add one job per (name, date) and return the wall."""
    wall = home.wall()
    for title, first_due in dated:
        wall = home.add(SMOKE_DETECTOR | {"title": title, "first_due": first_due})
    return wall


def test_the_tiles_are_the_next_four_dates(data_file, clock):
    wall = jobs(
        Household(data_file, clock),
        ("fünf", "2027-06-01"),
        ("fern", "2030-01-01"),
        ("drei", "2027-01-05"),
        ("alt", "2026-10-01"),
        ("zwei", "2026-12-25"),
    )

    tiles = [item["title"] for item in wall.get("tiles", [])]

    assert tiles == ["alt", "zwei", "drei", "fünf"]


@pytest.mark.parametrize(
    ("first_due", "words"),
    [
        ("2026-12-24", "heute"),
        ("2026-12-25", "morgen"),
        ("2026-12-26", "in 2 Tagen"),
        ("2026-12-23", "gestern"),
        ("2026-12-22", "vor 2 Tagen"),
    ],
)
def test_the_countdown_is_said_in_words(data_file, clock, first_due, words):
    [item] = items_of(jobs(Household(data_file, clock), ("Filter", first_due)))

    assert item.get("countdown") == words


def test_a_month_counts_its_dates_and_is_busy_from_three(data_file, clock):
    wall = jobs(
        Household(data_file, clock),
        ("alt", "2026-10-01"),
        ("a", "2027-01-05"),
        ("b", "2027-01-06"),
        ("c", "2027-02-01"),
        ("d", "2027-02-02"),
        ("e", "2027-02-03"),
    )

    counted = [(m.get("count"), m.get("busy")) for m in wall["months"][:4]]

    # "alt" is drawn in December, but its date is not one of December
    assert counted == [(0, False), (2, False), (3, True), (0, False)]


def test_each_date_is_given_its_day_column_and_name(data_file, clock):
    wall = jobs(
        Household(data_file, clock),
        ("alt", "2026-10-17"),
        ("bald", "2026-12-31"),
        ("später", "2027-03-09"),
    )

    placed = [
        (item["column"], item["day"], item["title"], item.get("earlier"))
        for month in wall["months"]
        for item in month["items"]
    ]

    assert wall.get("today") == 24
    # what is older than the first row stands at its start, with its date
    assert placed == [
        (1, 17, "alt", "(17.10.2026)"),
        (31, 31, "bald", ""),
        (9, 9, "später", ""),
    ]
