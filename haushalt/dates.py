"""Calendar arithmetic on plain dates."""

import calendar
from datetime import date, timedelta


def shift(day: date, n: int, unit: str) -> date:
    """Return `day` moved by `n` days, weeks, months or years.

    Months and years clamp to the length of the target month, and the last day
    of a month stays the last day of a month.
    """
    if unit == "days":
        return day + timedelta(days=n)
    if unit == "weeks":
        return day + timedelta(weeks=n)
    if unit == "months":
        return _shift_months(day, n)
    if unit == "years":
        return _shift_months(day, 12 * n)
    raise ValueError(f"unknown unit: {unit}")


def next_in_rhythm(anchor: date, n: int, unit: str, after: date) -> date:
    """Return the first `anchor + k*n units` (k >= 1) that lies after `after`.

    Every date is counted from the anchor, so a short month moves one date and
    none of the later ones.
    """
    k = 1
    while (day := shift(anchor, k * n, unit)) <= after:
        k += 1
    return day


def _shift_months(day: date, months: int) -> date:
    years, month_index = divmod(day.month - 1 + months, 12)
    year, month = day.year + years, month_index + 1
    length = calendar.monthrange(year, month)[1]
    is_month_end = day.day == calendar.monthrange(day.year, day.month)[1]
    return date(year, month, length if is_month_end else min(day.day, length))
