"""Calendar arithmetic on plain dates."""

import calendar
from collections.abc import Iterator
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


def term_ends(contract_end: date, renewal: list | None) -> Iterator[date]:
    """The end of each term of a contract, the first one first.

    Every end is counted from the contract end. Without a renewal there is one
    term; with one, the terms stop where the calendar does.
    """
    yield contract_end
    if renewal is None:
        return
    n, unit = renewal
    k = 1
    while True:
        try:
            end = shift(contract_end, k * n, unit)
        except OverflowError, ValueError:
            return
        yield end
        k += 1


def in_base_units(period: list) -> list:
    """A period in days or months, so that one said in two ways compares equal."""
    n, unit = period
    factor, base = {"weeks": (7, "days"), "years": (12, "months")}.get(unit, (1, unit))
    return [n * factor, base]


def deadline(term_end: date, notice: list) -> date:
    """The last day on which the term ending on `term_end` can be cancelled."""
    n, unit = notice
    return shift(term_end, -n, unit)


def _shift_months(day: date, months: int) -> date:
    years, month_index = divmod(day.month - 1 + months, 12)
    year, month = day.year + years, month_index + 1
    length = calendar.monthrange(year, month)[1]
    is_month_end = day.day == calendar.monthrange(day.year, day.month)[1]
    return date(year, month, length if is_month_end else min(day.day, length))
