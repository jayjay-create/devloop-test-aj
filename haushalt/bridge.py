"""The boundary to Apple Reminders: JSON in, JSON out. And a stand-in for tests."""

from itertools import count
from typing import Protocol

MARKER_PREFIX = "haushalt-tool://r/"


class Bridge(Protocol):
    def call(self, request: dict) -> dict: ...


def _refusal(code: str) -> dict:
    return {"ok": False, "error": code}


class FakeBridge:
    """Reminders in memory, answering as the helper does."""

    def __init__(self) -> None:
        self.lists: dict[str, dict] = {}
        self._ids = count(1)
        self.access = True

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
        if not marker.startswith(MARKER_PREFIX):
            return "bad_request"
        if request["op"] == "save" and not request.get("item"):
            return None
        item = self.lists[request["list"]]["items"].get(request.get("item"))
        if item is None:
            elsewhere = any(
                request.get("item") in f["items"] for f in self.lists.values()
            )
            return "not_owned" if elsewhere else "missing"
        lines = item["notes"].strip().splitlines()
        places = [item["url"] or "", lines[-1].strip() if lines else ""]
        named = {place for place in places if place.startswith(MARKER_PREFIX)}
        return None if named == {marker} else "not_owned"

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
        for field in ("title", "due", "completed"):
            if field in request:
                item[field] = request[field]
        item["url"] = request["marker"]
        if "note" in request:
            note = request["note"]
            item["notes"] = (
                f"{note}\n{request['marker']}" if note else request["marker"]
            )
        return {"ok": True, "id": item_id}

    def _remove(self, request: dict) -> dict:
        del self.lists[request["list"]]["items"][request["item"]]
        return {"ok": True}
