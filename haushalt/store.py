"""The data file: one JSON document, replaced atomically."""

import json
import os
import tempfile
from datetime import date
from pathlib import Path

from haushalt.plan import KIND_TEXTS, MODES, UNITS


class Unreadable(Exception):
    """The data file is there but cannot be understood. Nothing may replace it."""


def _check(data: object) -> dict:
    """Raise unless `data` has the form this version wrote."""
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("unknown form of the data file")
    for entry in data["entries"].values():
        if entry["kind"] not in KIND_TEXTS:
            raise ValueError("unknown kind")
        if not isinstance(entry["title"], str) or not isinstance(entry["note"], str):
            raise TypeError("title and note must be text")
        date.fromisoformat(entry["due"])
        n, unit = entry["every"]
        if type(n) is not int or n < 1 or unit not in UNITS:
            raise ValueError("unknown repeat")
        if entry["mode"] not in MODES:
            raise ValueError("unknown way of counting")
        date.fromisoformat(entry["anchor"])
        if entry["last_done"] is not None:
            date.fromisoformat(entry["last_done"])
        number = entry.get("round", 0)
        if type(number) is not int or number < 0:
            raise ValueError("unknown number of the occurrence")
        if entry.get("ticked_to") is not None:
            date.fromisoformat(entry["ticked_to"])
    return data


def _empty() -> dict:
    return {
        "schema": 1,
        "list": {"id": None, "title": "Haushalt (Tool)"},
        "entries": {},
        "reminders": {},
    }


class Store:
    def __init__(self, path: Path) -> None:
        self._path = path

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
            AttributeError,
            RecursionError,
        ) as error:
            raise Unreadable(str(self._path)) from error

    def save(self, data: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=self._path.parent, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(data, file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self._path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
