"""The entries of one household, as the page sees them."""

import secrets
import threading
from datetime import date
from pathlib import Path
from typing import Protocol

from haushalt import plan
from haushalt.dates import in_base_units, next_in_rhythm, shift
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
        raise Invalid("kind", "Bitte Wartung, Prüftermin oder Kündigungsfrist wählen.")
    title = draft.get("title")
    if not isinstance(title, str) or not title.strip():
        raise Invalid("title", "Bitte einen Namen eingeben.")
    note = draft.get("note", "")
    if not isinstance(note, str):
        raise Invalid("note", "Die Notiz muss ein Text sein.")
    schedule = _contract_from if kind == plan.CONTRACT else _repeat_from
    typed = schedule(draft)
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
        **typed,
    }


def _date_from(draft: dict, field: str) -> date:
    try:
        day = date.fromisoformat(draft[field])
    except KeyError, TypeError, ValueError:
        raise Invalid(field, "Bitte ein Datum eingeben.") from None
    if day.year < EARLIEST_YEAR:
        raise Invalid(field, "Bitte das Jahr vierstellig eingeben, ab 1900.")
    return day


def _period_from(value: object, field: str, name: str, lowest: int) -> list:
    """A number and a unit, as in "3 months"."""
    if not (
        isinstance(value, list)
        and len(value) == 2
        and _is_count(value[0], lowest, 1000)
        and value[1] in plan.UNITS
    ):
        raise Invalid(field, f"{name} braucht {lowest} bis 1000.")
    return list(value)


def _must_fit(start: date, period: list, field: str, name: str) -> None:
    try:
        shift(start, period[0], period[1])
    except OverflowError, ValueError:
        message = f"{name} reicht über den 31.12.9999 hinaus."
        raise Invalid(field, message) from None


def _repeat_from(draft: dict) -> dict:
    first_due = _date_from(draft, "first_due")
    name = "Die Wiederholung"
    every = _period_from(draft.get("every"), "every", name, 1)
    _must_fit(first_due, every, "every", name)
    mode = draft.get("mode")
    if mode not in plan.MODES:
        raise Invalid("mode", "Bitte die Zählweise wählen.")
    return {
        "every": every,
        "mode": mode,
        "anchor": first_due.isoformat(),
        "due": first_due.isoformat(),
        "last_done": None,
    }


def _contract_from(draft: dict) -> dict:
    contract_end = _date_from(draft, "contract_end")
    name = "Die Kündigungsfrist"
    notice = _period_from(draft.get("notice"), "notice", name, 0)
    # "No renewal" has to be said: a part left out must not end the deadlines.
    renewal = draft.get("renewal", ())
    if renewal is not None:
        name = "Die Verlängerung"
        renewal = _period_from(renewal, "renewal", name, 1)
        _must_fit(contract_end, renewal, "renewal", name)
    return {
        "contract_end": contract_end.isoformat(),
        "notice": notice,
        "renewal": renewal,
        "decided_end": None,
        "ended": None,
        "missed_ends": [],
    }


def _new_contract(entry: dict, today: date) -> dict:
    return {**entry, "watch_from": plan.watch_start(entry, today).isoformat()}


def _changed_contract(old: dict, entry: dict, today: date) -> dict:
    """The stored contract `old` with what the form holds now."""
    # What has passed under the old terms is kept before they are replaced.
    rolled = plan.roll(old, today)
    typed = ("title", "note", "lead_days", "contract_end", "notice", "renewal")
    changed = {**rolled, **{key: entry[key] for key in typed}}
    new_ends = changed["contract_end"] != old["contract_end"] or _term_step(
        changed
    ) != _term_step(old)
    if not new_ends and changed["notice"] == old["notice"]:
        return changed
    # Other term ends: what was decided names none of them.
    if new_ends and changed["decided_end"] is not None:
        changed["decided_end"] = None
        changed["round"] = changed.get("round", 0) + 1
    changed["watch_from"] = plan.watch_start(changed, today).isoformat()
    changed["missed_ends"], changed["missed_deadlines"] = plan.carried_over(
        rolled, changed, today
    )
    return changed


def _term_step(contract: dict) -> list | None:
    renewal = contract["renewal"]
    return None if renewal is None else in_base_units(renewal)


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


def _decide_term(entry: dict, key: str, today: date) -> dict | None:
    """The contract with the term `key` decided; None where it is not open."""
    for end, _ in plan.open_terms(entry, today):
        if plan.term_key(entry, end) != key:
            continue
        rolled = plan.roll(entry, today)
        text = end.isoformat()
        rolled["missed_ends"] = [e for e in rolled["missed_ends"] if e != text]
        frozen = rolled.get("missed_deadlines", {})
        if text in frozen:
            # It is no term any more, so there is none it could decide.
            del frozen[text]
        else:
            rolled["decided_end"] = max(text, rolled["decided_end"] or "")
        return rolled
    return None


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
        if entry["kind"] == plan.CONTRACT:
            entry = _new_contract(entry, self._clock.today())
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
            if old is None or old.get("ended") is not None:
                raise Gone(entry_id)
            if (old["kind"] == plan.CONTRACT) != (entry["kind"] == plan.CONTRACT):
                raise Invalid(
                    "kind",
                    "Ein Vertrag lässt sich nicht in Wartung oder Prüftermin "
                    "ändern und umgekehrt. Bitte neu anlegen.",
                )
            if entry["kind"] == plan.CONTRACT:
                today = self._clock.today()
                changed = _changed_contract(old, entry, today)
            else:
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

    def cancel(self, entry_id: str) -> dict:
        """Mark a contract as cancelled ("Gekündigt"): it ends."""
        with self._lock:
            data = self._store.load()
            entry = data["entries"].get(entry_id)
            if entry is None:
                raise Gone(entry_id)
            if entry["kind"] != plan.CONTRACT:
                raise Invalid("ref", "Nur ein Vertrag lässt sich kündigen.")
            if entry["ended"] is None:
                entry["ended"] = self._clock.today().isoformat()
                self._store.save(data)
        return self.wall()

    def tick(self, ref: dict) -> dict:
        entry_id, key = _ref_from(ref)
        with self._lock:
            data = self._store.load()
            entry = data["entries"].get(entry_id)
            # A ref that is no longer an open occurrence was already ticked.
            if entry is not None and entry["kind"] == plan.CONTRACT:
                decided = _decide_term(entry, key, self._clock.today())
                if decided is not None:
                    data["entries"][entry_id] = decided
                    self._store.save(data)
            elif entry is not None and plan.occurrence_key(entry) == key:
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
        if entry is None or entry.get("ended") is not None:
            return None
        return {"id": entry_id, **entry}

    def preview(self, draft: dict) -> dict:
        if isinstance(draft, dict) and draft.get("kind") == plan.CONTRACT:
            return self._preview_contract(draft)
        entry = _entry_from(draft)
        due = date.fromisoformat(entry["due"])
        n, unit = entry["every"]
        return {
            "due": entry["due"],
            "due_text": plan.date_text(due),
            "next": shift(due, n, unit).isoformat(),
        }

    def _preview_contract(self, draft: dict) -> dict:
        """The deadlines the entry would show, also before it has a name."""
        entry = _entry_from({**draft, "title": "Vorschau"})
        today = self._clock.today()
        entry_id = draft.get("id")
        old = None
        if isinstance(entry_id, str):
            old = self._store.load()["entries"].get(entry_id)
        if old is not None and old["kind"] == plan.CONTRACT and not old["ended"]:
            entry = _changed_contract(old, entry, today)
        else:
            entry = _new_contract(entry, today)
        missed, upcoming = [], None
        for _, last_day, was_missed in plan.occurrences(entry, today):
            text = plan.date_text(last_day)
            if was_missed:
                missed.append(text)
            elif upcoming is None:
                upcoming = text
        if missed:
            sentence = f"{plan.MISSED}: {', '.join(missed)}."
            if upcoming:
                sentence += f" Nächste Frist: {upcoming}."
        elif upcoming:
            sentence = f"Kündigen bis {upcoming}."
        else:
            sentence = "Keine Frist mehr offen."
        return {"text": sentence}
