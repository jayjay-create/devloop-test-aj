"""The data file: one JSON document, replaced atomically."""

import json
import os
import tempfile
from pathlib import Path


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
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return _empty()
        return json.loads(text)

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
