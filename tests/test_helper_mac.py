"""The real helper against real Reminders. Runs only when asked for:

    HAUSHALT_MAC_TEST=1 uv run pytest -rs tests/test_helper_mac.py

It asks macOS for access to Reminders and creates three throwaway lists in the
iCloud account. No operation removes a list, so they stay there, empty.
"""

import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest
from helper_contract import check_refusals

from haushalt.bridge_eventkit import EventKitBridge
from haushalt.ownlist import Content, Create, Delete, OwnList, Record, Update

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("HAUSHALT_MAC_TEST") != "1",
    reason="opt-in: HAUSHALT_MAC_TEST=1 on a Mac",
)

HELPER = Path(__file__).parent.parent / "helper"


@pytest.fixture(scope="module")
def bridge(tmp_path_factory):
    built = tmp_path_factory.mktemp("helper") / "reminders"
    # The usage description has to be inside the binary for macOS to ask.
    command = ["swiftc", "-o", str(built), str(HELPER / "reminders.swift")]
    for part in ("-sectcreate", "__TEXT", "__info_plist", str(HELPER / "Info.plist")):
        command += ["-Xlinker", part]
    subprocess.run(command, check=True, timeout=600)
    return EventKitBridge(built)


def test_the_helper_answers_what_it_cannot_do(bridge):
    """Needs no access and brings up no prompt."""
    assert bridge.call({"op": "remove_list"})["error"] == "bad_request"
    answer = bridge.call({"op": "fetch", "list": "no-such-list"})
    assert answer["error"] in ("no_access", "no_list"), answer


def test_a_reminder_is_created_moved_and_removed_in_throwaway_lists(bridge):
    own = OwnList(bridge)
    assert own.request_access(), "access to Reminders was not granted"
    name = f"Haushalt Test {secrets.token_hex(3)}"
    tool = own.ensure(None, name)
    other = own.ensure(None, name)
    assert other != tool, "a list of the same name was adopted"
    assert own.ensure(tool, name) == tool
    check_refusals(bridge, tool, other)

    rid = "r_probe"
    marker = f"haushalt-tool://r/{rid}"
    create = Create(rid, Content("Probe", "Notiz", "2030-01-05T09:00"))
    [created] = own.apply(tool, {rid: Record(None, None, None)}, [create])
    assert created.outcome == "done"
    ledger = {rid: Record(created.item_id, "Probe", "Notiz")}

    # The stored list is gone or unknown: neither the same name nor the marker
    # inside makes the existing list the tool's.
    gone = own.ensure("gone-id", name)
    assert gone not in (tool, other)

    typed = f"Notiz\n{marker}\nvon Hand"
    answer = bridge.call(
        {
            "op": "save",
            "list": tool,
            "item": created.item_id,
            "marker": marker,
            "notes": f"{typed}\n{marker}",
        }
    )
    assert answer["ok"], answer
    move = Update(rid, Content("Probe", "Notiz", "2030-02-01T09:00"))
    [moved] = own.apply(tool, ledger, [move])
    assert (moved.outcome, moved.item_id) == ("done", created.item_id)
    [seen] = own.fetch(tool, ledger).seen
    assert seen.due == "2030-02-01T09:00"
    [item] = bridge.call({"op": "fetch", "list": tool})["items"]
    assert item["notes"] == f"Notiz\nvon Hand\n{marker}"
    [removed] = own.apply(tool, ledger, [Delete(rid)])
    assert removed.outcome == "done"
    assert own.fetch(tool, ledger).seen == []
