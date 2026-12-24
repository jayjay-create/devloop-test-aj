"""What the wall shows and what the reminders should be. No I/O."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from haushalt.dates import deadline, shift, term_ends
from haushalt.ownlist import (
    Complete,
    Content,
    Create,
    Delete,
    Listing,
    Op,
    Seen,
    Update,
    note_landed,
)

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
# how long before its first reminder day a reminder is created
CREATE_AHEAD_DAYS = 14
MAX_LEAD_DAYS = 3650
ALARM = time(9, 0)
# open: should exist and nag; complete: ticked here, still to be ticked in
# Reminders; settled: ticked, kept to remove it with its entry; remove: to go
STATES = ("open", "complete", "settled", "remove")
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


def reminder_day(due: date, lead_days: int, today: date) -> date:
    """The next day to remind of `due`, today included.

    From `lead_days` before it every 7 days while more than 7 days remain, then
    daily from 7 days before, without end; daily at once with a shorter lead.
    """
    first = due - timedelta(days=lead_days)
    daily_from = max(first, due - timedelta(days=7))
    if today >= daily_from:
        return today
    day = first
    while day < today:
        day += timedelta(days=7)
    return min(day, daily_from)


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
        # its column is not its day, so the date is written beside the name
        item["earlier"] = f"({date_text(due)})" if earlier else ""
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


def retire(record: dict, state: str) -> None:
    """Take a reminder out of `open`: no date of its occurrence stays with it."""
    record.update(state=state, key=None, title=None, note=None, missing_since=None)
    record["pending"] = None


@dataclass(frozen=True)
class LeftAlone:
    """A reminder the tool leaves alone, and why."""

    code: str  # "reminder_duplicate" or "reminder_unknown"
    title: str


def reminder_title(entry: dict, due: date, missed: bool) -> str:
    title, when = entry["title"], date_text(due)
    if missed:
        return f"{title}: {MISSED} am {when}"
    if entry["kind"] == CONTRACT:
        return f"{title} kündigen bis {when}"
    return f"{title} (fällig {when})"


def _due(day: date, written: str | None, now: datetime) -> str:
    """The due date and alarm for the reminder day `day`.

    A reminder already due that day keeps its time: an alarm that has passed
    must not move ahead with every run.
    """
    if written and written.startswith(f"{day.isoformat()}T"):
        return written
    at = datetime.combine(day, ALARM)
    if at <= now:
        last = datetime.combine(day, time(23, 59))
        at = min(now + timedelta(minutes=2), last)
    return at.isoformat(timespec="minutes")


def _rekey(records: dict, opens: dict, seen: dict[str, Seen]) -> None:
    """Give a reminder whose occurrence is gone to another of its entry.

    Where there is none, it is completed. Neither removes what the user typed
    into it. One ticked in Reminders stays with what it was ticked for.
    """
    taken = {
        (record["entry"], record["key"])
        for record in records.values()
        if record["state"] == "open"
    }
    free: dict[str, list[str]] = {}
    for entry_id, key in opens:
        if (entry_id, key) not in taken:
            free.setdefault(entry_id, []).append(key)
    for rid, record in records.items():
        if record["state"] != "open" or (record["entry"], record["key"]) in opens:
            continue
        if rid in seen and seen[rid].completed:
            retire(record, "settled")
        elif keys := free.get(record["entry"]):
            record["key"] = keys.pop(0)
        else:
            retire(record, "complete")


def reminders(
    data: dict, listing: Listing, now: datetime, new_rid: Callable[[], str]
) -> tuple[list[Op], list[LeftAlone]]:
    """Bring the ledger in `data` up to date and say what to do in Reminders.

    `listing` is what the tool's list holds of the reminders in the ledger.
    """
    today = now.date()
    entries, records = data["entries"], data["reminders"]
    opens = {
        (entry_id, key): (due, missed)
        for entry_id, entry in entries.items()
        for key, due, missed in occurrences(entry, today)
    }
    found: dict[str, list[Seen]] = {}
    for item in listing.seen:
        found.setdefault(item.rid, []).append(item)
    # the item of each reminder that is known to be its own
    seen = {
        item.rid: item
        for item in listing.seen
        if item.item_id is not None and item.rid not in listing.duplicates
    }
    _rekey(records, opens, seen)
    ops: list[Op] = []
    warnings: list[LeftAlone] = []
    for rid, record in list(records.items()):
        if record["state"] == "settled":
            continue
        if rid in listing.duplicates:
            warnings.append(LeftAlone("reminder_duplicate", found[rid][0].title))
            continue
        own = seen.get(rid)
        if own is None and rid in found:
            warnings.append(LeftAlone("reminder_unknown", found[rid][0].title))
            continue
        if own is not None:
            record["item_id"] = own.item_id
        match record["state"]:
            case "remove" if own is None:
                del records[rid]
            case "remove":
                ops.append(Delete(rid))
            case "complete" if own is None or own.completed:
                retire(record, "settled")
            case "complete":
                ops.append(Complete(rid))
            case "open":
                op = _open(rid, record, own, entries, opens, now)
                if op is not None:
                    ops.append(op)
    known = {(r["entry"], r["key"]) for r in records.values() if r["state"] == "open"}
    for (entry_id, key), (due, missed) in opens.items():
        entry = entries[entry_id]
        ahead = timedelta(days=entry["lead_days"] + CREATE_AHEAD_DAYS)
        if (entry_id, key) in known or (due - today) > ahead:
            continue
        rid = new_rid()
        records[rid] = {
            "entry": entry_id,
            "key": key,
            "state": "open",
            "item_id": None,
            "title": None,
            "note": None,
            "pending": None,
            "missing_since": None,
        }
        op = _open(rid, records[rid], None, entries, opens, now)
        assert op is not None
        ops.append(op)
    return ops, warnings


def _pending(content: Content, item: Seen | None) -> dict:
    """What is about to be written, and what the item holds before that."""
    return {
        "title": content.title,
        "note": content.note,
        "due": content.due,
        "held_title": None if item is None else item.title,
        "held_due": None if item is None else item.due,
    }


def _moved_date_says(pending: dict, item: Seen) -> bool | None:
    """Whether the write reached the item, as far as its due date tells.

    A write is saved whole, and the user's typing moves no date of the tool: a
    write that was to move it tells for title and note, whatever was typed
    since. None where it was to leave the date, or the item holds a third one.
    """
    dates = (pending["due"], pending["held_due"])
    if dates[0] == dates[1] or item.due not in dates:
        return None
    return item.due == pending["due"]


def _settle(rid: str, record: dict, item: Seen) -> None:
    """Find out what became of a write whose result never got here.

    `title` and `note` are what was last written. They follow `pending` only if
    it reached the item: then what was typed since stays until the tool's own
    changes, and otherwise what never arrived is written again. Where nothing on
    the item tells, another title counts as typed after the write, and a note
    that is not there as not written.
    """
    pending, record["pending"] = record["pending"], None
    if pending is None:
        return
    # Never written before: it was to be created, and it is there.
    landed = True if record["title"] is None else _moved_date_says(pending, item)
    title = landed
    if title is None:
        title = item.title not in (pending["held_title"], record["title"])
    if title or item.title == pending["title"]:
        record["title"] = pending["title"]
    note = landed
    if note is None:
        note = note_landed(item.notes, rid, record["note"], pending["note"])
    if note:
        record["note"] = pending["note"]


def _open(
    rid: str,
    record: dict,
    item: Seen | None,
    entries: dict,
    opens: dict,
    now: datetime,
) -> Op | None:
    """What an open reminder needs, `item` being what Reminders holds of it."""
    entry = entries[record["entry"]]
    due, missed = opens[record["entry"], record["key"]]
    day = reminder_day(due, entry["lead_days"], now.date())
    if item is None:
        # Deleted or moved by the user, unless it was never written. Missing
        # once can be the sync, so it has to be missing in a second run.
        if record["item_id"] is not None and record["missing_since"] is None:
            record["missing_since"] = now.date().isoformat()
            return None
        # A new item is wanted: nothing of the old one stays. Kept, its id would
        # keep the new one from being known where the answer never gets here.
        record.update(item_id=None, title=None, note=None, missing_since=None)
        content = Content(
            reminder_title(entry, due, missed), entry["note"], _due(day, None, now)
        )
        record["pending"] = _pending(content, None)
        return Create(rid, content)
    record["missing_since"] = None
    _settle(rid, record, item)
    # Ticked in Reminders: it stays as it is.
    if item.completed:
        return None
    at = _due(day, item.due, now)
    content = Content(reminder_title(entry, due, missed), entry["note"], at)
    written = (record["title"], record["note"], item.due)
    if written == (content.title, content.note, content.due):
        return None
    record["pending"] = _pending(content, item)
    return Update(rid, content)
