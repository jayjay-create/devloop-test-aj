from datetime import date

import pytest

from haushalt.dates import next_in_rhythm, shift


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
