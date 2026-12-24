"""The data file: one JSON document, replaced atomically."""

import json
import logging
import os
import tempfile
from datetime import date
from pathlib import Path

from haushalt.dates import deadline
from haushalt.plan import (
    CONTRACT,
    KIND_TEXTS,
    MAX_LEAD_DAYS,
    MODES,
    STATES,
    UNITS,
)


class NotSaved(OSError):
    """The data file cannot be written."""


class Unreadable(Exception):
    """The data file is there but cannot be understood. Nothing may replace it."""


def _check_period(period: list, lowest: int) -> None:
    n, unit = period
    if type(n) is not int or n < lowest or unit not in UNITS:
        raise ValueError("unknown period")


def _check_repeat(entry: dict) -> None:
    date.fromisoformat(entry["due"])
    _check_period(entry["every"], 1)
    if entry["mode"] not in MODES:
        raise ValueError("unknown way of counting")
    date.fromisoformat(entry["anchor"])
    if entry["last_done"] is not None:
        date.fromisoformat(entry["last_done"])
    if entry.get("ticked_to") is not None:
        date.fromisoformat(entry["ticked_to"])


def _check_contract(entry: dict) -> None:
    notice = entry["notice"]
    _check_period(notice, 0)
    if entry["renewal"] is not None:
        _check_period(entry["renewal"], 1)
    date.fromisoformat(entry["watch_from"])
    for text in (entry["decided_end"], entry["ended"]):
        if text is not None:
            date.fromisoformat(text)
    if not isinstance(entry["missed_ends"], list):
        raise TypeError("missed_ends must be a list")
    frozen = entry.get("missed_deadlines", {})
    if not isinstance(frozen, dict):
        raise TypeError("missed_deadlines must be an object")
    for text in frozen.values():
        date.fromisoformat(text)
    # A deadline that cannot be computed would break every later read.
    for text in [entry["contract_end"], *entry["missed_ends"]]:
        deadline(date.fromisoformat(text), notice)


def _check_ledger(data: dict) -> None:
    """The list and the reminders, as a run wrote them."""
    texts = [data["list"].get("id"), data["list"].get("title")]
    for record in data["reminders"].values():
        if record["state"] not in STATES:
            raise ValueError("unknown state of a reminder")
        fields = (
            "entry",
            "key",
            "item_id",
            "title",
            "note",
            "missing_since",
        )
        texts += [record[field] for field in fields]
        pending = record["pending"]
        if pending is not None:
            names = ("title", "note", "due", "held_title", "held_due")
            texts += [pending[name] for name in names]
    if not all(text is None or isinstance(text, str) for text in texts):
        raise TypeError("the ledger holds text or nothing")
    months = data.get("heartbeats", [])
    if not isinstance(months, list) or not all(isinstance(m, str) for m in months):
        raise TypeError("the months of the monthly reminder are a list of text")


def _check(data: object) -> dict:
    """Raise unless `data` has the form this version wrote."""
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("unknown form of the data file")
    for entry in data["entries"].values():
        if entry["kind"] not in KIND_TEXTS:
            raise ValueError("unknown kind")
        if not isinstance(entry["title"], str) or not isinstance(entry["note"], str):
            raise TypeError("title and note must be text")
        if entry["kind"] == CONTRACT:
            _check_contract(entry)
        else:
            _check_repeat(entry)
        lead = entry["lead_days"]
        if type(lead) is not int or not 0 <= lead <= MAX_LEAD_DAYS:
            raise ValueError("unknown lead of the reminder")
        number = entry.get("round", 0)
        if type(number) is not int or number < 0:
            raise ValueError("unknown number of the occurrence")
    _check_ledger(data)
    return data


LIST_TITLE = "Haushalt (Tool)"


def _empty() -> dict:
    return {
        "schema": 1,
        "list": {"id": None, "title": LIST_TITLE},
        "entries": {},
        "reminders": {},
    }


def replace_file(target: Path, content: bytes) -> None:
    """Put `content` there in one step, by way of a file beside it."""
    handle, temporary = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


class Store:
    def __init__(self, path: Path, icloud: Path | None = None) -> None:
        self._path = path
        # the root of iCloud Drive; without one there is no copy
        self._icloud = icloud
        self.copy_failed = False

    def load(self) -> dict:
        try:
            return _check(json.loads(self._path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return _empty()
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            OverflowError,
            AttributeError,
            RecursionError,
        ) as error:
            raise Unreadable(str(self._path)) from error

    def save(self, data: dict) -> None:
        self._write(data, self._path)
        self.copy()

    def copy(self) -> None:
        """Copy the data file to the folder `Haushalt` in iCloud Drive.

        Never raises: the data is saved, whatever becomes of the copy.
        """
        if self._icloud is None:
            return
        try:
            held = self._path.read_bytes()
            folder = self._icloud / "Haushalt"
            # without parents: a missing iCloud Drive is not created
            folder.mkdir(exist_ok=True)
            replace_file(folder / self._path.name, held)
        except OSError:
            logging.getLogger(__name__).exception("the copy failed")
            self.copy_failed = True
        else:
            self.copy_failed = False

    def probe(self, data: dict) -> None:
        """Raise where `save` would fail; the data file is not touched."""
        beside = self._path.with_name(f"{self._path.name}.probe")
        self._write(data, beside)
        beside.unlink(missing_ok=True)

    def _write(self, data: dict, target: Path) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(data, ensure_ascii=False, indent=2)
            replace_file(target, text.encode("utf-8"))
        except OSError as error:
            raise NotSaved(str(self._path)) from error
