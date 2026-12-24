"""The tool's own list in Apple Reminders, and which items in it are its own."""

from collections.abc import Collection
from dataclasses import dataclass

from haushalt.bridge import MARKER_PREFIX, Bridge


class BridgeError(Exception):
    """Reminders answered with a refusal or not at all."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


@dataclass(frozen=True)
class Content:
    title: str
    note: str
    due: str  # local time, YYYY-MM-DDTHH:MM


@dataclass(frozen=True)
class Create:
    rid: str
    content: Content


@dataclass(frozen=True)
class Update:
    rid: str
    content: Content


@dataclass(frozen=True)
class Complete:
    rid: str


@dataclass(frozen=True)
class Delete:
    rid: str


Op = Create | Update | Complete | Delete


@dataclass(frozen=True)
class Seen:
    rid: str
    title: str
    due: str | None
    completed: bool
    completed_on: str | None


@dataclass(frozen=True)
class Listing:
    seen: list[Seen]
    duplicates: frozenset[str] = frozenset()  # ids that two or more items name


@dataclass(frozen=True)
class Result:
    rid: str
    outcome: str


def _claims(item: dict) -> set[str]:
    """The ids an item names as URL or as the last line of its notes."""
    lines = (item["notes"] or "").strip().splitlines()
    places = [item["url"] or "", lines[-1].strip() if lines else ""]
    return {
        place.removeprefix(MARKER_PREFIX)
        for place in places
        if place.startswith(MARKER_PREFIX)
    }


class OwnList:
    def __init__(self, bridge: Bridge) -> None:
        self._bridge = bridge

    def _call(self, op: str, **fields: object) -> dict:
        answer = self._bridge.call({"op": op, **fields})
        if not answer.get("ok"):
            raise BridgeError(answer.get("error", "failed"), answer.get("message", ""))
        return answer

    def ensure(self, list_id: str | None, title: str) -> str:
        return self._call("ensure_list", id=list_id, title=title)["id"]

    def _items(self, list_id: str, ledger: Collection[str]) -> dict[str, list[dict]]:
        """The items of this list by each id of the ledger that they name."""
        found: dict[str, list[dict]] = {}
        for item in self._call("fetch", list=list_id)["items"]:
            if item["list"] != list_id:
                continue
            for rid in _claims(item):
                if rid in ledger:
                    found.setdefault(rid, []).append(item)
        return found

    def request_access(self) -> bool:
        """Ask macOS for access to Reminders; it shows a prompt the first time."""
        return self._call("request_access")["granted"]

    def fetch(self, list_id: str, ledger: Collection[str]) -> Listing:
        found = self._items(list_id, ledger)
        seen = [
            Seen(
                rid,
                item["title"],
                item["due"],
                item["completed"],
                item["completed_on"],
            )
            for rid, items in found.items()
            for item in items
            if _claims(item) == {rid}
        ]
        duplicates = frozenset(rid for rid, items in found.items() if len(items) > 1)
        return Listing(seen, duplicates)

    def apply(
        self, list_id: str, ledger: Collection[str], ops: list[Op]
    ) -> list[Result]:
        results = []
        for op in ops:
            try:
                outcome = self._apply(list_id, ledger, op)
            except BridgeError as error:
                outcome = error.code
            results.append(Result(op.rid, outcome))
        return results

    def _apply(self, list_id: str, ledger: Collection[str], op: Op) -> str:
        if op.rid not in ledger:
            return "unknown"
        marker = MARKER_PREFIX + op.rid
        items = self._items(list_id, ledger).get(op.rid, [])
        if not items:
            if not isinstance(op, Create):
                return "missing"
            self._save(list_id, marker, op.content)
            return "done"
        if len(items) > 1:
            return "duplicate"
        if _claims(items[0]) != {op.rid}:
            return "foreign"
        item = items[0]["id"]
        match op:
            case Create(content=content) | Update(content=content):
                self._save(list_id, marker, content, item=item)
            case Complete():
                self._call(
                    "save", list=list_id, item=item, marker=marker, completed=True
                )
            case Delete():
                self._call("remove", list=list_id, item=item, marker=marker)
        return "done"

    def _save(self, list_id: str, marker: str, content: Content, **item: str) -> None:
        self._call(
            "save",
            list=list_id,
            marker=marker,
            title=content.title,
            note=content.note,
            due=content.due,
            **item,
        )
