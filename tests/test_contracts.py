"""Contracts as the page sees them: `Household` with a fixed clock."""

import json
from datetime import date

import pytest
from drafts import ELECTRICITY, SMOKE_DETECTOR, items_of

from haushalt.household import Gone, Household, Invalid
from haushalt.store import Unreadable

MISSED = "Frist verpasst"


@pytest.fixture
def home(data_file, clock):
    """A household on 2026-12-24."""
    return Household(data_file, clock)


def shown(wall) -> list:
    """Each occurrence on the wall as its deadline and its label."""
    return [(item["due"], item["label"]) for item in items_of(wall)]


def stored(data_file, entry_id: str) -> dict:
    return json.loads(data_file.read_text())["entries"][entry_id]


def undated(wall) -> list:
    """What the wall holds without an open date."""
    return wall.get("undated", [])


def the(wall, due: str) -> dict:
    [item] = [item for item in items_of(wall) if item["due"] == due]
    return item


def test_a_contract_shows_its_deadline_on_the_wall(home, data_file, clock):
    home.add(ELECTRICITY)

    [item] = items_of(Household(data_file, clock).wall())

    assert (item["kind"], item["kind_text"]) == ("cancellation", "Kündigungsfrist")
    assert (item["due"], item["due_text"]) == ("2027-09-30", "30.09.2027")
    assert (item["title"], item["note"]) == ("Strom", "Kundennr. im Ordner")
    assert item["label"] is None
    assert item["ref"]["key"] == "2027-12-31"
    assert item["can"] == ["tick", "change", "cancel", "delete"]
    entry = home.entry(item["ref"]["entry"])
    assert entry["lead_days"] == 42
    assert entry["decided_end"] is None
    assert entry["ended"] is None
    assert entry["missed_ends"] == []


def test_the_deadline_is_shown_before_saving(home, data_file):
    preview = home.preview(ELECTRICITY | {"title": ""})

    assert preview["text"] == "Kündigen bis 30.09.2027."
    assert not data_file.exists()


def test_the_preview_names_a_missed_deadline_and_the_next(home):
    preview = home.preview(ELECTRICITY | {"contract_end": "2026-12-31"})

    assert preview["text"] == ("Frist verpasst: 30.09.2026. Nächste Frist: 30.09.2027.")


def test_a_passed_deadline_is_missed_and_the_next_one_is_held(home):
    wall = home.add(ELECTRICITY | {"contract_end": "2026-12-31"})

    assert shown(wall) == [("2026-09-30", MISSED), ("2027-09-30", None)]
    assert the(wall, "2026-09-30")["tone"] == "overdue"


def test_a_missed_deadline_stays_until_it_is_ticked(home, data_file, clock):
    home.add(ELECTRICITY)
    clock.day = date(2029, 10, 1)

    wall = Household(data_file, clock).wall()

    assert shown(wall) == [
        ("2027-09-30", MISSED),
        ("2028-09-30", MISSED),
        ("2029-09-30", MISSED),
        ("2030-09-30", None),
    ]


@pytest.mark.parametrize("ticked", ["2027-09-30", "2028-09-30", "2029-09-30"])
def test_ticking_one_term_never_ticks_another(home, clock, ticked):
    home.add(ELECTRICITY)
    clock.day = date(2028, 10, 1)
    before = [("2027-09-30", MISSED), ("2028-09-30", MISSED), ("2029-09-30", None)]
    assert shown(home.wall()) == before

    after = shown(home.tick(the(home.wall(), ticked)["ref"]))

    # a ticked upcoming term makes room for the one after it
    following = [("2030-09-30", None)] if ticked == "2029-09-30" else []
    assert after == [pair for pair in before if pair[0] != ticked] + following
    clock.day = date(2028, 10, 2)
    assert shown(home.wall()) == after


def test_a_tick_before_the_deadline_decides_that_term(home, clock):
    wall = home.add(ELECTRICITY)

    after = home.tick(the(wall, "2027-09-30")["ref"])

    assert shown(after) == [("2028-09-30", None)]
    clock.day = date(2027, 10, 1)
    assert shown(home.wall()) == [("2028-09-30", None)]


def test_ticking_a_term_twice_counts_once(home, clock):
    home.add(ELECTRICITY)
    clock.day = date(2027, 10, 1)
    missed = the(home.wall(), "2027-09-30")["ref"]
    upcoming = the(home.wall(), "2028-09-30")["ref"]

    home.tick(missed)
    home.tick(missed)
    home.tick(upcoming)
    after = home.tick(upcoming)

    assert shown(after) == [("2029-09-30", None)]


def test_a_contract_without_renewal_has_one_deadline_only(home, clock):
    home.add(ELECTRICITY | {"renewal": None})
    clock.day = date(2030, 1, 1)
    wall = home.wall()
    assert shown(wall) == [("2027-09-30", MISSED)]

    assert shown(home.tick(items_of(wall)[0]["ref"])) == []


def test_gekuendigt_ends_the_entry(home, data_file, clock):
    wall = home.add(ELECTRICITY | {"contract_end": "2026-12-31"})
    ref = items_of(wall)[0]["ref"]

    after = home.cancel(ref["entry"])

    assert items_of(after) == []
    assert undated(after) == []
    assert items_of(Household(data_file, clock).wall()) == []
    assert stored(data_file, ref["entry"])["ended"] == "2026-12-24"
    before = data_file.read_bytes()
    home.tick(ref)
    home.cancel(ref["entry"])
    with pytest.raises(Gone):
        home.change(ref["entry"], ELECTRICITY)
    assert data_file.read_bytes() == before


def test_only_a_contract_that_is_there_can_be_cancelled(home, data_file):
    [job] = items_of(home.add(SMOKE_DETECTOR))
    before = data_file.read_bytes()

    with pytest.raises(Invalid):
        home.cancel(job["ref"]["entry"])
    with pytest.raises(Gone):
        home.cancel("e_none")

    assert data_file.read_bytes() == before


def test_a_new_name_keeps_what_was_missed_and_decided(home, clock):
    home.add(ELECTRICITY)
    clock.day = date(2027, 10, 1)
    home.tick(the(home.wall(), "2028-09-30")["ref"])
    clock.day = date(2029, 10, 1)
    entry = items_of(home.wall())[0]["ref"]["entry"]
    before = shown(home.wall())

    wall = home.change(entry, ELECTRICITY | {"title": "Gas"})

    assert shown(wall) == before
    assert before == [
        ("2027-09-30", MISSED),
        ("2029-09-30", MISSED),
        ("2030-09-30", None),
    ]


def test_a_new_notice_keeps_the_decided_term(home):
    [item] = items_of(home.add(ELECTRICITY))
    home.tick(item["ref"])

    wall = home.change(item["ref"]["entry"], ELECTRICITY | {"notice": [1, "months"]})

    assert shown(wall) == [("2028-11-30", None)]


def test_a_missed_deadline_outlives_a_new_contract_end(home, clock):
    [item] = items_of(home.add(ELECTRICITY))
    clock.day = date(2027, 10, 1)

    wall = home.change(
        item["ref"]["entry"], ELECTRICITY | {"contract_end": "2028-06-30"}
    )

    assert shown(wall) == [("2027-09-30", MISSED), ("2028-03-31", None)]


def test_a_longer_notice_can_make_the_running_term_missed(home):
    draft = ELECTRICITY | {"contract_end": "2027-01-31", "notice": [1, "weeks"]}
    [item] = items_of(home.add(draft))

    wall = home.change(
        item["ref"]["entry"],
        ELECTRICITY | {"contract_end": "2027-01-31", "notice": [2, "months"]},
    )

    assert shown(wall) == [("2026-11-30", MISSED), ("2027-11-30", None)]


def test_a_missed_term_whose_deadline_lies_ahead_again_is_not_missed(home, clock):
    [item] = items_of(home.add(ELECTRICITY))
    clock.day = date(2027, 10, 1)

    wall = home.change(item["ref"]["entry"], ELECTRICITY | {"notice": [1, "months"]})

    assert shown(wall) == [("2027-11-30", None)]


def test_a_shorter_notice_does_not_lose_a_missed_term_behind_a_decided_one(home, clock):
    [item] = items_of(home.add(ELECTRICITY))
    clock.day = date(2027, 10, 1)
    home.tick(the(home.wall(), "2028-09-30")["ref"])

    wall = home.change(item["ref"]["entry"], ELECTRICITY | {"notice": [1, "months"]})

    assert shown(wall) == [("2027-11-30", None), ("2029-11-30", None)]


def test_a_new_contract_end_reopens_under_a_new_name_of_the_occurrence(home):
    [item] = items_of(home.add(ELECTRICITY))
    entry = item["ref"]["entry"]
    home.tick(item["ref"])
    home.change(entry, ELECTRICITY | {"contract_end": "2027-06-30"})
    [again] = items_of(home.change(entry, ELECTRICITY))

    assert again["due"] == "2027-09-30"
    assert again["ref"]["key"] != item["ref"]["key"]
    # the ref from before does not tick what came back
    assert shown(home.tick(item["ref"])) == [("2027-09-30", None)]
    assert shown(home.tick(again["ref"])) == [("2028-09-30", None)]


def test_a_contract_is_not_turned_into_a_job_nor_a_job_into_one(home, data_file):
    home.add(SMOKE_DETECTOR)
    wall = home.add(ELECTRICITY)
    ids = {item["kind"]: item["ref"]["entry"] for item in items_of(wall)}
    before = data_file.read_bytes()

    for kind, draft in [("cancellation", SMOKE_DETECTOR), ("maintenance", ELECTRICITY)]:
        with pytest.raises(Invalid) as refused:
            home.change(ids[kind], draft)
        assert refused.value.field == "kind"

    assert data_file.read_bytes() == before


def test_the_preview_of_a_change_knows_what_is_decided(home, data_file):
    [item] = items_of(home.add(ELECTRICITY))
    home.tick(item["ref"])
    before = data_file.read_bytes()

    preview = home.preview(ELECTRICITY | {"id": item["ref"]["entry"]})

    assert preview["text"] == "Kündigen bis 30.09.2028."
    assert data_file.read_bytes() == before


@pytest.mark.parametrize(
    ("changed", "field", "named"),
    [
        ({"contract_end": ""}, "contract_end", "Datum"),
        ({"contract_end": "0027-01-03"}, "contract_end", "1900"),
        ({"notice": [None, "months"]}, "notice", "0 bis 1000"),
        ({"notice": [-1, "months"]}, "notice", "0 bis 1000"),
        ({"notice": [1001, "days"]}, "notice", "0 bis 1000"),
        ({"notice": [3, "fortnights"]}, "notice", "0 bis 1000"),
        ({"renewal": [0, "months"]}, "renewal", "1 bis 1000"),
        ({"renewal": [1001, "months"]}, "renewal", "1 bis 1000"),
        ({"renewal": 12}, "renewal", "1 bis 1000"),
        ({"contract_end": "9999-12-31"}, "renewal", "31.12.9999"),
    ],
)
def test_an_invalid_contract_is_refused_and_nothing_is_saved(
    home, data_file, changed, field, named
):
    with pytest.raises(Invalid) as refused:
        home.add(ELECTRICITY | changed)

    assert refused.value.field == field
    assert named in refused.value.message
    assert not data_file.exists()


@pytest.mark.parametrize("missing", ["contract_end", "notice", "renewal"])
def test_a_contract_with_a_part_left_out_is_refused(home, data_file, missing):
    draft = {key: value for key, value in ELECTRICITY.items() if key != missing}

    with pytest.raises(Invalid) as refused:
        home.add(draft)

    assert refused.value.field == missing
    assert not data_file.exists()


@pytest.mark.parametrize(
    "field",
    [
        {"contract_end": "soon"},
        {"notice": [3, "fortnights"]},
        {"notice": [100000, "years"]},
        {"renewal": [0, "months"]},
        {"watch_from": None},
        {"decided_end": 3},
        {"ended": "yes"},
        {"missed_ends": "2027-12-31"},
        {"missed_ends": ""},
        {"missed_ends": ["soon"]},
        {"missed_deadlines": []},
        {"missed_deadlines": {"2027-12-31": "soon"}},
        {"round": -1},
    ],
)
def test_a_contract_that_cannot_be_read_is_never_overwritten(home, data_file, field):
    [item] = items_of(home.add(ELECTRICITY))
    data = json.loads(data_file.read_text())
    data["entries"][item["ref"]["entry"]] |= field
    data_file.write_text(json.dumps(data))
    before = data_file.read_bytes()

    with pytest.raises(Unreadable):
        home.tick(item["ref"])

    assert data_file.read_bytes() == before


@pytest.mark.parametrize(
    ("typed", "corrected"),
    [
        (
            {"contract_end": "2027-01-31", "renewal": [1, "months"]}
            | {"notice": [12, "months"]},
            [1, "months"],
        ),
        ({"contract_end": "2027-12-31", "notice": [30, "months"]}, [3, "months"]),
    ],
)
def test_correcting_a_mistyped_notice_leaves_one_row(home, data_file, typed, corrected):
    wall = home.add(ELECTRICITY | typed)
    assert len(items_of(wall)) > 1
    entry = items_of(wall)[0]["ref"]["entry"]

    wall = home.change(entry, ELECTRICITY | typed | {"notice": corrected})

    [row] = shown(wall)
    assert row[1] is None
    assert stored(data_file, entry)["missed_ends"] == []


NEW_END = ELECTRICITY | {"contract_end": "2028-06-30", "notice": [1, "weeks"]}
FROZEN = ("2027-09-30", MISSED)


def missed_then_changed(home, clock, draft) -> tuple[str, dict]:
    """A missed deadline of 2027-09-30, then a change to `draft`."""
    [item] = items_of(home.add(ELECTRICITY))
    clock.day = date(2027, 10, 1)
    entry = item["ref"]["entry"]
    return entry, home.change(entry, draft)


@pytest.mark.parametrize(
    ("renewal", "upcoming"),
    [([1, "years"], "2028-06-23"), (None, "2028-06-23")],
)
def test_a_missed_term_outlives_a_new_end_as_it_was_missed(
    home, clock, renewal, upcoming
):
    _, wall = missed_then_changed(home, clock, NEW_END | {"renewal": renewal})

    assert shown(wall) == [FROZEN, (upcoming, None)]
    clock.day = date(2027, 12, 31)
    assert shown(home.wall()) == [FROZEN, (upcoming, None)]


def test_a_later_change_keeps_the_deadline_it_was_missed_with(home, clock):
    entry, _ = missed_then_changed(home, clock, NEW_END)

    wall = home.change(entry, NEW_END | {"notice": [2, "weeks"]})

    assert shown(wall) == [FROZEN, ("2028-06-16", None)]


def test_a_term_that_is_one_again_is_counted_anew(home, clock):
    entry, _ = missed_then_changed(home, clock, NEW_END)

    wall = home.change(entry, ELECTRICITY | {"notice": [1, "weeks"]})

    assert shown(wall) == [("2027-12-24", None)]


@pytest.mark.parametrize("renewal", [None, [1, "months"]])
def test_ticking_a_frozen_row_removes_it_and_decides_no_other(
    home, data_file, clock, renewal
):
    # the new terms end before the one that was missed
    draft = ELECTRICITY | {"contract_end": "2027-10-15", "notice": [1, "weeks"]}
    entry, wall = missed_then_changed(home, clock, draft | {"renewal": renewal})
    assert shown(wall) == [FROZEN, ("2027-10-08", None)]

    wall = home.tick(the(wall, "2027-09-30")["ref"])

    assert shown(wall) == [("2027-10-08", None)]
    assert stored(data_file, entry)["missed_ends"] == []
    assert stored(data_file, entry)["missed_deadlines"] == {}


def test_the_older_missed_term_ticked_last_reopens_no_later_one(home, clock):
    home.add(ELECTRICITY)
    clock.day = date(2027, 10, 1)
    home.tick(the(home.wall(), "2028-09-30")["ref"])

    after = home.tick(the(home.wall(), "2027-09-30")["ref"])

    assert shown(after) == [("2029-09-30", None)]


@pytest.mark.parametrize(
    ("before", "rewritten"),
    [
        ([12, "months"], [1, "years"]),
        ([1, "years"], [12, "months"]),
        ([53, "weeks"], [371, "days"]),
        ([371, "days"], [53, "weeks"]),
    ],
)
def test_the_same_renewal_in_another_unit_reopens_nothing(home, before, rewritten):
    [item] = items_of(home.add(ELECTRICITY | {"renewal": before}))
    decided = home.tick(item["ref"])

    wall = home.change(item["ref"]["entry"], ELECTRICITY | {"renewal": rewritten})

    assert shown(wall) == shown(decided)


@pytest.mark.parametrize("today", [date(2026, 12, 24), date(2027, 10, 1)])
def test_a_contract_ticked_to_its_end_stays_reachable(home, clock, today):
    home.add(ELECTRICITY | {"renewal": None})
    clock.day = today
    [item] = items_of(home.wall())

    wall = home.tick(item["ref"])

    assert items_of(wall) == []
    [left] = undated(wall)
    assert left["ref"]["entry"] == item["ref"]["entry"]
    assert (left["title"], left["kind_text"]) == ("Strom", "Kündigungsfrist")
    assert left["due_text"] == "Keine Frist offen"
    # said once: there is no date to count down to
    assert "countdown" not in left
    assert left["can"] == ["change", "cancel", "delete"]
    # "correct it with change": another end opens a deadline again
    wall = home.change(
        item["ref"]["entry"],
        ELECTRICITY | {"renewal": None, "contract_end": "2028-12-31"},
    )
    assert shown(wall) == [("2028-09-30", None)]
    assert undated(wall) == []


def test_a_cancelled_contract_is_gone_for_the_form_and_stays_cancelled(
    home, data_file, clock
):
    [item] = items_of(home.add(ELECTRICITY))
    entry = item["ref"]["entry"]
    home.cancel(entry)

    assert home.entry(entry) is None

    clock.day = date(2027, 1, 5)
    wall = home.cancel(entry)
    assert stored(data_file, entry)["ended"] == "2026-12-24"
    assert undated(wall) == []


def test_a_clock_set_back_shows_no_term_twice(home, clock):
    [item] = items_of(home.add(ELECTRICITY))
    clock.day = date(2027, 10, 1)
    home.change(item["ref"]["entry"], ELECTRICITY | {"title": "Stromvertrag"})

    clock.day = date(2027, 9, 29)

    assert shown(home.wall()) == [("2027-09-30", None)]
