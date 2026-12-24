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


def open_terms(entry: dict, today: date) -> list[tuple[date, bool]]:
    """The terms of a contract still to be decided, each with "was it missed".

    Every one in `missed_ends` and the first upcoming one that is not decided,
    the earliest first. After a change the upcoming one can be in the list
    already, and one in the list need not be missed any more.
    """
    if entry["ended"] is not None:
        return []
    listed = roll(entry, today)["missed_ends"]
    opens = []
    for text in listed:
        end = date.fromisoformat(text)
        opens.append((end, deadline(end, entry["notice"]) < today))
    decided = entry["decided_end"] or ""
    for end, last_day in _terms(entry):
        text = end.isoformat()
        if last_day >= today and text > decided:
            if text not in listed:
                opens.append((end, False))
            break
    return sorted(opens)


def unticked_before(entry: dict, ticked: date, today: date) -> list[str]:
    """The upcoming terms that deciding `ticked` would decide along with it.

    `decided_end` names one end and everything before it, so these have to be
    held in `missed_ends` to stay open.
    """
    decided = entry["decided_end"] or ""
    ends = []
    for end, last_day in _terms(entry):
        if end >= ticked:
            break
        if last_day >= today and end.isoformat() > decided:
            ends.append(end.isoformat())
    return ends


def occurrences(entry: dict, today: date) -> Iterator[tuple[str, date, bool]]:
    """What is open of an entry: each as its key, its date and "was it missed"."""
    if entry["kind"] != CONTRACT:
        yield occurrence_key(entry), date.fromisoformat(entry["due"]), False
        return
    for end, missed in open_terms(entry, today):
        yield term_key(entry, end), deadline(end, entry["notice"]), missed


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
        {"label": f"{MONTH_NAMES[start.month - 1]} {start.year}", "items": []}
        for start in starts
    ]
    beyond: list[dict] = []
    undated: list[dict] = [
        {
            **_item(entry_id, entry),
            "ref": {"entry": entry_id, "key": ""},
            "due": None,
            "due_text": "Keine Frist offen",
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
            "tone": tone(due, today),
            "label": MISSED if missed else None,
            "can": ["tick", "change", *ends, "delete"],
        }
        offset = (due.year - first.year) * 12 + due.month - first.month
        if offset < len(months):
            months[max(offset, 0)]["items"].append(item)
        else:
            beyond.append(item)
    undated.sort(key=lambda item: item["title"])
    return {"months": months, "beyond": beyond, "undated": undated}
