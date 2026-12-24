"""The entries of one household, as the page sees them."""

import secrets
import threading
from datetime import date
from pathlib import Path
from typing import Protocol

from haushalt import plan
from haushalt.dates import shift
from haushalt.store import Store, Unreadable


class Clock(Protocol):
    def today(self) -> date: ...


class Invalid(Exception):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


UNITS = ("days", "weeks", "months", "years")
MODES = ("after_completion", "fixed")
EARLIEST_YEAR = 1900


def _is_count(value: object, lowest: int, highest: int) -> bool:
    return type(value) is int and lowest <= value <= highest


def _entry_from(draft: dict) -> dict:
    """Check what was typed and turn it into a stored entry."""
    if not isinstance(draft, dict):
        raise Invalid("draft", "Die Angaben sind unvollständig.")
    kind = draft.get("kind")
    if kind not in tuple(plan.DEFAULT_LEAD_DAYS):
        raise Invalid("kind", "Bitte Wartung oder Prüftermin wählen.")
    title = draft.get("title")
    if not isinstance(title, str) or not title.strip():
        raise Invalid("title", "Bitte einen Namen eingeben.")
    note = draft.get("note", "")
    if not isinstance(note, str):
        raise Invalid("note", "Die Notiz muss ein Text sein.")
    try:
        first_due = date.fromisoformat(draft["first_due"])
    except KeyError, TypeError, ValueError:
        raise Invalid("first_due", "Bitte ein Datum eingeben.") from None
    if first_due.year < EARLIEST_YEAR:
        raise Invalid("first_due", "Bitte das Jahr vierstellig eingeben, ab 1900.")
    every = draft.get("every")
    if not (
        isinstance(every, list)
        and len(every) == 2
        and _is_count(every[0], 1, 1000)
        and every[1] in UNITS
    ):
        raise Invalid("every", "Die Wiederholung braucht 1 bis 1000.")
    try:
        shift(first_due, every[0], every[1])
    except OverflowError, ValueError:
        raise Invalid("every", "Die Wiederholung reicht zu weit.") from None
    mode = draft.get("mode")
    if mode not in MODES:
        raise Invalid("mode", "Bitte die Zählweise wählen.")
    lead_days = draft.get("lead_days")
    if lead_days is None:
        lead_days = plan.DEFAULT_LEAD_DAYS[kind]
    elif not _is_count(lead_days, 0, 3650):
        raise Invalid("lead_days", "Die Erinnerung braucht 0 bis 3650 Tage.")
    return {
        "kind": kind,
        "title": title.strip(),
        "note": note,
        "lead_days": lead_days,
        "every": list(every),
        "mode": mode,
        "anchor": first_due.isoformat(),
        "due": first_due.isoformat(),
        "last_done": None,
    }


UNREADABLE_PROBLEM = {
    "code": "data_unreadable",
    "text": "Die Datendatei ist nicht lesbar. Sie bleibt unverändert.",
}


class Household:
    def __init__(self, data: Path, clock: Clock) -> None:
        self._store = Store(data)
        self._clock = clock
        self._lock = threading.Lock()

    def add(self, draft: dict) -> dict:
        entry = _entry_from(draft)
        with self._lock:
            data = self._store.load()
            entry_id = f"e_{secrets.token_hex(4)}"
            while entry_id in data["entries"]:
                entry_id = f"e_{secrets.token_hex(4)}"
            data["entries"][entry_id] = entry
            self._store.save(data)
        return self.wall()

    def wall(self) -> dict:
        problems = []
        try:
            entries = self._store.load()["entries"]
        except Unreadable:
            entries = {}
            problems.append(dict(UNREADABLE_PROBLEM))
        return {
            # Unreadable is not empty: the page must not invite a first entry.
            "empty": not entries and not problems,
            "problems": problems,
            "last_run": None,
            **plan.wall(entries, self._clock.today()),
        }

    def entry(self, entry_id: str) -> dict | None:
        try:
            entry = self._store.load()["entries"].get(entry_id)
        except Unreadable:
            return None
        return None if entry is None else {"id": entry_id, **entry}

    def preview(self, draft: dict) -> dict:
        entry = _entry_from(draft)
        due = date.fromisoformat(entry["due"])
        n, unit = entry["every"]
        return {
            "due": entry["due"],
            "due_text": plan.date_text(due),
            "next": shift(due, n, unit).isoformat(),
        }
