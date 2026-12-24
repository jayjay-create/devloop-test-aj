"""The real helper against real Reminders. Runs only when asked for:

    HAUSHALT_MAC_TEST=1 uv run pytest -rs tests/test_helper_mac.py

It asks macOS for access to Reminders and creates two throwaway lists in the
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
from haushalt.ownlist import Content, Create, Delete, OwnList, Result, Update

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
    other = own.ensure(None, f"{name} B")
    assert tool != other
    assert own.ensure(tool, name) == tool
    check_refusals(bridge, tool, other)

    rid, ledger = "r_probe", {"r_probe"}
    create = Create(rid, Content("Probe", "Notiz", "2030-01-05T09:00"))
    assert own.apply(tool, ledger, [create]) == [Result(rid, "done")]
    move = Update(rid, Content("Probe", "Notiz", "2030-02-01T09:00"))
    assert own.apply(tool, ledger, [move]) == [Result(rid, "done")]
    [seen] = own.fetch(tool, ledger).seen
    assert seen.due == "2030-02-01T09:00"
    assert own.apply(tool, ledger, [Delete(rid)]) == [Result(rid, "done")]
    assert own.fetch(tool, ledger).seen == []
