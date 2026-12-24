"""What the helper refuses, asked of the stand-in and of the real one."""

from haushalt.bridge import Bridge

MINE = "haushalt-tool://r/r_mine"
OTHER = "haushalt-tool://r/r_other"


def _fetch(bridge: Bridge, list_id: str) -> list[dict]:
    return bridge.call({"op": "fetch", "list": list_id})["items"]


def check_refusals(bridge: Bridge, list_id: str, other_list_id: str) -> None:
    """Both lists are empty ones of the caller's own; nothing stays in them."""
    new = {"op": "save", "title": "Probe", "due": "2030-01-05T09:00"}
    for notes, marker in ((f"{MINE}\nEnde", MINE), (f"{MINE} ok", f"{MINE} ok")):
        answer = bridge.call({**new, "list": list_id, "marker": marker, "notes": notes})
        assert answer.get("error") == "bad_request", (notes, answer)
        assert _fetch(bridge, list_id) == []
    created = bridge.call({**new, "list": list_id, "marker": MINE, "notes": MINE})
    assert created["ok"], created
    item = created["id"]
    before = _fetch(bridge, list_id)
    for list_given, marker in ((other_list_id, MINE), (list_id, OTHER)):
        target = {"list": list_given, "item": item, "marker": marker}
        for request in (
            {"op": "save", "title": "geändert", "completed": True, **target},
            {"op": "remove", **target},
        ):
            answer = bridge.call(request)
            assert answer.get("error") == "not_owned", (request, answer)
            assert _fetch(bridge, list_id) == before
            assert _fetch(bridge, other_list_id) == []
    removed = bridge.call(
        {"op": "remove", "list": list_id, "item": item, "marker": MINE}
    )
    assert removed["ok"], removed
    assert _fetch(bridge, list_id) == []
