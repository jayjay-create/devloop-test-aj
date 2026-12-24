"""What the wall shows for the entries on a given day. No I/O."""

from datetime import date

from haushalt.dates import shift

DEFAULT_LEAD_DAYS = {"maintenance": 7, "inspection": 28}
KIND_TEXTS = {"maintenance": "Wartung", "inspection": "Prüftermin"}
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
    number = entry.get("round", 0)
    return f"{entry['due']}~{number}" if number else entry["due"]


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
    for entry_id, entry in sorted(entries.items(), key=lambda pair: pair[1]["due"]):
        due = date.fromisoformat(entry["due"])
        item = {
            "ref": {"entry": entry_id, "key": occurrence_key(entry)},
            "kind": entry["kind"],
            "kind_text": KIND_TEXTS[entry["kind"]],
            "title": entry["title"],
            "note": entry["note"],
            "due": entry["due"],
            "due_text": date_text(due),
            "tone": tone(due, today),
            "label": None,
            "can": ["tick", "change", "delete"],
        }
        offset = (due.year - first.year) * 12 + due.month - first.month
        if offset < len(months):
            months[max(offset, 0)]["items"].append(item)
        else:
            beyond.append(item)
    return {"months": months, "beyond": beyond}
