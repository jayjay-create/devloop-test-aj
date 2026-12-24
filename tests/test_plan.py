from datetime import date, timedelta

import pytest

from haushalt.plan import open_terms, reminder_day, roll, watch_start

TODAY = date(2026, 12, 24)


def contract(**changes) -> dict:
    """A yearly contract, watched from TODAY: cancel by 30.09. for 31.12."""
    entry = {
        "kind": "cancellation",
        "contract_end": "2027-12-31",
        "notice": [3, "months"],
        "renewal": [12, "months"],
        "watch_from": TODAY.isoformat(),
        "decided_end": None,
        "ended": None,
        "missed_ends": [],
    }
    return entry | changes


@pytest.mark.parametrize(
    ("changes", "today", "expected"),
    [
        # the deadline lies ahead
        ({}, TODAY, TODAY),
        # the deadline of the running term has passed: it is watched
        ({"contract_end": "2026-12-31"}, TODAY, date(2026, 9, 30)),
        # terms that are over are not; the running one is
        ({"contract_end": "2020-12-31"}, TODAY, date(2026, 9, 30)),
        # the only term is watched also when it is over
        ({"contract_end": "2026-06-30", "renewal": None}, TODAY, date(2026, 3, 31)),
        # a notice longer than the renewal: every running term is watched
        (
            {"contract_end": "2027-01-31", "renewal": [1, "months"]},
            TODAY,
            date(2026, 10, 31),
        ),
    ],
)
def test_a_contract_is_watched_from_the_passed_deadline_of_a_running_term(
    changes, today, expected
):
    assert watch_start(contract(**changes), today) == expected


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        # the day of the deadline is not too late
        (date(2027, 9, 30), [(date(2027, 12, 31), False)]),
        (date(2027, 10, 1), [(date(2027, 12, 31), True), (date(2028, 12, 31), False)]),
        # every missed deadline stays
        (
            date(2029, 10, 1),
            [
                (date(2027, 12, 31), True),
                (date(2028, 12, 31), True),
                (date(2029, 12, 31), True),
                (date(2030, 12, 31), False),
            ],
        ),
    ],
)
def test_a_passed_deadline_stays_open_beside_the_next_one(today, expected):
    assert open_terms(contract(), today) == expected


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (TODAY, [(date(2027, 12, 31), False)]),
        (date(2027, 10, 1), [(date(2027, 12, 31), True)]),
    ],
)
def test_a_contract_without_renewal_has_one_deadline_only(today, expected):
    assert open_terms(contract(renewal=None), today) == expected


def test_a_decided_term_is_not_open_also_before_its_deadline():
    decided = contract(decided_end="2027-12-31")

    assert open_terms(decided, TODAY) == [(date(2028, 12, 31), False)]
    # nor is it missed once its deadline has passed
    assert open_terms(decided, date(2027, 10, 1)) == [(date(2028, 12, 31), False)]


def test_an_ended_contract_has_nothing_open():
    ended = contract(ended="2026-12-24", missed_ends=["2026-12-31"])

    assert open_terms(ended, TODAY) == []


def test_rolling_keeps_the_missed_terms_and_does_not_bring_back_a_removed_one():
    rolled = roll(contract(), date(2028, 10, 1))

    assert rolled["missed_ends"] == ["2027-12-31", "2028-12-31"]
    ticked = rolled | {"missed_ends": ["2028-12-31"]}
    assert roll(ticked, date(2028, 10, 2))["missed_ends"] == ["2028-12-31"]


def days_from(due: date, lead_days: int, first: date, count: int) -> list:
    """The next reminder day, asked on each of `count` days from `first` on."""
    asked = [first + timedelta(days=offset) for offset in range(count)]
    return sorted({reminder_day(due, lead_days, today) for today in asked})


def test_reminder_days_are_weekly_then_daily_from_a_week_before_without_end():
    due = date(2027, 3, 31)

    days = days_from(due, 28, date(2027, 2, 1), 62)

    weekly = [date(2027, 3, 3), date(2027, 3, 10), date(2027, 3, 17)]
    daily = [date(2027, 3, 24) + timedelta(days=offset) for offset in range(11)]
    assert days == weekly + daily


def test_weekly_reminders_stop_where_a_week_or_less_remains():
    due = date(2027, 3, 31)

    days = days_from(due, 16, date(2027, 3, 1), 23)

    assert days == [date(2027, 3, 15), date(2027, 3, 22), date(2027, 3, 24)]


def test_with_a_lead_under_a_week_reminding_is_daily_from_the_lead_on():
    due = date(2027, 3, 31)

    days = days_from(due, 3, date(2027, 3, 1), 33)

    assert days == [date(2027, 3, 28) + timedelta(days=offset) for offset in range(6)]


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2027, 1, 1), date(2027, 3, 3)),
        (date(2027, 3, 3), date(2027, 3, 3)),
        (date(2027, 3, 4), date(2027, 3, 10)),
        (date(2027, 6, 1), date(2027, 6, 1)),
    ],
)
def test_the_next_reminder_day_is_today_or_the_first_one_ahead(today, expected):
    assert reminder_day(date(2027, 3, 31), 28, today) == expected
