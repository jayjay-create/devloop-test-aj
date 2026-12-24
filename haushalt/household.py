"""The entries of one household, as the page sees them."""

import secrets
import threading
from datetime import date
from pathlib import Path
from typing import Protocol

from haushalt import plan
from haushalt.dates import shift
from haushalt.store import Store


class Clock(Protocol):
    def today(self) -> date: ...


def _entry_from(draft: dict) -> dict:
    n, unit = draft["every"]
    lead_days = draft.get("lead_days")
    return {
        "kind": draft["kind"],
        "title": draft["title"],
        "note": draft["note"],
        "lead_days": (
            plan.DEFAULT_LEAD_DAYS[draft["kind"]] if lead_days is None else lead_days
        ),
        "every": [n, unit],
        "mode": draft["mode"],
        "anchor": draft["first_due"],
        "due": draft["first_due"],
        "last_done": None,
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
            data["entries"][f"e_{secrets.token_hex(4)}"] = entry
            self._store.save(data)
        return self.wall()

    def wall(self) -> dict:
        entries = self._store.load()["entries"]
        return {
            "empty": not entries,
            "problems": [],
            "last_run": None,
            **plan.wall(entries, self._clock.today()),
        }

    def entry(self, entry_id: str) -> dict | None:
        entry = self._store.load()["entries"].get(entry_id)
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
