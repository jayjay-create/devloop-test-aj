"""What the wall shows for the entries on a given day. No I/O."""

from collections.abc import Iterator
from datetime import date

from haushalt.dates import deadline, shift, term_ends

CONTRACT = "cancellation"
DEFAULT_LEAD_DAYS = {"maintenance": 7, "inspection": 28, CONTRACT: 42}
KIND_TEXTS = {
    "maintenance": "Wartung",
    "inspection": "Prüftermin",
    CONTRACT: "Kündigungsfrist",
}
MISSED = "Frist verpasst"
UNITS = ("days", "weeks", "months", "years")
MODES = ("after_completion", "fixed")
SOON_DAYS = 14
TILES = 4
BUSY_FROM = 3
MONTH_NAMES = (
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
)


def date_text(day: date) -> str:
    return day.strftime("%d.%m.%Y")


def tone(due: date, today: date) -> str:
    if due < today:
        return "overdue"
    return "soon" if (due - today).days <= SOON_DAYS else "later"


def countdown(due: date, today: date) -> str:
    """How far off a date is, in words."""
    days = (due - today).days
    if days == 0:
        return "heute"
    if abs(days) == 1:
        return "morgen" if days > 0 else "gestern"
    return f"in {days} Tagen" if days > 0 else f"vor {-days} Tagen"


def occurrence_key(entry: dict) -> str:
    """Name the open occurrence: its date, numbered where the date was used before."""
    return _numbered(entry, entry["due"])


def term_key(entry: dict, end: date) -> str:
    """Name a term of a contract: its end, numbered like any occurrence."""
    return _numbered(entry, end.isoformat())


def _numbered(entry: dict, day: str) -> str:
    number = entry.get("round", 0)
    return f"{day}~{number}" if number else day


def _terms(entry: dict) -> Iterator[tuple[date, date]]:
    """Each term of a contract as its end and its deadline, the first one first."""
    contract_end = date.fromisoformat(entry["contract_end"])
    for end in term_ends(contract_end, entry["renewal"]):
        yield end, deadline(end, entry["notice"])


def watch_start(entry: dict, today: date) -> date:
    """The day from which the deadlines of a new or changed contract count.

    A passed deadline counts where its term still runs, and that of a contract
    without renewal in any case; terms that are over do not.
    """
    for end, last_day in _terms(entry):
        if last_day >= today:
            break
        if entry["renewal"] is None or end >= today:
            return last_day
    return today


def roll(entry: dict, today: date) -> dict:
    """Put every deadline that has passed unticked into `missed_ends`."""
    watch_from = date.fromisoformat(entry["watch_from"])
    decided = entry["decided_end"] or ""
    missed = set(entry["missed_ends"])
    for end, last_day in _terms(entry):
        if last_day >= today:
            break
        if last_day >= watch_from and end.isoformat() > decided:
            missed.add(end.isoformat())
    return {
        **entry,
        "missed_ends": sorted(missed),
        "watch_from": max(watch_from, today).isoformat(),
    }


def last_day_of(entry: dict, end: date) -> date:
    """The deadline of a listed term: the one kept for it, else by the notice."""
    kept = entry.get("missed_deadlines", {}).get(end.isoformat())
    if kept is not None:
        return date.fromisoformat(kept)
    return deadline(end, entry["notice"])


def open_terms(entry: dict, today: date) -> list[tuple[date, bool]]:
    """The terms of a contract still to be decided, each with "was it missed".

    Every one in `missed_ends` and the first upcoming one that is not decided,
    the earliest first.
    """
    if entry["ended"] is not None:
        return []
    listed = roll(entry, today)["missed_ends"]
    opens = []
    for text in listed:
        end = date.fromisoformat(text)
        opens.append((end, last_day_of(entry, end) < today))
    decided = entry["decided_end"] or ""
    for end, last_day in _terms(entry):
        text = end.isoformat()
        if last_day >= today and text > decided:
            if text not in listed:
                opens.append((end, False))
            break
    return sorted(opens)


def _is_term(entry: dict, end: date) -> bool:
    for term, _ in _terms(entry):
        if term >= end:
            return term == end
    return False


def carried_over(old: dict, new: dict, today: date) -> tuple[list[str], dict[str, str]]:
    """The `missed_ends` and `missed_deadlines` of a changed contract.

    `old` is the rolled contract before the change. A listed end that is still
    a term counts by the new notice: it stays listed where that deadline has
    passed, or where it lies behind a decided term and nothing else would hold
    it. One that is no term any more keeps the deadline it was missed with.
    """
    decided = new["decided_end"] or ""
    listed: list[str] = []
    frozen: dict[str, str] = {}
    for text in old["missed_ends"]:
        end = date.fromisoformat(text)
        if _is_term(new, end):
            if deadline(end, new["notice"]) < today or text <= decided:
                listed.append(text)
            continue
        missed_with = old.get("missed_deadlines", {}).get(text)
        if missed_with is None:
            missed_with = deadline(end, old["notice"]).isoformat()
        if missed_with < today.isoformat():
            listed.append(text)
            frozen[text] = missed_with
    return listed, frozen


def occurrences(entry: dict, today: date) -> Iterator[tuple[str, date, bool]]:
    """What is open of an entry: each as its key, its date and "was it missed"."""
    if entry["kind"] != CONTRACT:
        yield occurrence_key(entry), date.fromisoformat(entry["due"]), False
        return
    for end, missed in open_terms(entry, today):
        yield term_key(entry, end), last_day_of(entry, end), missed


def _item(entry_id: str, entry: dict) -> dict:
    """What every item of the wall says about its entry."""
    return {
        "kind": entry["kind"],
        "kind_text": KIND_TEXTS[entry["kind"]],
        "title": entry["title"],
        "note": entry["note"],
    }


def wall(entries: dict, today: date) -> dict:
    """Twelve month rows from the current one.

    What is older sits in the first row, what is later in `beyond`.
    """
    first = today.replace(day=1)
    starts = [shift(first, offset, "months") for offset in range(12)]
    months: list[dict] = [
        {
            "label": f"{MONTH_NAMES[start.month - 1]} {start.year}",
            "items": [],
            "count": 0,
            "busy": False,
        }
        for start in starts
    ]
    beyond: list[dict] = []
    dated: list[dict] = []
    undated: list[dict] = [
        {
            **_item(entry_id, entry),
            "ref": {"entry": entry_id, "key": ""},
            "due": None,
            "due_text": "Keine Frist offen",
            "countdown": "Keine Frist offen",
            "tone": "",
            "label": None,
            "can": ["change", "cancel", "delete"],
        }
        for entry_id, entry in entries.items()
        if entry["kind"] == CONTRACT
        and entry["ended"] is None
        and not open_terms(entry, today)
    ]
    opens = [
        (due, entry_id, key, missed)
        for entry_id, entry in entries.items()
        for key, due, missed in occurrences(entry, today)
    ]
    for due, entry_id, key, missed in sorted(opens):
        entry = entries[entry_id]
        ends = ["cancel"] if entry["kind"] == CONTRACT else []
        item = {
            **_item(entry_id, entry),
            "ref": {"entry": entry_id, "key": key},
            "due": due.isoformat(),
            "due_text": date_text(due),
            "countdown": countdown(due, today),
            "tone": tone(due, today),
            "label": MISSED if missed else None,
            "can": ["tick", "change", *ends, "delete"],
        }
        dated.append(item)
        offset = (due.year - first.year) * 12 + due.month - first.month
        if offset >= len(months):
            beyond.append(item)
            continue
        month = months[max(offset, 0)]
        month["items"].append(item)
        # What is older than the first row stands at its start, with its date.
        earlier = offset < 0
        item["day"] = due.day
        item["column"] = 1 if earlier else due.day
        item["name"] = (
            f"{entry['title']} ({date_text(due)})" if earlier else entry["title"]
        )
        if not earlier:
            month["count"] += 1
            month["busy"] = month["count"] >= BUSY_FROM
    undated.sort(key=lambda item: item["title"])
    return {
        "today": today.day,
        "tiles": dated[:TILES],
        "months": months,
        "beyond": beyond,
        "undated": undated,
    }
