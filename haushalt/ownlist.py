"""The tool's own list in Apple Reminders, and which items in it are its own."""

from collections.abc import Mapping
from dataclasses import dataclass

from haushalt.bridge import (
    MARKER_PREFIX,
    Bridge,
    holds_marker,
    marker_of,
    marker_places,
)

# the field a successful answer must hold
ANSWER_FIELDS = {
    "request_access": "granted",
    "ensure_list": "id",
    "fetch": "items",
    "save": "id",
}


class BridgeError(Exception):
    """Reminders answered with a refusal or not at all."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Record:
    """What the ledger holds of one reminder: its Apple id and the text last written."""

    item_id: str | None
    title: str | None
    note: str | None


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
    moves: bool = False  # to another occurrence than the item shows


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
    item_id: str | None  # the recorded one, or the one to record; else None
    notes: str


@dataclass(frozen=True)
class Listing:
    seen: list[Seen]
    duplicates: frozenset[str]  # ids that two or more items name


@dataclass(frozen=True)
class Result:
    rid: str
    outcome: str
    item_id: str | None  # to record, where a reminder was written
    message: str  # of a failure


def _claim(item: dict) -> str | None:
    """The id an item names."""
    marker = marker_of(item)
    return None if marker is None else marker.removeprefix(MARKER_PREFIX)


def _is_own(item: dict, rid: str, record: Record) -> bool:
    """Whether the item of `rid` may be changed or removed.

    The recorded Apple id says which item it is, whatever was typed into it; the
    marker must only not have been removed. Before the id is recorded, only an
    item that still carries the marker in both places counts.
    """
    marker = MARKER_PREFIX + rid
    if record.item_id is not None:
        return item["id"] == record.item_id and holds_marker(item, marker)
    return marker_places(item) == (marker, marker)


def _lines(text: str) -> str:
    return "\n".join(text.splitlines()).strip("\n")


def _typed(notes: str, marker: str) -> str:
    """The notes of an item without the marker line."""
    return _lines(
        "\n".join(line for line in notes.splitlines() if line.strip() != marker)
    )


def note_landed(notes: str, rid: str, old: str | None, new: str) -> bool:
    """Whether the item holds the write that was to turn the note `old` into `new`."""
    block = f"\n{_typed(notes, MARKER_PREFIX + rid)}\n"
    old, new = _lines(old or ""), _lines(new)

    def holds(note: str) -> bool:
        return bool(note) and f"\n{note}\n" in block

    if not new:
        return not holds(old)
    # where both stand there, the shorter one may be a part of the longer
    return holds(new) and (not holds(old) or old in new)


def _notes(current: str, written: str | None, note: str, marker: str) -> str:
    """The notes to write: the new note, all the user typed, the marker last.

    `written` is the note the tool wrote last, None where that is not known.
    """
    text = _typed(current, marker)
    note = _lines(note)
    written = None if written is None else _lines(written)
    if written != note:
        block = f"\n{text}\n"
        if written and f"\n{written}\n" in block:
            new = f"\n{note}\n" if note else "\n"
            text = _lines(block.replace(f"\n{written}\n", new, 1))
        elif note and f"\n{note}\n" not in block:
            text = _lines(f"{note}\n{text}")
    return f"{text}\n{marker}" if text else marker


class OwnList:
    def __init__(self, bridge: Bridge) -> None:
        self._bridge = bridge

    def _call(self, op: str, **fields: object) -> dict:
        answer = self._bridge.call({"op": op, **fields})
        if not answer.get("ok"):
            raise BridgeError(answer.get("error", "failed"), answer.get("message", ""))
        field = ANSWER_FIELDS.get(op)
        if field and field not in answer:
            raise BridgeError("failed", f"answer without {field}")
        return answer

    def ensure(self, list_id: str | None, title: str) -> str:
        return self._call("ensure_list", id=list_id, title=title)["id"]

    def request_access(self) -> bool:
        """Ask macOS for access to Reminders; it shows a prompt the first time."""
        return self._call("request_access")["granted"]

    def _items(
        self, list_id: str, ledger: Mapping[str, Record]
    ) -> dict[str, list[dict]]:
        """The items of this list by the reminder they are, the recorded one first."""
        answer = self._call("fetch", list=list_id)["items"]
        items = {item["id"]: item for item in answer if item["list"] == list_id}
        found = {
            rid: [items[record.item_id]]
            for rid, record in ledger.items()
            if record.item_id in items
        }
        recorded = {item["id"] for of_rid in found.values() for item in of_rid}
        # what an item says counts only where its id is not recorded
        for item_id, item in items.items():
            rid = _claim(item)
            if item_id not in recorded and rid is not None and rid in ledger:
                found.setdefault(rid, []).append(item)
        return found

    def fetch(self, list_id: str, ledger: Mapping[str, Record]) -> Listing:
        found = self._items(list_id, ledger)
        seen = []
        for rid, items in found.items():
            for item in items:
                # Reading changes nothing, so a copy or a changed id is read
                # too: a tick must not be lost.
                known = item["id"] == ledger[rid].item_id or (
                    len(items) == 1 and _is_own(item, rid, ledger[rid])
                )
                seen.append(
                    Seen(
                        rid,
                        item["title"],
                        item["due"],
                        item["completed"],
                        item["completed_on"],
                        item["id"] if known else None,
                        item["notes"],
                    )
                )
        duplicates = frozenset(rid for rid, items in found.items() if len(items) > 1)
        return Listing(seen, duplicates)

    def apply(
        self, list_id: str, ledger: Mapping[str, Record], ops: list[Op]
    ) -> list[Result]:
        results = []
        for op in ops:
            try:
                outcome, item_id = self._apply(list_id, ledger, op)
                results.append(Result(op.rid, outcome, item_id, ""))
            except BridgeError as error:
                results.append(Result(op.rid, error.code, None, error.message))
        return results

    def _apply(
        self, list_id: str, ledger: Mapping[str, Record], op: Op
    ) -> tuple[str, str | None]:
        """The outcome, and the id of the item written."""
        if op.rid not in ledger:
            return "unknown", None
        record = ledger[op.rid]
        marker = MARKER_PREFIX + op.rid
        items = self._items(list_id, ledger).get(op.rid, [])
        if not items:
            if not isinstance(op, Create):
                return "missing", None
            return "done", self._save(
                list_id,
                marker,
                None,
                title=op.content.title,
                notes=_notes("", None, op.content.note, marker),
                due=op.content.due,
            )
        if len(items) > 1:
            return "duplicate", None
        item = items[0]
        if not _is_own(item, op.rid, record):
            return "foreign", None
        match op:
            # ticked since it was read: moved now, the tick would seem to be for
            # the occurrence written
            case Update(moves=True) if item["completed"]:
                return "ticked", None
            case Create(content=content) | Update(content=content):
                changed: dict[str, object] = {"due": content.due}
                # A title the user edited stays while the tool's own does. Where
                # the written one is not known, the item's may be the user's.
                if record.title is not None and record.title != content.title:
                    changed["title"] = content.title
                notes = _notes(item["notes"], record.note, content.note, marker)
                if notes != item["notes"]:
                    changed["notes"] = notes
                return "done", self._save(list_id, marker, item["id"], **changed)
            case Complete():
                return "done", self._save(list_id, marker, item["id"], completed=True)
            case Delete():
                self._call("remove", list=list_id, item=item["id"], marker=marker)
                return "done", None

    def _save(
        self, list_id: str, marker: str, item_id: str | None, **fields: object
    ) -> str:
        """Write the given fields; without an id a reminder is created."""
        if item_id is not None:
            fields["item"] = item_id
        return self._call("save", list=list_id, marker=marker, **fields)["id"]
