"""The entries of one household, as the page sees them."""

import secrets
import threading
from datetime import date
from pathlib import Path
from typing import Protocol

from haushalt import plan
from haushalt.dates import next_in_rhythm, shift
from haushalt.store import Store, Unreadable


class Clock(Protocol):
    def today(self) -> date: ...


class Invalid(Exception):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


EARLIEST_YEAR = 1900


class Gone(Exception):
    """The entry a write names is not there."""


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
        and every[1] in plan.UNITS
    ):
        raise Invalid("every", "Die Wiederholung braucht 1 bis 1000.")
    try:
        shift(first_due, every[0], every[1])
    except OverflowError, ValueError:
        raise Invalid(
            "every", "Die Wiederholung reicht über den 31.12.9999 hinaus."
        ) from None
    mode = draft.get("mode")
    if mode not in plan.MODES:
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


def _ref_from(ref: dict) -> tuple[str, str]:
    """The entry and the occurrence a `ref` of the wall names."""
    if isinstance(ref, dict):
        entry_id, key = ref.get("entry"), ref.get("key")
        if isinstance(entry_id, str) and isinstance(key, str):
            return entry_id, key
    raise Invalid("ref", "Der Termin ist nicht angegeben.")


def _move_to(entry: dict, due: str) -> None:
    """Make `due` the open occurrence, under a key no ticked one had."""
    ticked_to = entry.get("ticked_to")
    if due != entry["due"] and ticked_to is not None and due <= ticked_to:
        entry["round"] = entry.get("round", 0) + 1
    entry["due"] = due


def _changed_repeat(old: dict, entry: dict, seen_due: object) -> dict:
    """The stored job or inspection `old` with what the form holds now."""
    typed = entry["due"]
    # A date the form only carried along does not undo a later tick.
    if typed == seen_due:
        typed = old["due"]
    schedule = ("every", "mode")
    same = typed == old["due"] and all(entry[k] == old[k] for k in schedule)
    anchor = old["anchor"] if same else typed
    changed = {**old, **entry, "anchor": anchor, "due": old["due"]}
    changed["last_done"] = old["last_done"]
    _move_to(changed, typed)
    return changed


def _tick_off(entry: dict, today: date) -> None:
    """Count the open occurrence as done on `today`."""
    due = _next_due(entry, today).isoformat()
    entry["ticked_to"] = max(entry["due"], entry.get("ticked_to") or "")
    # The next date may be the ticked one itself; it is a new occurrence.
    if due <= entry["ticked_to"]:
        entry["round"] = entry.get("round", 0) + 1
    entry["due"] = due
    entry["last_done"] = today.isoformat()


def _next_due(entry: dict, done_on: date) -> date:
    n, unit = entry["every"]
    try:
        if entry["mode"] == "after_completion":
            return shift(done_on, n, unit)
        anchor = date.fromisoformat(entry["anchor"])
        current = date.fromisoformat(entry["due"])
        return next_in_rhythm(anchor, n, unit, max(current, done_on))
    except OverflowError, ValueError:
        raise Invalid("ref", "Der nächste Termin läge nach dem 31.12.9999.") from None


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

    def change(self, entry_id: str, draft: dict) -> dict:
        """Store what the form holds for an entry.

        `draft` may carry `seen_due`, the date the form was opened with: where
        `first_due` still equals it, the date was not typed, and the entry keeps
        the date it has by now.
        """
        entry = _entry_from(draft)
        with self._lock:
            data = self._store.load()
            old = data["entries"].get(entry_id)
            if old is None:
                raise Gone(entry_id)
            changed = _changed_repeat(old, entry, draft.get("seen_due"))
            data["entries"][entry_id] = changed
            self._store.save(data)
        return self.wall()

    def delete(self, entry_id: str) -> dict:
        with self._lock:
            data = self._store.load()
            if data["entries"].pop(entry_id, None) is not None:
                self._store.save(data)
        return self.wall()

    def tick(self, ref: dict) -> dict:
        entry_id, key = _ref_from(ref)
        with self._lock:
            data = self._store.load()
            entry = data["entries"].get(entry_id)
            # A ref that is no longer the open occurrence was already ticked.
            if entry is not None and plan.occurrence_key(entry) == key:
                _tick_off(entry, self._clock.today())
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
