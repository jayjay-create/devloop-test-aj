from datetime import date
from itertools import islice

import pytest

from haushalt.dates import deadline, next_in_rhythm, shift, term_ends


@pytest.mark.parametrize(
    ("start", "n", "unit", "expected"),
    [
        (date(2027, 1, 12), 3, "days", date(2027, 1, 15)),
        (date(2027, 1, 12), 2, "weeks", date(2027, 1, 26)),
        (date(2027, 1, 12), 2, "months", date(2027, 3, 12)),
        (date(2027, 11, 12), 3, "months", date(2028, 2, 12)),
        (date(2027, 1, 12), 1, "years", date(2028, 1, 12)),
    ],
)
def test_a_date_is_shifted_by_the_unit(start, n, unit, expected):
    assert shift(start, n, unit) == expected


@pytest.mark.parametrize(
    ("start", "n", "unit", "expected"),
    [
        # clamps to the length of the month
        (date(2027, 1, 30), 1, "months", date(2027, 2, 28)),
        (date(2027, 8, 30), 6, "months", date(2028, 2, 29)),
        (date(2028, 2, 29), 1, "years", date(2029, 2, 28)),
        # a month end stays a month end
        (date(2027, 2, 28), 1, "months", date(2027, 3, 31)),
        (date(2027, 9, 30), -1, "months", date(2027, 8, 31)),
        (date(2027, 2, 28), 1, "years", date(2028, 2, 29)),
    ],
)
def test_months_and_years_clamp_and_keep_a_month_end(start, n, unit, expected):
    assert shift(start, n, unit) == expected


@pytest.mark.parametrize(
    ("anchor", "n", "unit", "after", "expected"),
    [
        (date(2027, 1, 12), 1, "weeks", date(2027, 1, 12), date(2027, 1, 19)),
        (date(2027, 1, 12), 1, "weeks", date(2027, 2, 3), date(2027, 2, 9)),
        # counted from the anchor: a short month does not pull later dates back
        (date(2027, 1, 30), 1, "months", date(2027, 2, 28), date(2027, 3, 30)),
        # a date on the 31st stays at the end of the month
        (date(2027, 1, 31), 1, "months", date(2027, 1, 31), date(2027, 2, 28)),
        (date(2027, 1, 31), 1, "months", date(2027, 2, 28), date(2027, 3, 31)),
        (date(2027, 1, 31), 1, "months", date(2027, 3, 31), date(2027, 4, 30)),
    ],
)
def test_a_fixed_rhythm_takes_the_first_date_after_a_day(
    anchor, n, unit, after, expected
):
    assert next_in_rhythm(anchor, n, unit, after) == expected


@pytest.mark.parametrize(
    ("contract_end", "renewal", "expected"),
    [
        (
            date(2027, 12, 31),
            [12, "months"],
            [date(2027, 12, 31), date(2028, 12, 31), date(2029, 12, 31)],
        ),
        # counted from the contract end: February does not pull later ends back
        (
            date(2027, 1, 30),
            [1, "months"],
            [date(2027, 1, 30), date(2027, 2, 28), date(2027, 3, 30)],
        ),
        # no renewal: one term only
        (date(2027, 12, 31), None, [date(2027, 12, 31)]),
        # the calendar ends, and so do the terms
        (date(9998, 6, 30), [1, "years"], [date(9998, 6, 30), date(9999, 6, 30)]),
    ],
)
def test_the_term_ends_of_a_contract(contract_end, renewal, expected):
    assert list(islice(term_ends(contract_end, renewal), 3)) == expected


@pytest.mark.parametrize(
    ("term_end", "notice", "expected"),
    [
        (date(2027, 12, 31), [3, "months"], date(2027, 9, 30)),
        (date(2027, 6, 30), [3, "months"], date(2027, 3, 31)),
        (date(2027, 12, 15), [2, "weeks"], date(2027, 12, 1)),
        (date(2027, 12, 15), [0, "days"], date(2027, 12, 15)),
    ],
)
def test_the_deadline_is_the_term_end_minus_the_notice(term_end, notice, expected):
    assert deadline(term_end, notice) == expected
