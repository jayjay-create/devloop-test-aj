"""The boundary to Apple Reminders: JSON in, JSON out. And a stand-in for tests."""

import re
from datetime import date
from itertools import count
from typing import Protocol

MARKER_PREFIX = "haushalt-tool://r/"
MARKER_PATTERN = MARKER_PREFIX + "[A-Za-z0-9_-]+"


class Bridge(Protocol):
    def call(self, request: dict) -> dict: ...


def is_marker(text: str) -> bool:
    """Whether the text is a marker and nothing else."""
    return re.fullmatch(MARKER_PATTERN, text) is not None


def marker_places(item: dict) -> tuple[str, str]:
    """Where an item carries its marker: the URL and the last line of the notes."""
    lines = (item["notes"] or "").strip().splitlines()
    return item["url"] or "", lines[-1].strip() if lines else ""


def marker_of(item: dict) -> str | None:
    """The marker that says which reminder an item of unknown id is.

    The URL decides: the notes are typed into, so their last line counts only
    where the URL is no marker.
    """
    url, last_line = marker_places(item)
    named = url if is_marker(url) else last_line
    return named if is_marker(named) else None


def holds_marker(item: dict, marker: str) -> bool:
    """Whether the marker still stands anywhere in the item, typed around or not."""
    return marker in (item["url"] or "") or marker in (item["notes"] or "")


def _refusal(code: str) -> dict:
    return {"ok": False, "error": code}


class FakeBridge:
    """Reminders in memory, answering as the helper does."""

    def __init__(self) -> None:
        self.lists: dict[str, dict] = {}
        self._ids = count(1)
        self.access = True
        self.today = date.today().isoformat()

    def add_list(self, title: str) -> str:
        list_id = f"list-{next(self._ids)}"
        self.lists[list_id] = {"title": title, "items": {}}
        return list_id

    def call(self, request: dict) -> dict:
        op = request["op"]
        if op == "request_access":
            return {"ok": True, "granted": self.access}
        if not self.access:
            return _refusal("no_access")
        if op != "ensure_list":
            if request["list"] not in self.lists:
                return _refusal("no_list")
            refused = self._refused(request)
            if refused:
                return _refusal(refused)
        return getattr(self, f"_{op}")(request)

    def _refused(self, request: dict) -> str | None:
        """The check right before writing: this list and this marker."""
        if request["op"] == "fetch":
            return None
        marker = request.get("marker", "")
        if not is_marker(marker):
            return "bad_request"
        notes = request.get("notes")
        if notes is not None and notes.splitlines()[-1:] != [marker]:
            return "bad_request"
        if request["op"] == "save" and not request.get("item"):
            return None
        item = self.lists[request["list"]]["items"].get(request.get("item"))
        if item is None:
            elsewhere = any(
                request.get("item") in f["items"] for f in self.lists.values()
            )
            return "not_owned" if elsewhere else "missing"
        return None if holds_marker(item, marker) else "not_owned"

    def _ensure_list(self, request: dict) -> dict:
        if request["id"] in self.lists:
            return {"ok": True, "id": request["id"]}
        return {"ok": True, "id": self.add_list(request["title"])}

    def _fetch(self, request: dict) -> dict:
        items = self.lists[request["list"]]["items"]
        return {"ok": True, "items": [dict(item) for item in items.values()]}

    def add_item(self, list_id: str, **fields: object) -> str:
        item_id = f"item-{next(self._ids)}"
        self.lists[list_id]["items"][item_id] = {
            "id": item_id,
            "list": list_id,
            "title": "",
            "url": None,
            "notes": "",
            "due": None,
            "completed": False,
            "completed_on": None,
            **fields,
        }
        return item_id

    def _save(self, request: dict) -> dict:
        item_id = request.get("item") or self.add_item(request["list"])
        item = self.lists[request["list"]]["items"][item_id]
        completed = request.get("completed", item["completed"])
        if completed != item["completed"]:
            item["completed_on"] = self.today if completed else None
        for field in ("title", "notes", "due", "completed"):
            if field in request:
                item[field] = request[field]
        # an address the user put there stays
        if not item["url"] or is_marker(item["url"]):
            item["url"] = request["marker"]
        return {"ok": True, "id": item_id}

    def _remove(self, request: dict) -> dict:
        del self.lists[request["list"]]["items"][request["item"]]
        return {"ok": True}
