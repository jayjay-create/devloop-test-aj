"""The entries of one household, as the page sees them."""

import copy
import logging
import secrets
import shlex
import sys
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Protocol

from haushalt import plan
from haushalt.dates import in_base_units, next_in_rhythm, shift
from haushalt.ownlist import (
    BridgeError,
    Complete,
    Create,
    Delete,
    Listing,
    Op,
    OwnList,
    Record,
    Result,
    Update,
)
from haushalt.store import LIST_TITLE, NotSaved, Store, Unreadable


class Clock(Protocol):
    def today(self) -> date: ...

    def now(self) -> datetime: ...


class SystemClock:
    def today(self) -> date:
        return date.today()

    def now(self) -> datetime:
        return datetime.now()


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
    elif not _is_count(lead_days, 0, plan.MAX_LEAD_DAYS):
        message = f"Die Erinnerung braucht 0 bis {plan.MAX_LEAD_DAYS} Tage."
        raise Invalid("lead_days", message)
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


# What keeps a run from its work, and what the person does about it. HELPER
# stands for the path of the helper, DATA for that of the data file. A command to
# type is never part of the sentence; the page sets it apart.
INSTALL_SCRIPT = Path(__file__).with_name("install.py")
ACCESS_PROBLEM = (
    "reminders_denied",
    (
        "Kein Zugriff auf Erinnerungen. Änderungen bleiben gespeichert und werden "
        "nachgetragen, sobald der Zugriff da ist. Wurde er abgelehnt, erlaube ihn "
        "unter Systemeinstellungen → Datenschutz & Sicherheit → Erinnerungen. Wurde "
        "noch nie gefragt, führe im Terminal die Installation noch einmal aus und "
        "bestätige die Nachfrage. Der Befehl dafür:"
    ),
)
BRIDGE_PROBLEMS = {
    "no_access": ACCESS_PROBLEM,
    "no_account": (
        "reminders_no_account",
        (
            "Für Erinnerungen fehlt ein iCloud-Konto. Melde dich in den "
            "Systemeinstellungen bei iCloud an und schalte dort die Erinnerungen ein."
        ),
    ),
    "no_helper": (
        "reminders_no_helper",
        (
            "Das Hilfsprogramm für Erinnerungen lässt sich nicht starten: HELPER. "
            "Führe im Terminal die Installation noch einmal aus; sie baut es neu. "
            "Der Befehl dafür:"
        ),
    ),
}
FAILED_PROBLEM = (
    "reminders_failed",
    (
        "Der Abgleich mit Erinnerungen ist fehlgeschlagen. Änderungen bleiben "
        "gespeichert und werden nachgetragen. Die Ursache steht in der Ausgabe des "
        "Servers; bleibt die Meldung, starte den Server neu."
    ),
)
NOT_SAVED_PROBLEM = (
    "data_not_saved",
    (
        "Die Datendatei lässt sich nicht speichern: DATA. Prüfe die Schreibrechte "
        "des Ordners und den freien Speicherplatz. Bis dahin wird nicht mit "
        "Erinnerungen abgeglichen."
    ),
)
COPY_PROBLEM = (
    "copy_failed",
    (
        "Die Kopie in iCloud Drive ist fehlgeschlagen. Deine Änderungen sind auf "
        "diesem Mac gespeichert. Melde dich in den Systemeinstellungen bei iCloud "
        "an, schalte dort iCloud Drive ein und prüfe den freien Speicherplatz. Die "
        "Kopie wird dann nachgeholt."
    ),
)
COPY_HELD_PROBLEM = (
    "copy_held",
    (
        "In iCloud Drive liegt im Ordner Haushalt eine Datei data.json, die nicht "
        "aus den Daten auf diesem Mac stammt. Sie bleibt unverändert, und solange "
        "wird nichts kopiert. Sollen ihre Einträge zurück, hole sie, bevor du hier "
        "etwas anlegst: Die README beschreibt das unter „Getting your entries back "
        "from the copy“. Sollen die Daten auf diesem Mac gelten, benenne die Datei "
        "in iCloud Drive um; spätestens nach fünf Minuten wird wieder kopiert."
    ),
)
# the problems whose remedy is to install once more
INSTALL_AGAIN = {"reminders_denied", "reminders_no_helper"}
WARNING_TEXTS = {
    "reminder_duplicate": "Die Erinnerung „{}“ gibt es doppelt. Keine der "
    "beiden wird geändert. Lösche die Kopie in Erinnerungen.",
    "reminder_unknown": "Die Erinnerung „{}“ wird nicht mehr als eigene erkannt. "
    "Sie bleibt unverändert. Lösche sie in Erinnerungen; wird sie noch "
    "gebraucht, wird sie neu angelegt.",
}


def _problem(
    template: tuple[str, str], helper: Path | None = None, data: Path | None = None
) -> dict:
    code, text = template
    named = "<Pfad zum Hilfsprogramm>" if helper is None else shlex.quote(str(helper))
    text = text.replace("HELPER", named)
    if data is not None:
        text = text.replace("DATA", str(data))
    problem = {"code": code, "text": text}
    if code in INSTALL_AGAIN:
        problem["command"] = shlex.join([sys.executable, str(INSTALL_SCRIPT)])
    return problem


def _warning(code: str, title: str) -> dict:
    return {"code": code, "text": WARNING_TEXTS[code].format(title)}


# what apply answers for an item it may not touch
REFUSED_OUTCOMES = {
    "duplicate": "reminder_duplicate",
    "foreign": "reminder_unknown",
    "not_owned": "reminder_unknown",
}


def _count(data: dict, entry_id: str, key: str, done_on: date, state: str) -> bool:
    """Count the occurrence `key` as ticked on `done_on`, where it is still open.

    Its open reminders are retired to `state`. A ref that is no longer an open
    occurrence was already ticked.
    """
    entry = data["entries"].get(entry_id)
    if entry is None:
        return False
    if entry["kind"] == plan.CONTRACT:
        decided = _decide_term(entry, key, done_on)
        if decided is None:
            return False
        data["entries"][entry_id] = decided
    elif plan.occurrence_key(entry) == key:
        _tick_off(entry, done_on)
    else:
        return False
    _retire_of(data, entry_id, state, key)
    return True


def _take_ticks(data: dict, listing: Listing, today: date) -> None:
    """Take over what was ticked in Reminders, with the day it was ticked."""
    for rid, day, item in plan.ticked(data["reminders"], listing, today):
        record = data["reminders"][rid]
        if item.item_id is not None:
            record["item_id"] = item.item_id
        entry_id, key = record["entry"], record["key"]
        try:
            # A term is open on the day of the tick or, at the latest, today.
            counted = _count(data, entry_id, key, day, "settled") or _count(
                data, entry_id, key, today, "settled"
            )
        except Invalid:
            continue  # the next date is beyond the calendar: it stays open
        if not counted:
            plan.retire(record, "settled")


def _records(ledger: dict) -> dict[str, Record]:
    return {
        rid: Record(record["item_id"], record["title"], record["note"])
        for rid, record in ledger.items()
    }


def _retire_of(data: dict, entry_id: str, state: str, key: str | None = None) -> None:
    """Retire the reminders of an entry: all of them, or the open ones of `key`.

    Without a key, "complete" takes every open one, and "remove" every one.
    """
    for record in data["reminders"].values():
        if record["entry"] != entry_id:
            continue
        if state != "remove" and record["state"] != "open":
            continue
        if key is None or record["key"] == key:
            plan.retire(record, state)


def _take_over(
    ledger: dict, op: Op, result: Result, title: str
) -> dict | BridgeError | None:
    """Put the result of one op into the ledger; the problem, if it is one.

    A write of the page may have retired the record while Reminders was
    written: the item id is recorded even so, the text and the state are not.
    """
    record = ledger.get(result.rid)
    if record is None:
        return None
    if result.outcome == "missing":
        if isinstance(op, Create | Update):
            return None  # gone since it was read: the next run sees that
    elif result.outcome == "ticked":
        return None  # ticked since it was read: the next run takes that over
    elif result.outcome in REFUSED_OUTCOMES:
        return _warning(REFUSED_OUTCOMES[result.outcome], title)
    elif result.outcome != "done":
        return BridgeError(result.outcome, result.message)
    match op:
        case Create(content=content) | Update(content=content):
            record["item_id"] = result.item_id
            if record["state"] == "open":
                record.update(
                    title=content.title, note=content.note, missing_since=None
                )
                record["pending"] = None
                record.pop("moved", None)
        case Complete() if record["state"] == "complete":
            plan.retire(record, "settled")
        case Delete() if record["state"] == "remove":
            del ledger[result.rid]
    return None


class Household:
    def __init__(
        self,
        data: Path,
        clock: Clock,
        reminders: OwnList | None = None,
        helper: Path | None = None,
        icloud: Path | None = None,
    ) -> None:
        self._data = data
        # only named in what the page says
        self._helper = helper
        # a list made whose id could not be saved yet
        self._new_list: str | None = None
        self._store = Store(data, icloud)
        self._clock = clock
        self._reminders = reminders
        self._lock = threading.Lock()
        self._running = threading.Lock()
        # what the last run could not do; kept in memory only
        self._problems: list[dict] = []
        # set by every write of the page: a run is wanted
        self.wake = threading.Event()

    def run(self) -> None:
        """Bring the tool's list in Reminders up to date. Never raises.

        A copy that failed is tried again first.
        """
        if self._store.copy_failed or self._store.copy_held:
            self.copy()
        if self._reminders is None:
            return
        with self._running:
            try:
                self._problems = self._sync(self._reminders)
            except BridgeError as error:
                self._problems = [self._bridge_problem(error)]
            except Unreadable:
                self._problems = []  # the wall says it
            except NotSaved:
                logging.getLogger(__name__).exception("the data file was not saved")
                self._problems = [_problem(NOT_SAVED_PROBLEM, data=self._data)]
            except Exception:
                logging.getLogger(__name__).exception("the run failed")
                self._problems = [_problem(FAILED_PROBLEM)]

    def copy(self) -> None:
        """Copy the data that is there to iCloud Drive. Never raises."""
        with self._lock:
            try:
                # A file that cannot be read must not replace a good copy.
                self._store.load()
            except Unreadable:
                return
            self._store.copy()

    def _bridge_problem(self, error: BridgeError) -> dict:
        """Log what Reminders answered, and say what it means on the page."""
        log = logging.getLogger(__name__)
        log.warning("Reminders failed: %s: %s", error.code, error.message)
        template = BRIDGE_PROBLEMS.get(error.code, FAILED_PROBLEM)
        return _problem(template, helper=self._helper)

    def _sync(self, reminders: OwnList) -> list[dict]:
        """One run. Reminders is called outside the lock the page writes under."""
        with self._lock:
            data = self._store.load()
            # No list is made that could not be remembered.
            self._store.probe(data)
        title = data["list"].get("title") or LIST_TITLE
        stored = self._new_list or data["list"].get("id")
        self._new_list = list_id = reminders.ensure(stored, title)
        with self._lock:
            data = self._store.load()
            if data["list"].get("id") != list_id:
                data["list"]["id"] = list_id
                self._store.save(data)
            self._new_list = None
            ledger = _records(data["reminders"])
        listing = reminders.fetch(list_id, ledger)
        with self._lock:
            data = self._store.load()
            before = copy.deepcopy(data)
            now = self._clock.now()
            # A tick and the entry it counts for are saved in one write.
            _take_ticks(data, listing, now.date())
            ops, warnings = plan.reminders(
                data, listing, now, lambda: f"r_{secrets.token_hex(8)}"
            )
            # Saved before it is applied: after a crash a reminder is found by
            # its marker or created under the same id, never twice.
            if data != before:
                self._store.save(data)
            ledger = _records(data["reminders"])
        results = reminders.apply(list_id, ledger, ops)
        problems = [_warning(w.code, w.title) for w in warnings]
        titles = {item.rid: item.title for item in listing.seen}
        with self._lock:
            data = self._store.load()
            before = copy.deepcopy(data)
            for op, result in zip(ops, results, strict=True):
                title = titles.get(result.rid, "")
                problem = _take_over(data["reminders"], op, result, title)
                if isinstance(problem, BridgeError):
                    problem = self._bridge_problem(problem)
                if problem is not None and problem not in problems:
                    problems.append(problem)
            if data != before:
                self._store.save(data)
        return problems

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
        return self._written()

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
        return self._written()

    def delete(self, entry_id: str) -> dict:
        with self._lock:
            data = self._store.load()
            if data["entries"].pop(entry_id, None) is not None:
                _retire_of(data, entry_id, "remove")
                self._store.save(data)
        return self._written()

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
                _retire_of(data, entry_id, "complete")
                self._store.save(data)
        return self._written()

    def tick(self, ref: dict) -> dict:
        entry_id, key = _ref_from(ref)
        with self._lock:
            data = self._store.load()
            if _count(data, entry_id, key, self._clock.today(), "complete"):
                self._store.save(data)
        return self._written()

    def _written(self) -> dict:
        """What a write of the page answers: the wall, with a run wanted."""
        self.wake.set()
        return self.wall()

    def wall(self) -> dict:
        try:
            entries = self._store.load()["entries"]
            unreadable = False
            problems = [dict(problem) for problem in self._problems]
            if self._store.copy_failed:
                problems.append(_problem(COPY_PROBLEM))
            if self._store.copy_held:
                problems.append(_problem(COPY_HELD_PROBLEM))
        except Unreadable:
            entries = {}
            unreadable = True
            problems = [dict(UNREADABLE_PROBLEM)]
        return {
            # Unreadable is not empty: the page must not invite a first entry.
            "empty": not entries and not unreadable,
            "problems": problems,
            "last_run": None,
            **plan.wall(entries, self._clock.today()),
        }

    def entry(self, entry_id: str) -> dict | None:
        """The entry, or None where there is none. Raises `Unreadable`."""
        entry = self._store.load()["entries"].get(entry_id)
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
